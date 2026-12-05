import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import openai
import pytest

from src.pipeline import correction_generator as cg, stage_cli


CLEAN = {"overall_ok": True, "violations": [], "missing": [], "composition_issues": []}


@pytest.mark.parametrize(("finish", "content", "refusal"), [
    ("length", json.dumps(CLEAN), None),
    ("stop", json.dumps(CLEAN), "refused"),
    ("stop", "not JSON", None),
    ("stop", "{}", None),
    ("stop", json.dumps(dict(CLEAN, violations="")), None),
    ("stop", json.dumps(dict(CLEAN, overall_ok="true")), None),
])
def test_incomplete_inspection_never_advances(tmp_path, monkeypatch, finish, content, refusal):
    limits = []
    def create(**kwargs):
        limits.append(kwargs["max_completion_tokens"])
        message = SimpleNamespace(content=content, refusal=refusal)
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason=finish)])

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(openai, "OpenAI", lambda **kw: SimpleNamespace(chat=SimpleNamespace(
        completions=SimpleNamespace(create=create))))
    rough = tmp_path / "rough.jpg"
    rough.touch()
    result = cg.correct_rough_images({}, "corefolder", {"gemini": [rough]}, {}, {}, tmp_path)
    assert limits == ([500, 1500] if finish == "length" else [500, 500] if refusal else [500])
    assert result["unverified"] == [rough]
    assert result["all"] == result["inspected_passed"] == result["passed"] == []
    row, = json.loads((tmp_path / "stage4_correct/analysis_log.json").read_text("utf-8"))
    assert row["skipped"] and not row["overall_ok"] and row["reason"]


@pytest.mark.parametrize("combined", [False, True])
def test_stage_cli_retries_after_failed_recheck(tmp_path, monkeypatch, combined):
    rough = tmp_path / "rough.jpg"
    edited = tmp_path / "edit.jpg"
    char = {"spec": {}, "prompts": {}, "record": {}, "stage3": {"gemini": [str(rough)]}, "stage4": {}}
    state = {"form": "corefolder", "work_key": "#Works_NumberTales"}
    if combined:
        state.update(mode="combined", nums=[20, 57], chars={"20": char, "57": {"record": {}, "best": ["57.jpg"]}})
    else:
        state.update(char)
    stage_cli._save_state(tmp_path, state)
    monkeypatch.setattr(stage_cli, "_resolve_arg_num", lambda *args: None)
    verdicts = iter([dict(CLEAN, overall_ok=False, missing=["番号"]), cg._unverified("length"), CLEAN])
    monkeypatch.setattr(cg, "_analyze_rough_with_openai", lambda *a, **kw: next(verdicts))
    monkeypatch.setattr(cg, "_apply_correction_openai", lambda *a, **kw: [edited])
    args = SimpleNamespace(run_dir=tmp_path, num=20 if combined else None, offset=0, limit=1)
    stage_cli.cmd_stage4(args)
    state = stage_cli._load_state(tmp_path)
    char = state["chars"]["20"] if combined else state
    assert char["stage4"]["all"] == char["stage4"]["_processed_rough"] == []
    assert char["stage4"]["unverified"] == [str(rough)]
    stage_dir = tmp_path / "char_020" if combined else tmp_path
    log = json.loads((stage_dir / "stage4_correct/analysis_log.json").read_text("utf-8"))
    recheck, = [entry for entry in log if entry.get("recheck")]
    assert recheck["source"] == rough.name and recheck["reason"] == "length"
    with pytest.raises(SystemExit, match="Stage5"):
        stage_cli.cmd_stage5(args)
    stage_cli.cmd_stage4(args)
    state = stage_cli._load_state(tmp_path)
    char = state["chars"]["20"] if combined else state
    assert char["stage4"]["unverified"] == []
    assert char["stage4"]["all"] == char["stage4"]["_processed_rough"] == [str(rough)]
    if combined:
        assert char["best"] == [str(rough)]


def test_truncated_inspection_can_recover_with_same_images(tmp_path, monkeypatch):
    calls = []
    def create(**kw):
        calls.append(kw)
        first = len(calls) == 1
        return SimpleNamespace(choices=[SimpleNamespace(finish_reason="length" if first else "stop",
            message=SimpleNamespace(content="" if first else json.dumps(CLEAN), refusal=None))])

    monkeypatch.setattr(openai, "OpenAI", lambda **kw: SimpleNamespace(chat=SimpleNamespace(
        completions=SimpleNamespace(create=create))))
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    rough = tmp_path / "rough.jpg"
    rough.touch()
    result = cg.correct_rough_images({}, "corefolder", {"gemini": [rough]}, {}, {}, tmp_path)
    assert calls[0]["messages"] == calls[1]["messages"]
    assert [c["max_completion_tokens"] for c in calls] == [500, 1500]
    assert result["passed"] == [rough] and not result["unverified"]


@pytest.mark.parametrize("refusal", [None, "refused"])
def test_refusal_retries_same_images_once(tmp_path, monkeypatch, refusal):
    from unittest.mock import Mock
    messages = [SimpleNamespace(content="I'm sorry, I can't assist with that.", refusal=refusal),
                SimpleNamespace(content=json.dumps(CLEAN), refusal=None)]
    create = Mock(side_effect=[SimpleNamespace(choices=[SimpleNamespace(message=m, finish_reason="stop")])
                               for m in messages])
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(openai, "OpenAI", lambda **kw: SimpleNamespace(chat=SimpleNamespace(
        completions=SimpleNamespace(create=create))))
    rough = tmp_path / "rough.jpg"
    rough.write_bytes(b"image")
    result = cg._analyze_rough_with_openai(rough, {"char_name": "固有名"})
    first, second = [call.kwargs for call in create.call_args_list]
    assert first["messages"][1] == second["messages"][1]
    assert "固有名" not in first["messages"][0]["content"]
    assert "人物の特定は不要" in second["messages"][0]["content"]
    assert result == dict(CLEAN, skipped=False)


def test_missing_key_excludes_rough_from_stage5(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    rough = tmp_path / "rough.jpg"
    result = cg.correct_rough_images({}, "corefolder", {"gemini": [rough]}, {}, {}, tmp_path)
    assert result["all"] == [] and result["unverified"] == [rough]
    row, = json.loads((tmp_path / "stage4_correct/analysis_log.json").read_text("utf-8"))
    assert "未設定" in row["reason"]


@pytest.mark.parametrize("outcome", ["no_image", "unverified", "violations", "pass"])
def test_stage3_replacement_requires_clean_recheck(tmp_path, monkeypatch, outcome):
    from src.pipeline import rough_generator
    rough = tmp_path / "rough.jpg"
    replacement = tmp_path / "new.jpg"
    severe = dict(CLEAN, overall_ok=False, violations=["a", "b", "c"])
    checks = {rough: severe, replacement: {"unverified": cg._unverified("length"), "violations": severe}.get(outcome, CLEAN)}
    monkeypatch.setattr(cg, "_analyze_rough_with_openai", lambda path, *a, **kw: checks[path])
    monkeypatch.setattr(rough_generator, "retry_rough_images", lambda *a, **kw: [] if outcome == "no_image" else [replacement])
    result = cg.correct_rough_images({}, "corefolder", {"gemini": [rough]}, {}, {}, tmp_path, correction_mode="stage3")
    assert result["all"] == result["inspected_passed"] == ([replacement] if outcome == "pass" else [])
    assert result["needs_regen"] == ([rough] if outcome in {"violations", "no_image"} else [])
    assert result["unverified"] == ([rough] if outcome == "unverified" else [])


def test_legacy_regen_best_cannot_reach_stage5(tmp_path):
    stage_cli._save_state(tmp_path, {"mode": "combined", "nums": [20], "chars": {
        "20": {"record": {}, "best": ["rejected.jpg"], "stage4": {"needs_regen": ["rejected.jpg"]}}}})
    with pytest.raises(SystemExit, match="ベスト未確定"):
        stage_cli.cmd_stage5(SimpleNamespace(run_dir=tmp_path))


def test_mcp_logs_expose_unverified_roughs_during_and_after_run(monkeypatch):
    pytest.importorskip("mcp")
    from src.mcp_server import server
    from src.mcp_server.jobs import Job

    paths = {"all": ["good.png"], "unverified": ["retry.png"]}
    job = Job("stage4-test", "image", {})
    monkeypatch.setitem(server.MANAGER._jobs, job.job_id, job)
    monkeypatch.setattr(server.MANAGER, "_persist", lambda job: None)
    monkeypatch.setattr(server.output_sink, "publish", lambda *a, **kw: [])
    monkeypatch.setattr(server.output_sink, "publish_intermediate", lambda *a, **kw: [])
    server._make_stage_callback(job.job_id)("stage4", paths, "run")
    params = server.GetRunLogsInput(job_id=job.job_id, stage="stage4", include_image_urls=False)
    for result in (None, server._run_and_publish({"stage4_paths": paths, "status": "partial"})):
        job.result = result
        log = json.loads(asyncio.run(server.numbertales_get_run_logs(params)))
        assert log["stages"]["stage4"] == {"count": 1, "unverified": ["retry.png"], "content_blocked": []}
    unverified = {"final.png": "単体レンダーとの配色比較が未確認: バイナ"}
    job.result = server._run_and_publish({"stage5_unverified": unverified, "status": "partial"})
    params = server.GetRunLogsInput(job_id=job.job_id, stage="stage5", include_image_urls=False)
    log = json.loads(asyncio.run(server.numbertales_get_run_logs(params)))
    assert log["stages"]["stage5"]["unverified"] == unverified


def test_stage4_counts_a_hidden_number_the_inspection_missed(tmp_path, monkeypatch):
    rough, edited = tmp_path / "rough.jpg", tmp_path / "edit.jpg"
    record = {"data": {"Num": 58}}
    counts = {rough: {"tail_tips": [{"position": "右上"}], "figure_count": 1,
                      "numbers": [{"text": "58", "position": "箱の側面"}, {"text": "12", "position": "時計"}]},
              edited: {"tail_tips": [], "numbers": [{"text": "12", "position": "時計"}], "figure_count": 1}}
    fixes = []
    monkeypatch.setattr(cg, "_analyze_rough_with_openai", lambda *a, **kw: dict(CLEAN))
    monkeypatch.setattr(cg, "measure", lambda path, *_: counts[path])
    monkeypatch.setattr(cg, "_vision", lambda *_: {"numbers": [{"index": 1, "on": "character"}]})
    monkeypatch.setattr(cg, "form_without_number", lambda *_: True)
    monkeypatch.setattr(cg, "_apply_correction_openai",
                        lambda *a, analysis, **kw: fixes.append(analysis["violations"]) or [edited])
    result = cg.correct_rough_images(record, "corefolder", {"gemini": [rough]}, {}, {}, tmp_path)
    # 設定つきの検査が通しても、数えた番号が本人の番号なら直しに回す。場面の数字（時計の 12）は指摘しない
    assert fixes == [["番号: この形態では隠れている番号 58 が見える"]]
    assert result["corrected"] == result["inspected_passed"] == [edited] and result["passed"] == []
    recheck, first = json.loads((tmp_path / "stage4_correct/analysis_log.json").read_text("utf-8"))
    assert first["violations"] == fixes[0] and not first["overall_ok"]
    placed = [{"text": "58", "position": "箱の側面", "on": "character"}, {"text": "12", "position": "時計"}]
    assert first["measurements"] == {**counts[rough], "numbers": placed} and recheck["measurements"] == counts[edited]


@pytest.mark.parametrize("answer, error", [
    ({"numbers": [{"index": 1, "on": "background"}]}, None),
    ({"numbers": [{"index": 1, "on": "unclear"}]}, None),
    ({"numbers": []}, "数字の描かれている場所の答えが欠けているか、重なっているか、形が違います"),
    # 同じ数字に食い違う答えが 2 つあるときは、後の答えを採らずに確かめられなかった扱いにする
    ({"numbers": [{"index": 1, "on": "background"}, {"index": 1, "on": "character"}]},
     "数字の描かれている場所の答えが欠けているか、重なっているか、形が違います"),
    (RuntimeError("refused"), "refused"),
])
def test_stage4_leaves_a_number_that_is_not_confirmed_on_the_character(tmp_path, monkeypatch, answer, error):
    rough = tmp_path / "rough.jpg"
    counted = {"tail_tips": [], "figure_count": 1, "numbers": [{"text": "58", "position": "壁の時計", "size": "小"}]}
    asked = []

    def vision(prompt, images):
        asked.append((prompt, images))
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(cg, "_analyze_rough_with_openai", lambda *a, **kw: dict(CLEAN))
    monkeypatch.setattr(cg, "measure", lambda *_: counted)
    monkeypatch.setattr(cg, "_vision", vision)
    monkeypatch.setattr(cg, "form_without_number", lambda *_: True)
    result = cg.correct_rough_images({"data": {"Num": 58}}, "corefolder", {"gemini": [rough]}, {}, {}, tmp_path)
    # 本人の番号と同じ字でも、本人に描かれていると確かめられなければ直しに回さない（背景の時計など）
    assert result["passed"] == [rough] and result["corrected"] == [] and result["unverified"] == []
    (prompt, images), = asked
    assert "1. 「58」 位置: 壁の時計 大きさ: 小" in prompt and images == [("数字を確かめる画像", rough)]
    row, = json.loads((tmp_path / "stage4_correct/analysis_log.json").read_text("utf-8"))
    assert row["overall_ok"] and row["measurements"].get("number_place_error") == error
    if not error:
        assert row["measurements"]["numbers"] == [{**counted["numbers"][0], "on": answer["numbers"][0]["on"]}]


def test_number_place_is_asked_only_when_it_can_change_the_verdict(monkeypatch):
    record = {"data": {"Num": 58}}
    one = {"tail_tips": [], "figure_count": 1, "numbers": [{"text": "58", "position": "胸"}]}
    monkeypatch.setattr(cg, "_vision", lambda *_: pytest.fail("場所を聞く必要が無い"))
    monkeypatch.setattr(cg, "form_without_number", lambda *_: False)
    # 番号を見せる形態の 1 件、原典が場所を指定する形態、数え上げの失敗、数字でない番号は聞かない
    monkeypatch.setattr(cg, "form_number_marks", lambda *_: [])
    assert cg.place_own_numbers(Path("x.png"), one, record, "humanoid") is one
    monkeypatch.setattr(cg, "form_number_marks", lambda *_: [{"MarkPosition_EN": "chest"}])
    two = {**one, "numbers": one["numbers"] * 2}
    assert cg.place_own_numbers(Path("x.png"), two, record, "humanoid") is two
    failed = {"error": "refused"}
    assert cg.place_own_numbers(Path("x.png"), failed, record, "corefolder") is failed
    assert cg.place_own_numbers(Path("x.png"), one, {"data": {"Num": "2-alt"}}, "corefolder") is one


def test_stage4_keeps_a_rough_when_counting_fails(tmp_path, monkeypatch):
    rough = tmp_path / "rough.jpg"
    monkeypatch.setattr(cg, "_analyze_rough_with_openai", lambda *a, **kw: dict(CLEAN))
    monkeypatch.setattr(cg, "measure", lambda *_: {"error": "refused"})
    monkeypatch.setattr(cg, "form_without_number", lambda *_: True)
    result = cg.correct_rough_images({"data": {"Num": 58}}, "corefolder", {"gemini": [rough]}, {}, {}, tmp_path)
    assert result["passed"] == result["inspected_passed"] == [rough] and result["unverified"] == []
    row, = json.loads((tmp_path / "stage4_correct/analysis_log.json").read_text("utf-8"))
    assert row["measurements"] == {"error": "refused"} and row["overall_ok"]
