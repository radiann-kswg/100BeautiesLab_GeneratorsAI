"""generate_image の既定の送り先 (OpenAI)。API は呼ばない。"""
import base64
import io
import json
from types import SimpleNamespace

import openai
from PIL import Image

from src.gemini import generate as gg
from src.openai import reference_images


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
