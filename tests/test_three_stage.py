"""3段の生成経路（Issue #119）の受付・候補の選択・修正 1 回・退避と、呼び出しの記録・比較の集計 (課金なし)。"""
import sys
from pathlib import Path

import pytest

from src.pipeline import final_review, three_stage
from src.pipeline.final_review import FinalReview


# ── 受付 ──────────────────────────────────────────

def _accept(**changes):
    params = {"route": "three_stage", "form": "humanoid", "from_pack": True}
    params.update(changes)
    return three_stage.check_acceptance(**params)


def test_five_stage_is_the_default_and_needs_no_candidates():
    assert three_stage.check_acceptance(route="five_stage", form="corefolder", from_pack=False) is None
    with pytest.raises(ValueError, match="candidate_count"):
        three_stage.check_acceptance(route="five_stage", form="humanoid", from_pack=True, candidate_count=2)


def test_three_stage_accepts_a_single_humanoid_pack():
    assert _accept() == 3
    assert _accept(candidate_count=2, final_count=1) == 2


@pytest.mark.parametrize("changes, message", [
    ({"form": "corefolder"}, "人型"),
    ({"from_pack": False}, "prompt-pack"),
    ({"images": [{"role": "base"}]}, "入力画像"),
    ({"iterate_from": "run"}, "起点"),
    ({"revisions": ["耳を直す"]}, "修正指示"),
    ({"costume": "黒いワンピース"}, "衣装"),
    ({"final_count": 3}, "1 枚ではない"),
    ({"route": "two_stage"}, "route"),
    ({"candidate_count": 4}, "candidate_count"),
    ({"candidate_count": 1}, "candidate_count"),
])
def test_three_stage_rejects_without_falling_back(changes, message):
    with pytest.raises(ValueError, match=message):
        _accept(**changes)


def test_pack_route_is_validated_on_load():
    from src.pipeline.prompt_pack import parse_pack

    base = {"schema": "prompt-pack/v1", "approved_by": "radiann", "scene": "図書館で本を読んでいる"}
    pack = parse_pack({**base, "target": {"num": 25, "form": "humanoid"},
                       "run": {"route": "three_stage", "candidate_count": 2}})
    assert pack.run_options() == {"final_count": None, "observation_cache": False,
                                  "route": "three_stage", "candidate_count": 2}
    assert pack.meta()["route"] == "three_stage"
    with pytest.raises(ValueError, match="人型"):
        parse_pack({**base, "target": {"num": 25, "form": "corefolder"}, "run": {"route": "three_stage"}})
    with pytest.raises(ValueError, match="candidate_count"):
        parse_pack({**base, "target": {"num": 25, "form": "humanoid"}, "run": {"candidate_count": 2}})


def test_three_stage_rejects_before_any_output(tmp_path):
    from src.pipeline.image_pipeline import _run_image_pipeline

    with pytest.raises(ValueError, match="prompt-pack"):
        _run_image_pipeline(25, "humanoid", out_dir=str(tmp_path), route="three_stage")
    assert not any(tmp_path.iterdir())


# ── 候補・選択・修正 ──────────────────────────────

def _report(*issues, complete=True, category="形"):
    report = FinalReview(complete=complete)
    for issue in issues:
        report.add("57", category, issue)
    return report


def _inspection(violations=()):
    return {"members": {"57": {"violations": list(violations)}}, "unverified": []}


class _Fake:
    """生成と検査の代わり。生成した画像ごとに、決めておいた検査結果を返す。"""

    def __init__(self, tmp_path, outcomes):
        self.dir = tmp_path
        self.outcomes = list(outcomes)    # 生成の順に (FinalReview, inspection)
        self.by_path = {}
        self.calls = []

    def generate(self, record, form, work_key, out_dir, prompt, **extra):
        self.calls.append({"prompt": prompt, **extra})
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"img{len(self.calls)}.png"
        path.write_bytes(b"x")
        self.by_path[path] = self.outcomes.pop(0)
        return [path]

    def inspect(self, image, members, renders, scene, markup):
        return self.by_path[Path(image)]


def _run(tmp_path, fake, monkeypatch, candidates=3):
    monkeypatch.setattr(final_review, "_inspect", fake.inspect)
    monkeypatch.setenv("GEMINI_IMAGE_SLEEP", "0")
    log = {}
    result = three_stage.run(
        {"Num": 57}, "humanoid", char_spec={}, prompts={"base_gemini": "BASE"}, pipeline_dir=tmp_path,
        work_key="#Works_NumberTales", scene="", skip_canva=True, candidates=candidates, log=log,
        generate=fake.generate, inspect=fake.inspect,
    )
    return result, log


def test_best_candidate_is_chosen_and_adopted_without_fix(tmp_path, monkeypatch):
    fake = _Fake(tmp_path, [(_report("番号の位置"), _inspection()), (_report(), _inspection()),
                            (_report("耳", "尾"), _inspection())])
    result, log = _run(tmp_path, fake, monkeypatch)
    assert result["outcome"] == "adopted"
    assert [p.name for p in result["all"]] == ["img2.png"]
    assert len(fake.calls) == 3 and all(call["prompt"].startswith(three_stage.CLEAN_COPY_HEADER)
                                        for call in fake.calls)
    record = log["three_stage"]
    assert record["selected"] == "stage5_final/candidates/02/img2.png"
    assert record["fix"] is None and record["outcome"] == "adopted"
    assert len(record["candidates"]) == 3


def test_heavy_findings_rank_below_more_light_findings():
    light = _report("耳", "尾", "袖")
    heavy = _report("2 体描かれている", category="体数")
    clear = {"status": "clear"}
    assert three_stage.rank(light, clear) < three_stage.rank(heavy, clear)
    assert three_stage.rank(_report(complete=False), clear) > three_stage.rank(light, clear)
    assert three_stage.rank(_report(), {"status": "violation"}) > three_stage.rank(heavy, clear)


def test_one_fix_then_manual_fix_when_findings_remain(tmp_path, monkeypatch):
    fake = _Fake(tmp_path, [(_report("耳", "尾"), _inspection()), (_report("耳", "尾", "袖"), _inspection()),
                            (_report("耳", "尾", "袖"), _inspection())])    # 3 枚目は描き直し（改善しない）
    result, log = _run(tmp_path, fake, monkeypatch, candidates=2)
    assert result["outcome"] == "manual_fix"
    assert result["all"] == [] and [p.name for p in result["manual_fix"]] == ["img1.png"]
    assert (tmp_path / "manual_fix" / "img1.png").is_file()
    attempts = [entry for entry in log["stage5_retries"] if "skipped" not in entry]
    assert len(attempts) == 1 and attempts[0]["method"] == "redraw" and not attempts[0]["accepted"]
    assert fake.calls[-1]["extra_ref_locals"] == [str(tmp_path / "stage5_final/candidates/01/img1.png")]
    assert log["three_stage"]["outcome"] == "manual_fix"


def test_accepted_fix_is_adopted(tmp_path, monkeypatch):
    fake = _Fake(tmp_path, [(_report("耳"), _inspection()), (_report("耳", "尾"), _inspection()),
                            (_report(), _inspection())])
    result, log = _run(tmp_path, fake, monkeypatch, candidates=2)
    assert result["outcome"] == "adopted"
    assert [p.name for p in result["all"]] == ["img3.png"]
    assert log["three_stage"]["kept"] == "stage5_final/retry/img3.png"


def test_content_violation_is_withheld(tmp_path, monkeypatch):
    from src.utils import content_policy

    def verdict(analyses, restrictions):
        found = [issue for analysis in analyses for issue in analysis.get("violations") or []]
        return {"status": "violation", "reason": " / ".join(found)} if found else {"status": "clear"}

    monkeypatch.setattr(content_policy, "verdict", verdict)
    bad = (_report(), _inspection(["禁止: 露出"]))
    fake = _Fake(tmp_path, [bad, (_report(), _inspection(["禁止: 露出"]))])
    result, log = _run(tmp_path, fake, monkeypatch, candidates=2)
    assert result["outcome"] == "withheld"
    assert result["all"] == [] and result["manual_fix"] == []


def test_no_candidates_is_failed(tmp_path, monkeypatch):
    class Empty(_Fake):
        def generate(self, *args, **kwargs):
            return []

    result, log = _run(tmp_path, Empty(tmp_path, []), monkeypatch, candidates=2)
    assert result["outcome"] == "failed" and log["three_stage"]["outcome"] == "failed"


def test_review_images_respects_max_attempts(tmp_path, monkeypatch):
    image = tmp_path / "a.png"
    image.write_bytes(b"x")
    report = FinalReview()
    report.add("57", "形", "耳")
    report.add("57", "左右反転", "左右反転: 番号")
    calls = []

    def redraw(original, method, prompt):
        calls.append(method)
        return []

    final_review.review_images([image], [final_review.Member({}, "humanoid", {}, {})], tmp_path, {}, redraw,
                               inspected={"a.png": (report, _inspection())}, max_attempts=1)
    assert calls == ["redraw"]


# ── 呼び出しの記録 ─────────────────────────────────

def test_openai_usage_records_only_inside_a_scope():
    from types import SimpleNamespace

    from src.utils import openai_usage

    def create(self, **kwargs):
        return SimpleNamespace(usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5, total_tokens=15))

    def edit(self, **kwargs):
        return SimpleNamespace(data=[1, 2], usage=None)

    wrapped, image = openai_usage._wrap(create, "chat"), openai_usage._wrap(edit, "image_edit")
    wrapped(None, model="gpt-x")              # 範囲の外は記録しない
    with openai_usage.run_scope() as usage:
        wrapped(None, model="gpt-x")
        image(None, model="gpt-image-1")
        summary = usage.summary()
    assert summary["totals"]["calls"] == 2
    assert summary["totals"]["image_calls"] == 1 and summary["totals"]["total_tokens"] == 15
    assert summary["calls"][1]["images"] == 2
    assert openai_usage.current() is None


def test_openai_usage_records_failures():
    from src.utils import openai_usage

    def broken(self, **kwargs):
        raise RuntimeError("down")

    with openai_usage.run_scope() as usage:
        with pytest.raises(RuntimeError):
            openai_usage._wrap(broken, "responses")(None, model="m")
    assert usage.summary()["totals"]["failed"] == 1


# ── 比較の集計 ────────────────────────────────────

def _compare():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "route_compare", Path(__file__).resolve().parents[1] / "scripts" / "route_compare.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("route_compare", module)    # dataclass が自分のモジュールを引けるように
    spec.loader.exec_module(sys.modules["route_compare"])
    module = sys.modules["route_compare"]
    return module


def test_newcombe_lower_bound_matches_the_plan():
    compare = _compare()
    # 2026-12-17 の案（Claude Doc）に載せた 30 組の例: 合格・合格・不合格（δ = 20 ポイント）
    assert compare.newcombe_paired_lower(14, 5, 3, 8) > -0.20
    assert compare.newcombe_paired_lower(14, 4, 4, 8) > -0.20
    assert compare.newcombe_paired_lower(14, 3, 5, 8) == pytest.approx(-0.221, abs=0.002)
    assert compare.newcombe_paired_lower(14, 3, 5, 8) < -0.20


def _summary(tmp_path, name, images, *, three=None, openai_images=0):
    import json

    run = tmp_path / name
    run.mkdir()
    data = {"gemini_usage": {"totals": {"image_calls": images, "text_calls": 0}},
            "openai_usage": {"totals": {"calls": 9, "image_calls": openai_images, "total_tokens": 900}}, "elapsed_seconds": 100.0}
    if three:
        data["three_stage"] = three
    (run / "pipeline_summary.json").write_text(json.dumps(data), encoding="utf-8")
    return run


def test_route_compare_reports_interim_and_final(tmp_path, capsys):
    compare = _compare()
    three = {"outcome": "adopted", "selected": "c/2.png",
             "candidates": [{"image": "c/1.png"}, {"image": "c/2.png"}, {"image": "c/3.png"}]}
    rows = ["pair,five_run,three_run,five_adopted,three_adopted,five_api_usd,three_api_usd"]
    for index in range(30):
        five = _summary(tmp_path, f"five{index}", 5)
        three_run = _summary(tmp_path, f"three{index}", 3, three=three)
        rows.append(f"{index},{five},{three_run},{int(index % 3 != 0)},{int(index % 3 != 1)},0.6,0.4")
    table = tmp_path / "pairs.csv"
    table.write_text("\n".join(rows[:11]) + "\n", encoding="utf-8")
    assert compare.main([str(table)]) == 0
    interim = capsys.readouterr().out
    assert "中間" in interim and "10 組の中間集計" in interim and "2 枚目 10 組" in interim

    table.write_text("\n".join(rows) + "\n", encoding="utf-8")
    report = compare.evaluate(compare.read_pairs(table))
    assert report.stage == "final" and report.call_reduction == pytest.approx(0.4)
    assert report.cost_per_adopted_three < report.cost_per_adopted_five
    assert report.passed is report.noninferior


def test_route_compare_rejects_unknown_verdicts(tmp_path):
    compare = _compare()
    table = tmp_path / "pairs.csv"
    table.write_text("pair,five_run,three_run,five_adopted,three_adopted\n1,,,1,yes\n", encoding="utf-8")
    assert compare.main([str(table)]) == 1


# ── パイプラインからの経路 ─────────────────────────

def test_pipeline_routes_three_stage_pack_runs(tmp_path, monkeypatch):
    """pack の route: three_stage で 3 段へ入り、OpenAI のプロンプト加工・ラフ・Stage 4 を通らない (API は呼ばない)。"""
    from src.pipeline import image_pipeline
    from src.utils import find_character

    if find_character(25, "#Works_NumberTales") is None:
        pytest.skip("CreationsAI のサブモジュールが無い環境")
    seen = {}

    def unexpected(*_args, **_kwargs):
        raise AssertionError("5 段のステージが呼ばれた")

    def fake_collect(*_args, observation_cache_dir=None, **_kwargs):
        seen["cache_dir"] = observation_cache_dir
        return {"record": find_character(25, "#Works_NumberTales"),
                "spec": {"char_name": "25", "violation_features": []},
                "references": {"urls": [], "local_paths": []}}

    def fake_run(record, form, *, candidates, prompts, log, **_kwargs):
        seen.update(candidates=candidates, prompt=prompts["base_gemini"])
        log["three_stage"] = {"route": "three_stage", "outcome": "manual_fix"}
        return {"candidates": [], "all": [], "canva": [], "manual_fix": [], "outcome": "manual_fix"}

    monkeypatch.setattr(image_pipeline, "_screen_content", lambda *a, **k: False)
    for name in ("refine_prompt_dual", "generate_rough_images", "correct_rough_images", "generate_final_images"):
        monkeypatch.setattr(image_pipeline, name, unexpected)
    monkeypatch.setattr(image_pipeline, "collect_character_data", fake_collect)
    monkeypatch.setattr(image_pipeline, "add_design_reference", lambda prompts, _spec: prompts)
    monkeypatch.setattr(three_stage, "run", fake_run)
    monkeypatch.setattr(three_stage, "deterministic_prompts", lambda *a, **k: {"base_gemini": "BASE", "gemini": "BASE"})
    out = tmp_path / "out"
    result = image_pipeline._run_image_pipeline(
        25, "humanoid", out_dir=str(out), scene="図書館で本を読んでいる", skip_canva=True, tripo_check=False,
        prompt_pack={"schema": "prompt-pack/v1"}, route="three_stage", candidate_count=2)
    assert seen == {"cache_dir": Path(out) / "_cache" / "design_reference", "candidates": 2, "prompt": "BASE"}
    assert result.route == "three_stage" and result.status == "manual_fix"
    assert result.three_stage["outcome"] == "manual_fix"


def test_candidate_slots_remain_distinct_after_a_failed_draw(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_IMAGE_SLEEP", "0")

    def generate(record, form, work_key, out_dir, prompt):
        if out_dir.name == "02":
            return []
        out_dir.mkdir(parents=True)
        return [out_dir / "same-second.png"]

    results = three_stage.generate_candidates({}, "humanoid", "work", tmp_path, "", 3, generate)
    assert results == [(1, tmp_path / "01/same-second.png"), (3, tmp_path / "03/same-second.png")]


def test_incomplete_quality_review_uses_manual_fix(tmp_path, monkeypatch):
    unchecked = (_report(complete=False), {**_inspection(), "unverified": ["数え上げが未確認"]})
    result, log = _run(tmp_path, _Fake(tmp_path, [unchecked, unchecked]), monkeypatch, candidates=2)
    assert result["outcome"] == "manual_fix" and result["all"] == []
    assert log["stage5_content"]["manual_fix/img1.png"]["source"] == "stage5_final/candidates/01/img1.png"


def test_gcs_saves_only_content_cleared_manual_fix_images(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    from src.mcp_server import output_sink

    root = tmp_path / "run"
    folder = root / "manual_fix"
    folder.mkdir(parents=True)
    paths = [folder / name for name in ("clear.png", "blocked.png", "unrecorded.png")]
    for path in paths:
        path.write_bytes(b"image")
    (root / "pipeline_summary.json").write_text(json.dumps({
        "stage5_paths": {"manual_fix": [str(path) for path in paths]},
        "content_review": {"manual_fix/clear.png": {"status": "clear"},
                           "manual_fix/blocked.png": {"status": "violation"}},
    }), encoding="utf-8")
    stored = []
    def blob(key):
        return SimpleNamespace(upload_from_filename=lambda filename: stored.append(key))
    monkeypatch.setattr(output_sink, "_bucket", lambda: SimpleNamespace(blob=blob))
    result = output_sink.store_run(str(root))
    assert result["stored"] == stored
    assert [key.split("/runs/run/")[-1] for key in stored] == ["manual_fix/clear.png", "pipeline_summary.json"]


def test_route_compare_waits_for_full_cost_and_counts_openai_images(tmp_path):
    compare = _compare()
    five_dir = _summary(tmp_path, "five", 5)
    three_dir = _summary(tmp_path, "three", 3, openai_images=2)
    five = compare.read_run(str(five_dir), 0.6)
    three = compare.read_run(str(three_dir))
    paired = compare.Pair("1", True, True, five, three)
    report = compare.evaluate([paired], target=1)
    assert report.stage == "final" and report.call_reduction == 0 and report.passed is None
    assert "保留" in compare.render(report)
    three.api_usd = 0.4
    assert compare.evaluate([paired], target=1).passed is False
    three.image_counts_complete = False
    report = compare.evaluate([paired], target=1)
    assert report.call_reduction is None and report.passed is None


def test_newcombe_paired_lower_matches_published_table():
    compare = _compare()
    assert compare.newcombe_paired_lower(20, 12, 2, 16, z=1.95996398454) == pytest.approx(0.0562, abs=0.0001)


def test_openai_usage_wraps_what_exists_and_marks_missing_as_incomplete(monkeypatch):
    """古い SDK で responses が無くても chat などは包み、記録を「不完全」にする（Codex のレビュー指摘）。"""
    import types

    from src.utils import openai_usage

    class Chat:
        def create(self, **kwargs):
            return types.SimpleNamespace(usage=None)

    module = types.ModuleType("fake_openai_chat")
    module.Chat = Chat
    monkeypatch.setitem(sys.modules, "fake_openai_chat", module)
    monkeypatch.setattr(openai_usage, "_TARGETS", (("fake_openai_chat", "Chat", "create", "chat"),
                                                   ("fake_openai_missing", "Responses", "create", "responses")))
    monkeypatch.setattr(openai_usage, "_WRAPPED", set())
    with openai_usage.run_scope() as usage:
        Chat().create(model="gpt-x")
        summary = usage.summary()
    assert summary["totals"]["calls"] == 1
    assert summary["complete"] is False and summary["instrumented"] == ["chat"]


def test_route_compare_excludes_runs_with_incomplete_openai_records(tmp_path):
    import json

    compare = _compare()
    run = _summary(tmp_path, "run", 3)
    data = json.loads((run / "pipeline_summary.json").read_text(encoding="utf-8"))
    data["openai_usage"]["totals"]["image_calls"] = 0
    data["openai_usage"]["complete"] = False
    (run / "pipeline_summary.json").write_text(json.dumps(data), encoding="utf-8")
    assert compare.read_run(str(run)).image_counts_complete is False


def test_documented_pack_examples_load():
    """docs とモジュールの説明にある pack の例が、そのまま読み込めること。"""
    import re

    from src.pipeline import prompt_pack

    doc = (Path(__file__).resolve().parents[1] / "docs" / "usage-prompt-pack.md").read_text(encoding="utf-8")
    block = re.search(r"```yaml\n(schema: prompt-pack/v1.*?)```", doc, re.S)
    assert block, "docs の pack の例が見つからない"
    prompt_pack.parse_pack(__import__("yaml").safe_load(block.group(1)))


def test_route_compare_accepts_an_exact_30_percent_reduction(tmp_path):
    """30 組で 5段 100 回・3段 70 回はちょうど 30% 減。平均どうしの割り算の誤差で落とさない（Copilot のレビュー指摘）。"""
    compare = _compare()
    pairs = []
    for index in range(30):
        five = compare.read_run(str(_summary(tmp_path, f"five{index}", 4 if index < 10 else 3)), 0.6)
        three = compare.read_run(str(_summary(tmp_path, f"three{index}", 3 if index < 10 else 2)), 0.4)
        pairs.append(compare.Pair(str(index), True, True, five, three))
    report = compare.evaluate(pairs, target=30)
    assert report.call_reduction == pytest.approx(0.3) and report.noninferior
    assert report.passed is True


def test_manual_fix_only_run_can_be_restored_and_iterated(tmp_path, monkeypatch):
    """完成画像が無く manual_fix/ だけの 3 段の実行も、実行フォルダー名で改稿の起点に戻せる（Copilot のレビュー指摘）。"""
    import json

    from src.mcp_server import output_sink
    from src.utils import iterate

    run = "20261217_120000_pipeline_humanoid_num25"
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
    rel = "manual_fix/num025_humanoid_01.png"
    withheld = "manual_fix/num025_humanoid_02.png"
    summary = {"status": "manual_fix",
               "stage5_paths": {"all": [], "manual_fix": [f"output/{run}/{rel}", f"output/{run}/{withheld}"]},
               "content_review": {rel: {"status": "clear"}, withheld: {"status": "blocked"}}}
    store: dict[str, bytes] = {}

    class _Blob:
        def __init__(self, key):
            self.key = key

        def upload_from_filename(self, path):
            store[self.key] = Path(path).read_bytes()

    class _Bucket:
        def blob(self, key):
            return _Blob(key)

    local = tmp_path / "local" / run
    for name in (rel, withheld):
        (local / name).parent.mkdir(parents=True, exist_ok=True)
        (local / name).write_bytes(png)
    (local / "pipeline_summary.json").write_text(json.dumps(summary), encoding="utf-8")
    assert iterate._pipeline_final(local) == local / rel

    monkeypatch.setattr(output_sink, "_bucket", lambda: _Bucket())
    monkeypatch.delenv("GCS_PREFIX", raising=False)
    output_sink.store_run(str(local))
    assert not any(key.endswith(withheld) for key in store)      # 内容判定を通らなかった画像は置かない

    def read_object(key, limit):
        if key not in store:
            raise ValueError(key)
        return store[key]

    monkeypatch.setattr(output_sink, "read_object", read_object)
    restored = output_sink.restore_run(run, tmp_path / "restored")
    assert restored is not None and (restored / rel).read_bytes() == png
    assert iterate._pipeline_final(restored) == restored / rel
