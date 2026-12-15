"""Gemini 呼び出しの記録と 1 回の実行あたりの画像の上限（Issue #112）。課金のある API は呼ばない。"""
import asyncio
import json
import sys
import threading
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.gemini import generate as g
from src.utils import gemini_text, gemini_usage

_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


class _Types:
    class Part:
        @staticmethod
        def from_text(text):
            return text

    class Modality:
        IMAGE = "IMAGE"

    @staticmethod
    def GenerateContentConfig(**kwargs):
        return kwargs

    @staticmethod
    def ImageConfig(**kwargs):
        return kwargs


class _ImageModels:
    def __init__(self):
        self.calls = 0

    def generate_content(self, **kwargs):
        self.calls += 1
        return SimpleNamespace(usage_metadata=SimpleNamespace(
            prompt_token_count=100, candidates_token_count=1290, total_token_count=1390))


def _run_loop(tmp_path, monkeypatch, count, limit):
    monkeypatch.setenv("GEMINI_MAX_IMAGE_CALLS_PER_RUN", str(limit))
    monkeypatch.setattr(g, "_extract_generated_image_bytes", lambda resp: [_PNG])
    monkeypatch.setattr(g.time, "sleep", lambda _s: None)
    client = SimpleNamespace(models=_ImageModels())
    saved, results, errors = [], [], []
    with gemini_usage.run_scope() as usage:
        g._generate_loop(usage, "stage3_rough", count, 52, "humanoid", tmp_path, client, _Types,
                         "models/m", "prompt", [], 0, saved, results, errors)
        return client.models.calls, saved, results, usage.summary()


def test_limit_env_parsing(monkeypatch):
    for raw, want in [(None, 0), ("", 0), ("0", 0), ("-2", 0), ("abc", 0), ("12", 12)]:
        if raw is None:
            monkeypatch.delenv("GEMINI_MAX_IMAGE_CALLS_PER_RUN", raising=False)
        else:
            monkeypatch.setenv("GEMINI_MAX_IMAGE_CALLS_PER_RUN", raw)
        assert gemini_usage.max_image_calls() == want


def test_calls_are_recorded_with_tokens(tmp_path, monkeypatch):
    calls, saved, results, summary = _run_loop(tmp_path, monkeypatch, count=2, limit=0)
    assert calls == 2 and len(saved) == 2
    assert [c["stage"] for c in summary["calls"]] == ["stage3_rough", "stage3_rough"]
    assert summary["calls"][0]["usage"]["total_token_count"] == 1390
    assert summary["totals"]["image_calls"] == 2
    assert summary["totals"]["total_token_count"] == 2780
    assert summary["by_model"]["image:models/m"]["calls"] == 2
    assert summary["image_limit_reached"] is False


def test_limit_skips_remaining_images(tmp_path, monkeypatch):
    calls, saved, results, summary = _run_loop(tmp_path, monkeypatch, count=4, limit=2)
    assert calls == 2, "上限を超えて API を呼んでいる"
    assert [r["status"] for r in results] == ["ok", "ok", "skipped_limit", "skipped_limit"]
    assert summary["skipped_images"] == 2
    assert summary["image_limit_reached"] is True


def test_limit_spans_generate_calls_in_one_run(tmp_path, monkeypatch):
    """パイプラインの中で generate_image を何度呼んでも、上限は実行全体で数える。"""
    monkeypatch.setenv("GEMINI_MAX_IMAGE_CALLS_PER_RUN", "3")
    with gemini_usage.run_scope() as outer:
        with gemini_usage.run_scope() as inner:
            assert inner is outer
        assert [outer.reserve_image_call() for _ in range(4)] == [True, True, True, False]
    with gemini_usage.run_scope() as fresh:
        assert fresh is not outer and fresh.reserve_image_call()


def test_retry_does_not_consume_the_limit(tmp_path, monkeypatch):
    """429 の再試行は 1 枚分の枠の中で行い、枠を余分に取らない。"""
    monkeypatch.setenv("GEMINI_MAX_IMAGE_CALLS_PER_RUN", "1")
    monkeypatch.setattr(g.time, "sleep", lambda _s: None)
    attempts = {"n": 0}

    class _Flaky:
        def generate_content(self, **kwargs):
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise RuntimeError("429 RESOURCE_EXHAUSTED")
            return SimpleNamespace(usage_metadata=None)

    monkeypatch.setattr(g, "_extract_generated_image_bytes", lambda resp: [_PNG])
    saved, results, errors = [], [], []
    with gemini_usage.run_scope() as usage:
        g._generate_loop(usage, "standalone", 1, 52, "humanoid", tmp_path, SimpleNamespace(models=_Flaky()),
                         _Types, "m", "p", [], 0, [], results, errors)
        assert attempts["n"] == 2 and usage.image_calls == 1
        assert results[0]["status"] == "ok"


def test_runs_in_threads_are_kept_apart():
    seen = {}

    def job(name, n):
        with gemini_usage.run_scope() as usage:
            for _ in range(n):
                usage.record(kind="image", model="m", stage=name, ok=True)
            seen[name] = usage.summary()["totals"]["calls"]

    threads = [threading.Thread(target=job, args=(f"j{i}", i + 1)) for i in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert seen == {"j0": 1, "j1": 2, "j2": 3}


def test_text_client_records_purpose_and_failure(monkeypatch):
    class _Models:
        def generate_content(self, *, model, **kwargs):
            if kwargs.get("contents") == "boom":
                raise ValueError("bad")
            return SimpleNamespace(text="ok", usage_metadata=SimpleNamespace(total_token_count=7))

    monkeypatch.setattr(gemini_text.genai, "Client", lambda **kw: SimpleNamespace(models=_Models()))
    client = gemini_text.text_client("dummy", "prompt_refine")
    assert client.models.generate_content(model="t", contents="x").text == "ok"   # 実行の外では記録しない
    with gemini_usage.run_scope() as usage:
        client.models.generate_content(model="t", contents="x")
        try:
            client.models.generate_content(model="t", contents="boom")
        except ValueError:
            pass
        summary = usage.summary()
    assert [(c["kind"], c["stage"], c["ok"]) for c in summary["calls"]] == [
        ("text", "prompt_refine", True), ("text", "prompt_refine", False)]
    assert summary["totals"]["text_calls"] == 2 and summary["totals"]["total_token_count"] == 7
    assert summary["calls"][1]["error"] == "ValueError"


def test_image_response_without_an_image_is_recorded_as_failed(tmp_path, monkeypatch):
    monkeypatch.setattr(g, "_extract_generated_image_bytes", lambda response: [])
    results = []
    with gemini_usage.run_scope() as usage:
        g._generate_loop(usage, "stage3_rough", 1, 52, "humanoid", tmp_path,
                         SimpleNamespace(models=_ImageModels()), _Types, "m", "p", [], 0, [], results, [])
        call, = usage.calls
    assert results[0]["status"] == "failed"
    assert call["ok"] is False and call["error"] == "missing_image"
    assert call["usage"]["total_token_count"] == 1390


def test_natural_parse_is_included_in_cli_and_mcp_run_logs(tmp_path, monkeypatch):
    from src.mcp_server import server
    from src.pipeline import image_pipeline, natural_parser

    def parse(text, *, prefer_gemini):
        assert prefer_gemini
        gemini_usage.record_text_call("t", "natural_parse", ok=True)
        return [{"num": 57, "form": "humanoid"}]

    def pipeline(**kwargs):
        result = image_pipeline.PipelineResult(57, "humanoid", "#Works_NumberTales", str(tmp_path))
        image_pipeline._save_summary(tmp_path, result, datetime.now())
        return result

    monkeypatch.setattr(natural_parser, "parse_generation_request", parse)
    monkeypatch.setattr(image_pipeline, "run_image_pipeline", pipeline)
    monkeypatch.setattr(sys, "argv", ["image_pipeline", "--natural", "57", "--prefer-gemini-parse"])
    image_pipeline.main()
    summary_path = tmp_path / "pipeline_summary.json"
    cli_usage = json.loads(summary_path.read_text(encoding="utf-8"))["gemini_usage"]
    assert [call["stage"] for call in cli_usage["calls"]] == ["natural_parse"]
    assert gemini_usage.current() is None

    monkeypatch.setattr(server, "_run_and_publish", lambda result: {})
    monkeypatch.setattr(server.MANAGER, "submit", lambda kind, params, job, **kwargs: job())
    monkeypatch.setattr(server, "_submit_response", json.dumps)
    params = server.GenerateFromNaturalInput(text="57", prefer_gemini_parse=True)
    reply = json.loads(asyncio.run(server.numbertales_generate_from_natural(params)))
    assert reply["gemini_usage"] == cli_usage
    assert json.loads(summary_path.read_text(encoding="utf-8"))["gemini_usage"] == cli_usage


def test_mcp_job_result_returns_gemini_usage(monkeypatch, tmp_path):
    """MCP のジョブ結果に gemini_usage が載り、GCS を読まずに集計できる（#112）。"""
    pytest.importorskip("mcp")
    from src.mcp_server import server

    monkeypatch.setattr(server.output_sink, "publish", lambda paths, **kw: [])
    monkeypatch.setattr(server.output_sink, "publish_intermediate", lambda paths, **kw: [])
    monkeypatch.setattr(server.output_sink, "store_run", lambda run_dir: {})
    monkeypatch.setattr(server.output_sink, "current_sink", lambda: "local")
    usage = {"totals": {"calls": 3}, "image_limit_reached": False}
    summary = server._run_and_publish({"status": "ok", "pipeline_dir": str(tmp_path / "run"),
                                       "gemini_usage": usage})
    assert summary["gemini_usage"] == usage
    assert server._run_and_publish({"status": "ok"})["gemini_usage"] is None
