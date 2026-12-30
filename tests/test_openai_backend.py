"""generate_image の既定の送り先 (OpenAI)。API は呼ばない。"""
import base64
import io
import json
from types import SimpleNamespace

import openai
from PIL import Image

from src.gemini import generate as gg
from src.openai import reference_images
from src.pipeline import correction_generator, image_pipeline, three_stage
from src.utils import gemini_usage


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8)).save(buffer, "PNG")
    return buffer.getvalue()


def test_default_backend_edits_with_numbered_roles_and_keeps_pose(tmp_path, monkeypatch):
    captured = {}

    class Images:
        def edit(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(data=[SimpleNamespace(b64_json=base64.b64encode(_png()).decode())])

    monkeypatch.delenv("GENERATORS_IMAGE_PROVIDER", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "test-not-a-real-key")
    monkeypatch.setattr(openai, "OpenAI", lambda **kwargs: (captured.update(client=kwargs),
                                                            SimpleNamespace(images=Images()))[1])
    rough = tmp_path / "rough.png"
    rough.write_bytes(_png())

    paths = gg.generate_image(num=333, form="humanoid", out_dir=str(tmp_path / "out"),
                              extra_ref_locals=[str(rough)])

    assert len(paths) == 1 and "_openai_" in paths[0].parent.name
    assert captured["client"]["max_retries"] == 0
    assert captured["model"] == reference_images.DEFAULT_MODEL and captured["quality"] == "medium"
    prompt = captured["prompt"]
    assert prompt.startswith("[Input images, in the order attached]\nImage 1（参照1）: 下絵・ラフ")
    assert "[ポーズの維持]" in prompt and "[尾の形の基準]" in prompt
    meta = json.loads((paths[0].parent / "run_meta.json").read_text(encoding="utf-8"))
    assert meta["image_backend"] == "openai"
    assert len(meta["attached_references"]) == len(captured["image"])
    assert meta["attached_references"][0]["path"] == str(rough)
    assert meta["attached_references"][0]["role"].startswith("下絵・ラフ")
    assert (paths[0].parent / "prompt.txt").read_text(encoding="utf-8").startswith("[Input images")


def test_quota_errors_are_not_retried(monkeypatch):
    calls = []

    def fail(**kwargs):
        calls.append(1)
        raise RuntimeError("429 insufficient_quota")

    monkeypatch.setattr(openai, "OpenAI", lambda **kwargs: SimpleNamespace(images=SimpleNamespace(generate=fail)))
    client = reference_images.ImageClient(api_key="x", images=[], timeout=1)
    data, error = client.generate("m", "p", max_retries=2, base_delay=0)
    assert data is None and "insufficient_quota" in str(error) and len(calls) == 1


def test_more_than_sixteen_images_are_cut(tmp_path):
    parts = [reference_images.PartTypes.Part.from_bytes(data=_png(), mime_type="image/png")] * 18
    _, images, roles = reference_images.build_request("p", parts, has_guide=False)
    assert len(images) == len(roles) == reference_images.MAX_IMAGES


def test_dry_run_uses_the_configured_providers(monkeypatch):
    monkeypatch.setenv("GENERATORS_IMAGE_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_CORRECTION_MODEL", raising=False)
    plan = image_pipeline.plan_pipeline([333], ["humanoid"], rough_provider="gemini")
    assert plan["image_backends"] == {
        "rough": "gemini", "partial_correction": "openai", "redraw": "openai", "final": "openai",
    }
    assert "openai_images" in three_stage.plan(2)["expected_calls"]

    monkeypatch.setenv("GENERATORS_IMAGE_PROVIDER", "gemini")
    plan = image_pipeline.plan_pipeline([333], ["humanoid"])
    assert set(plan["image_backends"].values()) == {"gemini"}
    assert "gemini_images" in three_stage.plan(2)["expected_calls"]


def test_gemini_rollback_skips_the_surgical_openai_path(tmp_path, monkeypatch):
    monkeypatch.setenv("GENERATORS_IMAGE_PROVIDER", "gemini")
    monkeypatch.setenv("OPENAI_CORRECTION_MODEL", "gpt-image-2.6-sunburst")
    monkeypatch.setenv("OPENAI_API_KEY", "test-not-a-real-key")

    assert correction_generator.correction_image_backend() == "gemini"
    assert correction_generator._apply_correction_openai(
        {}, "humanoid", tmp_path / "rough.png", {}, tmp_path, "#Works_NumberTales", 1,
    ) == []


def test_openai_uses_a_shared_slot_without_recording_a_gemini_call(tmp_path):
    usage = gemini_usage.RunUsage(image_call_limit=1)
    saved, results, errors = [], [], []
    client = SimpleNamespace(generate=lambda *a, **kw: (_png(), None))
    gg._generate_loop(usage, "stage3_rough", 2, 333, "humanoid", tmp_path, client, None, "gpt-image",
                      "prompt", [], 0, saved, results, errors, backend="openai")
    summary = usage.summary()
    assert summary["image_calls_reserved"] == 1
    assert summary["totals"]["image_calls"] == 0
    assert [result["status"] for result in results] == ["ok", "skipped_limit"]
