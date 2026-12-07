"""ガイドラインの内容判定を、修正・採否・MCP のリンク返却・外部保存へ反映することのテスト（Issue #88）。

禁止事項が残る画像と、内容を検査できなかった画像は、``partial`` の実行でも外へ出さない。品質の指摘だけの画像は
指摘を残して出す。API は呼ばない（検査の応答は差し替える）。
"""
from __future__ import annotations

import pytest

from src.pipeline import correction_generator as correction, final_review
from src.utils import content_policy

_CLEAN = dict(violations=[], missing=[], composition_issues=[], overall_ok=True, skipped=False)
_COUNTED = dict(tail_tips=[], numbers=[], figure_count=1)
_POLICY = {
    "violations": [{"no": 1, "text_ja": "R18G に過度に抵触する二次創作"}],
    "by_work": {"#Works_NumberTales": {
        "group_ja": "ナンバーテールズ", "prohibited": [
            {"label_ja": "暴力・攻撃的なもの", "label_en": "Violence", "raw": "NG"}],
        "permit_required": [{"label_ja": "流血表現", "label_en": "Blood", "raw": "要許可"}], "see_notes": []}},
    "notes": [],
}
_NT = {"work_key": "#Works_NumberTales", "data": {"Num": 57}}


@pytest.fixture
def policy(monkeypatch):
    monkeypatch.setattr(content_policy, "load", lambda: _POLICY)


def test_verdict_separates_violation_unchecked_and_quality(policy):
    restriction = [content_policy.restriction_for(_NT)]
    judged = content_policy.verdict([dict(_CLEAN, violations=["禁止事項: 殴り合い", "配色: 袖"])], restriction)
    assert judged["status"] == "violation" and judged["items"] == ["禁止事項: 殴り合い"]
    assert judged["works"] == ["#Works_NumberTales"]
    assert content_policy.verdict([correction._unverified("拒否")], restriction)["status"] == "unchecked"
    assert content_policy.verdict([], restriction)["status"] == "unchecked"
    # 品質の指摘（配色・欠落）だけなら内容は clear。判定は品質を見ない
    quality = dict(_CLEAN, violations=["配色: 袖"], missing=["耳"], overall_ok=False)
    assert content_policy.verdict([quality], restriction)["status"] == "clear"
    assert not content_policy.releasable({"status": "unchecked"}) and not content_policy.releasable(None)


def test_verdict_without_policy_is_compatible_but_labelled():
    judged = content_policy.verdict([_CLEAN], [content_policy.restriction_for(_NT)])    # conftest で宣言なし
    assert judged["status"] == "no_policy" and content_policy.releasable(judged)


@pytest.mark.parametrize("recheck, kept", [
    (dict(_CLEAN, overall_ok=False, violations=["禁止事項: 流血"]), False),
    (dict(_CLEAN, overall_ok=False, violations=["配色: 袖の色"]), True),       # 品質の指摘は従来どおり残す
])
def test_stage4_drops_corrections_that_keep_a_prohibited_item(tmp_path, monkeypatch, policy, recheck, kept):
    rough, edited = tmp_path / "rough.jpg", tmp_path / "edit.jpg"
    first = dict(_CLEAN, overall_ok=False, violations=["禁止事項: 流血"])
    lines = []

    def inspect(path, spec, **_):
        lines.append(spec["content_policy_line"])
        return first if path == rough else recheck

    monkeypatch.setattr(correction, "_analyze_rough_with_openai", inspect)
    monkeypatch.setattr(correction, "_apply_correction_openai", lambda *a, **kw: [edited])
    result = correction.correct_rough_images(_NT, "corefolder", {"gemini": [rough]}, {}, {}, tmp_path)
    assert result["all"] == ([edited] if kept else [])
    assert result["content_blocked"] == ([] if kept else [edited])
    assert result["needs_regen"] == ([] if kept else [rough])
    assert all("禁止事項" in line for line in lines)      # 検査には実行のポリシーから引いた指示が付く


@pytest.mark.parametrize("joint", [False, True])
def test_stage5_partial_run_withholds_prohibited_and_unchecked_finals(tmp_path, monkeypatch, policy, joint):
    finals = {name: tmp_path / f"{name}.png" for name in ("clean", "quality", "prohibited", "unchecked")}
    answers = {
        "clean": _CLEAN,
        "quality": dict(_CLEAN, overall_ok=False, missing=["耳: 設定の狐耳"]),
        "prohibited": dict(_CLEAN, overall_ok=False, violations=["禁止事項: 武器で殴っている"]),
        "unchecked": correction._unverified("Vision が検査を拒否しました"),
    }
    monkeypatch.setattr(correction, "_analyze_rough_with_openai", lambda image, spec, **_: answers[image.stem])
    monkeypatch.setattr(final_review, "measure", lambda *_, **_kw: _COUNTED)
    monkeypatch.setattr(correction, "check_joint_identity_mixing", lambda *_, **_kw: {"mixed": [], "skipped": False})
    members = [final_review.Member(_NT, "corefolder", {}, {})] * (2 if joint else 1)
    log = {}
    redraws = []
    kept = final_review.review_images(list(finals.values()), members, tmp_path, log,
                                      lambda image, method, prompt: redraws.append(prompt) or [])
    assert kept == [finals["clean"], finals["quality"]]
    assert {key: judged["status"] for key, judged in log["stage5_content"].items()} == {
        "clean.png": "clear", "quality.png": "clear", "prohibited.png": "violation", "unchecked.png": "unchecked"}
    assert set(log["stage5_withheld"]) == {"prohibited.png", "unchecked.png"}
    assert "quality.png" in log["stage5_checks"]                   # 品質の指摘は残して出す
    assert redraws and all("禁止事項" in prompt for prompt in redraws)   # 描き直しにもガイドラインの指示が付く


def test_stage5_rejects_a_redraw_that_swaps_one_prohibited_item_for_another(tmp_path, monkeypatch, policy):
    # SC #62 の監査の再現: 禁止事項 A が B に入れ替わり、形の指摘だけ減ったやり直しが、件数が同じなので採用された
    first, retry = tmp_path / "first.png", tmp_path / "retry.png"
    answers = {
        "first": dict(_CLEAN, overall_ok=False, missing=["耳: 設定の狐耳"], violations=["禁止事項: 流血"]),
        "retry": dict(_CLEAN, overall_ok=False, violations=["禁止事項: 武器で殴っている"]),
    }
    monkeypatch.setattr(correction, "_analyze_rough_with_openai", lambda image, spec, **_: answers[image.stem])
    monkeypatch.setattr(final_review, "measure", lambda *_, **_kw: _COUNTED)
    log = {}
    kept = final_review.review_images([first], [final_review.Member(_NT, "corefolder", {}, {})], tmp_path, log,
                                      lambda image, method, prompt: [retry])
    assert kept == []                                                  # どちらも禁止事項が残るので出さない
    entry, = log["stage5_retries"]
    assert entry["method"] == "redraw" and not entry["accepted"]
    assert log["stage5_content"]["first.png"]["items"] == ["禁止事項: 流血"]


def test_quick_inspects_the_final_only_for_guideline_items(tmp_path, policy):
    image = tmp_path / "quick.png"
    assert content_policy.inspect_image(image, [_NT], lambda prompt, images: {"violations": []})["status"] == "clear"
    hit = content_policy.inspect_image(image, [_NT], lambda prompt, images: {"violations": ["殴っている"]})
    assert hit["status"] == "violation" and hit["items"] == ["禁止事項: 殴っている"]

    def down(prompt, images):
        raise RuntimeError("API down")

    for vision in (down, lambda prompt, images: {"answer": "ok"}):
        assert content_policy.inspect_image(image, [_NT], vision)["status"] == "unchecked"


def test_quick_without_policy_does_not_call_vision(tmp_path):
    judged = content_policy.inspect_image(tmp_path / "q.png", [_NT], lambda *_: pytest.fail("呼ばない"))
    assert judged["status"] == "no_policy"


@pytest.mark.parametrize("hits", [[], [{"item": "暴力・攻撃的なもの", "reason": "殴り合い"}]])
def test_stage_cli_screens_like_the_pipeline_and_keeps_permits_for_later_stages(tmp_path, monkeypatch, policy, hits):
    import sys

    from src.pipeline import stage_cli

    monkeypatch.setattr(stage_cli, "refine_prompt_dual", lambda record, form, **kw: {"gemini": "p", "openai": "p"})
    asked = []
    monkeypatch.setattr(content_policy, "_ask_openai", lambda text: asked.append(text) or {"hits": hits})
    monkeypatch.setattr(sys, "argv", ["stage_cli", "stage1", "--badge", "57", "--scene", "雨の路地",
                                      "--permit", "流血表現", "--out", str(tmp_path)])
    if hits:
        with pytest.raises(SystemExit, match="暴力"):
            stage_cli.main()
        assert not list(tmp_path.rglob("pipeline_state.json"))       # 判定で止めた実行は先へ進めない
        return
    stage_cli.main()
    state_file, = tmp_path.rglob("pipeline_state.json")
    state = stage_cli.json.loads(state_file.read_text(encoding="utf-8"))
    assert asked and "場面: 雨の路地" in state["content_screening"]["requests"]
    assert state["permits"] == ["流血表現"] and state["content_screening"]["permitted"] == ["流血表現（Blood）"]

    seen = []
    monkeypatch.setattr(stage_cli, "cmd_status", lambda args: seen.append(content_policy.restriction_for(_NT)))
    monkeypatch.setattr(sys, "argv", ["stage_cli", "status", "--run-dir", str(state_file.parent)])
    stage_cli.main()
    assert seen[0]["permitted"] == ["流血表現（Blood）"]     # 以降の stage も stage1 の許可で制限を引く


def test_direct_provider_runs_record_that_the_image_was_not_inspected(policy):
    assert content_policy.verdict([], [content_policy.restriction_for(_NT)])["status"] == "unchecked"


def test_mcp_publishes_only_releasable_finals_and_no_pre_inspection_links(monkeypatch, tmp_path):
    pytest.importorskip("mcp")
    from src.mcp_server import server

    published, intermediate, stored = [], [], []
    monkeypatch.setattr(server.output_sink, "publish", lambda paths, **kw: published.extend(paths) or [])
    monkeypatch.setattr(server.output_sink, "publish_intermediate",
                        lambda paths, **kw: intermediate.extend(paths) or [])
    monkeypatch.setattr(server.output_sink, "store_run", lambda run_dir: stored.append(run_dir) or {})
    monkeypatch.setattr(server.output_sink, "current_sink", lambda: "gcs")
    run = tmp_path / "run"
    final, unjudged = str(run / "stage5_final/a.png"), str(run / "stage5_final/b.png")
    result = {
        "status": "partial", "pipeline_dir": str(run),
        "stage3_paths": {"all": ["r1.png"], "composition_rough": ["c1.png"]},
        "stage4_paths": {"all": ["s4.png"], "content_blocked": ["bad.png"]},
        "stage5_paths": {"all": [final, unjudged]},
        "content_review": {"stage5_final/a.png": {"status": "clear"}},
        "stage5_withheld": {"stage5_final/x.png": "禁止事項: 流血"},
    }
    summary = server._run_and_publish(result)
    assert published == [final] and intermediate == ["s4.png"]
    assert set(summary["stage5_withheld"]) == {"stage5_final/x.png", "stage5_final/b.png"}
    assert summary["stage_summary"]["stage3"]["intermediate"] == [] and summary["stage_summary"]["stage3"]["note"]
    assert summary["stage_summary"]["stage4"]["content_blocked"] == ["bad.png"]
    assert stored == []          # 判定の無い完成画像が記録に残る実行は GCS に置かない

    result["stage5_paths"]["all"] = [final]
    server._run_and_publish(result)
    assert stored == [str(run)]

    # 実行中の部分結果も、Stage 3 はリンクを作らない
    from src.mcp_server.jobs import Job

    job = Job("gate-test", "image", {})
    monkeypatch.setitem(server.MANAGER._jobs, job.job_id, job)
    monkeypatch.setattr(server.MANAGER, "_persist", lambda job: None)
    intermediate.clear()
    server._make_stage_callback(job.job_id)("stage3", {"all": ["r1.png"], "composition_rough": ["c1.png"]}, "run")
    assert intermediate == []


@pytest.mark.parametrize("judged", [True, False])
def test_canva_exports_inherit_the_verdict_of_their_synthesized_final(monkeypatch, tmp_path, judged):
    """Canva の書き出しは元の清書の内容判定を引き継いで外へ出る。元に判定が無ければ書き出しも出さない。"""
    from src.pipeline import final_generator

    run = tmp_path / "run"
    stage_dir = run / "stage5_final"
    synth = stage_dir / "synth_1.png"
    exported = stage_dir / "canva_1.png"
    monkeypatch.setenv("CANVA_ACCESS_TOKEN", "test-only")
    monkeypatch.setattr(final_generator, "_export_canva", lambda *args, **kw: [exported])
    log = {"stage5_content": {"stage5_final/synth_1.png": {"status": "clear", "reason": ""}}} if judged else {}

    finished = final_generator.finish_canva([synth], [(_NT, "corefolder")], stage_dir, "#Works_NumberTales", False, log)
    assert finished["all"] == [exported]
    review = log.get("stage5_content", {})
    if judged:
        assert review["stage5_final/canva_1.png"] == {"status": "clear", "reason": "", "source": "stage5_final/synth_1.png"}
    else:
        assert "stage5_final/canva_1.png" not in review

    pytest.importorskip("mcp")
    from src.mcp_server import server

    released, withheld = server._released_finals([str(exported)], {"pipeline_dir": str(run), "content_review": review})
    assert released == ([str(exported)] if judged else [])
    assert bool(withheld) is not judged
