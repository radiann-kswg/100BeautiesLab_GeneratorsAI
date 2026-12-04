from datetime import datetime
from unittest.mock import AsyncMock, Mock
import json

import pytest
from PIL import Image

from src.pipeline import image_pipeline as pipeline
from src.pipeline import tripo_review as tripo


def observations(status="consistent"):
    return {aspect: {"status": status, "evidence": "判定根拠"} for aspect in tripo.ASPECTS}


def test_joint_findings_keep_tail_claims_unverified_and_visible_mismatch(monkeypatch):
    reply = {"1": observations(), "2": observations()}
    reply["2"]["pose"]["status"] = "mismatch"
    ask = Mock(return_value=reply)
    monkeypatch.setattr(tripo, "_ask_openai_json", ask)
    cast = [({"data": {"Num": n}}, "humanoid") for n in [42, 58]]
    report = tripo.inspect_views("original", {v: v for v in tripo.VIEWS}, cast, "読書")
    assert [x["image_url"]["url"] for x in ask.call_args.args[1] if "image_url" in x] == ["original", *tripo.VIEWS]
    assert report["assessment"] == "mismatch"
    checks = report["characters"][0]["checks"]
    assert checks["laterality"]["status"] == "consistent"
    for aspect in ("tail_shape", "tail_count"):
        assert checks[aspect]["status"] == "unverified"
        assert checks[aspect]["model_status"] == "consistent"
    del reply["2"]
    with pytest.raises(ValueError):
        tripo.inspect_views("original", {v: v for v in tripo.VIEWS}, cast, "読書")


def test_missing_inspector_key_spends_no_tripo_credits(tmp_path, monkeypatch):
    monkeypatch.setenv("TRIPO_API_KEY", "test-only")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    generate = AsyncMock()
    monkeypatch.setattr(tripo, "_multiview", generate)
    report = tripo.check_first_final([tmp_path / "final.jpg"], tmp_path, [], "")
    assert report["status"] == "unverified" and "OPENAI_API_KEY" in report["reason"]
    generate.assert_not_called()


def test_incomplete_inspection_keeps_one_task_and_partial_run(tmp_path, monkeypatch):
    monkeypatch.setenv("TRIPO_API_KEY", "test-only")
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    image = tmp_path / "first.png"
    Image.new("RGB", (4, 4)).save(image)
    async def generate(path, report):
        assert path == image
        report["task_id"] = "existing-task"
        return {v: v for v in tripo.VIEWS}
    monkeypatch.setattr(tripo, "_multiview", generate)
    monkeypatch.setattr(tripo, "_ask_openai_json", Mock(return_value={"1": {"pose": {}}}))
    run = pipeline.PipelineResult(57, "humanoid", "NumberTales", str(tmp_path), status="ok")
    run.tripo_review = tripo.check_first_final([image, tmp_path / "second.png"], tmp_path, [({}, "humanoid")], "")
    pipeline._save_summary(tmp_path, run, datetime.now())
    saved = json.loads((tmp_path / "pipeline_summary.json").read_text("utf-8"))
    assert saved["status"] == "partial"
    assert saved["tripo_review"]["status"] == "unverified"
    assert saved["tripo_review"]["task_id"] == "existing-task" and image.exists()


@pytest.mark.parametrize(("balance", "frozen", "start"), [(9, 0, False), (9, 10, False), (15, 10, True), (10, 0, True)])
def test_tripo_credit_reserve(monkeypatch, tmp_path, balance, frozen, start):
    import asyncio

    client = AsyncMock()
    from tripo3d import TaskStatus
    client.get_balance.return_value.balance = balance
    client.get_balance.return_value.frozen = frozen
    task = client.wait_for_task.return_value
    task.status = TaskStatus.SUCCESS
    for view in tripo.VIEWS:
        setattr(task.output, f"{view}_view_url", f"https://example.org/{view}")
    client.__aenter__.return_value = client
    monkeypatch.setattr("tripo3d.TripoClient", lambda: client)
    report = {}
    views = asyncio.run(tripo._multiview(tmp_path / "final.png", report))
    assert bool(views) == start
    assert client.generate_multiview_image.await_count == int(start)
    if not start:
        assert "10" in report["reason"]


def test_canva_limit_preserves_every_remaining_original(monkeypatch, tmp_path):
    from src.canva.generate import CanvaLimitError
    from src.pipeline import final_generator

    monkeypatch.setenv("CANVA_ACCESS_TOKEN", "test-only")
    export = Mock(side_effect=[["first-export"], CanvaLimitError("429")])
    monkeypatch.setattr(final_generator, "_export_canva", export)
    result = final_generator.finish_canva(["one", "two", "three"], [({}, "corefolder")], tmp_path, "test", False)
    assert result["all"] == ["first-export", "two", "three"]
    assert export.call_count == 2


@pytest.mark.parametrize("case, expected", [
    ("by_request", []),
    ("no_token", ["CANVA_ACCESS_TOKEN が未設定のため、清書 2 枚は Canva で仕上げていません"]),
    ("limit", ["1 枚目: 429。この清書から後ろの 2 枚は元画像のまま"]),
    ("failed", ["1 枚目: HTTP 401。元画像のまま", "2 枚目: HTTP 401。元画像のまま"]),
])
def test_canva_records_why_a_requested_finish_was_left_out(monkeypatch, tmp_path, case, expected):
    # 2026-12-03 の 58 の本番実行で、仕上げを依頼したのに書き出しが 0 枚になり、理由が記録に無かった
    from src.canva.generate import CanvaLimitError
    from src.pipeline import final_generator

    def export(cast, src, stage_dir, work_key, index, failures):
        if case == "limit":
            raise CanvaLimitError("429")
        failures.extend(["HTTP 401", "HTTP 401"])
        return []

    monkeypatch.setattr(final_generator, "_export_canva", export)
    if case == "no_token":
        monkeypatch.delenv("CANVA_ACCESS_TOKEN", raising=False)
    else:
        monkeypatch.setenv("CANVA_ACCESS_TOKEN", "test-only")
    log = {}
    result = final_generator.finish_canva(["one", "two"], [({}, "corefolder")], tmp_path, "test",
                                          case == "by_request", log)
    assert result == {"synth": ["one", "two"], "canva": [], "all": ["one", "two"]}
    assert log.get("stage5_canva_skipped", []) == expected


def test_canva_export_reports_a_rejected_token(monkeypatch, tmp_path):
    import urllib.error
    from src.canva import generate

    monkeypatch.setenv("CANVA_ACCESS_TOKEN", "test-only")
    image = tmp_path / "final.png"
    Image.new("RGB", (8, 8)).save(image)
    rejected = urllib.error.HTTPError("https://example.invalid", 401, "Unauthorized", {}, None)
    monkeypatch.setattr(generate, "_upload_asset", Mock(side_effect=rejected))
    failures = []
    assert generate.export_via_canva(num=57, out_dir=str(tmp_path / "out"), from_image=str(image),
                                     failures=failures) == []
    assert failures == ["Canva の API が HTTP 401 を返しました（アクセストークンが無効か期限切れ）"]


def test_joint_canva_title_names_both_characters(monkeypatch, tmp_path):
    from src.pipeline import final_generator
    from src.utils.dataset import find_character, extract_char_name

    monkeypatch.setenv("CANVA_ACCESS_TOKEN", "test-only")
    export = Mock(return_value=[])
    monkeypatch.setattr("src.canva.generate.export_via_canva", export)
    cast = [(find_character(num), "corefolder") for num in (20, "2-alt")]
    final_generator.finish_canva([tmp_path / "joint.jpg"], cast, tmp_path, "#Works_NumberTales", False)
    title = export.call_args.kwargs["title"]
    assert f"#20 {extract_char_name(cast[0][0])}" in title
    assert f"#2B {extract_char_name(cast[1][0])}" in title


def _client(status="success", views=None, output=True):
    from tripo3d import TaskStatus

    client = AsyncMock()
    client.__aenter__.return_value = client
    client.get_balance.return_value.balance = 50
    client.generate_multiview_image.return_value = "mv-task"
    task = client.wait_for_task.return_value
    task.status = TaskStatus(status)
    task.output = Mock() if output else None
    for view in tripo.VIEWS if output else ():
        url = f"https://signed.example/{view}?Signature=secret" if view in (tripo.VIEWS if views is None else views) else None
        setattr(task.output, f"{view}_view_url", url)
    return client


@pytest.mark.parametrize(("client", "expected"), [
    (_client(status="expired"), "expired で終了"),
    (_client(status="failed"), "failed で終了"),
    (_client(output=False), "出力が空（生成物の期限切れを含む）"),
    (_client(views=()), "出力が空"),
    (_client(views=("front", "back", "right")), "left が欠落"),
])
def test_unusable_views_stay_unverified_with_a_reason(tmp_path, monkeypatch, client, expected):
    """#61: 期限切れ・空・欠落の4視点を確認済みにせず、照合へ回さない。キーや署名付きURLを残さない。"""
    monkeypatch.setenv("TRIPO_API_KEY", "test-only-key")
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-key")
    monkeypatch.setattr("tripo3d.TripoClient", lambda: client)
    ask = Mock()
    monkeypatch.setattr(tripo, "_ask_openai_json", ask)
    image = tmp_path / "first.png"
    Image.new("RGB", (4, 4)).save(image)
    report = tripo.check_first_final([image], tmp_path, [({}, "humanoid")], "")
    assert report["status"] == "unverified" and expected in report["reason"]
    assert report["task_id"] == "mv-task" and image.exists()
    ask.assert_not_called()
    text = json.dumps(report, ensure_ascii=False)
    assert "https://" not in text and "Signature" not in text and "test-only-key" not in text


def test_inspector_error_names_the_stage_without_urls(tmp_path, monkeypatch):
    """#61: 照合側のエラー（URL失効を含む）も段階と例外型だけを残し、尾の判定は出さない。"""
    monkeypatch.setenv("TRIPO_API_KEY", "test-only-key")
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-key")
    monkeypatch.setattr("tripo3d.TripoClient", lambda: _client())
    monkeypatch.setattr(tripo, "_ask_openai_json",
                        Mock(side_effect=RuntimeError("cannot fetch https://signed.example/left?Signature=secret")))
    image = tmp_path / "first.png"
    Image.new("RGB", (4, 4)).save(image)
    report = tripo.check_first_final([image], tmp_path, [({}, "humanoid")], "")
    assert report["status"] == "unverified" and "characters" not in report
    assert report["reason"] == "原画と4視点の照合が未完了（4視点のURL失効を含む） (RuntimeError)"
    assert "https://" not in json.dumps(report, ensure_ascii=False)


def test_tripo_api_error_keeps_only_the_numeric_code(tmp_path, monkeypatch):
    from tripo3d.exceptions import TripoAPIError

    monkeypatch.setenv("TRIPO_API_KEY", "test-only-key")
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-key")
    client = _client()
    client.wait_for_task.side_effect = TripoAPIError(2006, "expired https://signed.example/x?Signature=secret")
    monkeypatch.setattr("tripo3d.TripoClient", lambda: client)
    image = tmp_path / "first.png"
    Image.new("RGB", (4, 4)).save(image)
    report = tripo.check_first_final([image], tmp_path, [({}, "humanoid")], "")
    assert report["reason"] == "Tripoの4視点生成が未完了 (TripoAPIError, code 2006)"
    assert "https://" not in json.dumps(report, ensure_ascii=False)
