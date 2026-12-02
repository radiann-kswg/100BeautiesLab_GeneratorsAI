import pytest

from src.mcp_server import server
from src.pipeline import correction_generator as correction, final_generator, final_review, image_pipeline


_CLEAN = dict(violations=[], missing=[], composition_issues=[], overall_ok=True, skipped=False)
_COUNTED = dict(tail_tips=[], numbers=[], figure_count=1)


@pytest.mark.parametrize("joint", [False, True])
@pytest.mark.parametrize("outcome", ["same", "new_issue", "incomplete", "clean"])
def test_stage5_keeps_only_a_completed_improvement(tmp_path, monkeypatch, joint, outcome):
    original, candidate = tmp_path / "first.png", tmp_path / "retry.png"
    members = [final_review.Member({"data": {"Num": 25}}, "corefolder", {}, {})]
    if joint:
        members.append(final_review.Member({"data": {"Num": 52}}, "corefolder", {}, {}))
    initial = dict(_CLEAN, missing=["耳: 設定の狐耳"], violations=["番号: 大きすぎる"])
    next_result = {
        "same": initial,
        "new_issue": dict(_CLEAN, violations=["配色: 袖の色が違う"]),
        "incomplete": correction._unverified("応答なし"),
        "clean": _CLEAN,
    }[outcome]
    seen = []

    def inspect(image, spec, **_):
        seen.append(spec["inspection_subject"])
        if len(seen) in (1, len(members) + 1):
            return initial if image == original else next_result
        return _CLEAN

    def redraw(image, method, prompt):
        assert image == original and method == "redraw" and "設定の狐耳" in prompt
        return [candidate]

    monkeypatch.setattr(correction, "_analyze_rough_with_openai", inspect)
    monkeypatch.setattr(final_review, "measure", lambda *_, **_kw: _COUNTED)
    monkeypatch.setattr(correction, "check_joint_identity_mixing", lambda *_, **_kw: {"mixed": [], "skipped": False})
    log = {}
    kept = final_review.review_images([original], members, tmp_path, log, redraw)
    assert kept == [candidate if outcome == "clean" else original]
    retry, = log["stage5_retries"]
    assert retry["accepted"] is (outcome == "clean")
    assert len(log["stage5_inspection"]) == 2
    assert len(log["stage5_inspection"]["first.png"]["members"]) == len(members)
    assert all(bool(name) is joint for name in seen)


def test_stage5_rejects_side_edit_when_composition_changes(tmp_path, monkeypatch):
    original, candidate = tmp_path / "original.png", tmp_path / "changed.png"
    spec = final_review.Member({}, "corefolder", {}, {})
    verdicts = iter([dict(_CLEAN, violations=["左右反転: 番号"]), _CLEAN])
    monkeypatch.setattr(correction, "_analyze_rough_with_openai", lambda *_, **_kw: next(verdicts))
    monkeypatch.setattr(final_review, "measure", lambda *_, **_kw: _COUNTED)
    monkeypatch.setattr(correction, "check_side_edit",
                        lambda *_: {"accepted": False, "rest_preserved": False})

    def redraw(image, method, text):
        assert image == original and method == "side_edit" and "画面全体" in text
        return [candidate]

    log = {}
    assert final_review.review_images([original], [spec], tmp_path, log, redraw) == [original]
    assert log["stage5_retries"][0]["side_edit_check"]["rest_preserved"] is False


def test_failed_stage4_repair_is_not_a_final_reference(tmp_path, monkeypatch):
    rough, clean = tmp_path / "first.png", tmp_path / "second.png"
    rough.touch()
    clean.touch()
    bad = dict(_CLEAN, overall_ok=False, violations=["左右反転: 番号"])
    monkeypatch.setattr(correction, "_analyze_rough_with_openai",
                        lambda image, *_, **_kw: bad if image == rough else _CLEAN)
    monkeypatch.setattr(correction, "_apply_correction_openai", lambda *_, **_kw: [])
    monkeypatch.setattr(correction, "_apply_correction_gemini", lambda *_, **_kw: [])
    result = correction.correct_rough_images({}, "corefolder", {"gemini": [rough, clean]}, {}, {}, tmp_path)
    assert result["passed"] == result["all"] == [clean]
    assert result["needs_regen"] == [rough]

    def synth(_record, _form, rough_paths, **_):
        assert rough_paths == [clean]
        return [clean]

    monkeypatch.setattr(final_generator, "_synthesize_with_gemini", synth)
    assert final_generator.generate_final_images({}, "corefolder", result, tmp_path, skip_canva=True)["all"] == [clean]


def test_mcp_reports_joint_stage4_and_stage5_details(tmp_path, monkeypatch):
    monkeypatch.setattr(server.output_sink, "publish", lambda *_, **_kw: [])
    monkeypatch.setattr(server.output_sink, "publish_intermediate", lambda *_, **_kw: [])
    monkeypatch.setattr(server.output_sink, "current_sink", lambda: "local")
    result = image_pipeline.MultiCharPipelineResult([25, 52], ["corefolder", "corefolder"], "work", str(tmp_path))
    result.stage4_paths = {"char_025": ["25.png"], "char_052": ["52.png"], "best_per_char": ["25.png", "52.png"]}
    result.stage5_inspection = {"final.png": {"members": {"25": _CLEAN, "52": _CLEAN}}}
    result.stage5_retries = [{"accepted": False}]
    response = server._run_and_publish(result)
    assert response["stage_summary"]["stage4"]["count"] == 2
    assert response["stage5_inspection"] == result.stage5_inspection
    assert response["stage5_retries"] == result.stage5_retries
