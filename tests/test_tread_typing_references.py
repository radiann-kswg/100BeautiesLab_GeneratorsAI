"""固定データでトレッドのプロンプトと添付画像を照合する。"""
import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from src.utils import dataset


@pytest.mark.parametrize("form", ["humanoid", "corefolder"])
def test_tread_typing_prompt_uses_the_declared_halo_part_sheet(form, monkeypatch):
    creations_ai = Path(__file__).resolve().parents[1] / "_creations-ai"
    creations_db = creations_ai / "creations-db"
    dataset_dir = creations_ai / "ai-dataset"
    if not dataset_dir.is_dir() or not (creations_db / "data").is_dir():
        pytest.skip("CreationsAI と CreationsDB のサブモジュールが必要")

    monkeypatch.setenv("MANIFEST_PATH", str(dataset_dir / "manifest.jsonl"))
    monkeypatch.setenv("IMAGE_INDEX_PATH", str(dataset_dir / "image-index.json"))
    monkeypatch.setenv("CREATIONS_DB_REPO_ROOT", str(creations_db))
    record = dataset.find_character("3x11")
    assert record is not None
    refs = dataset.collect_reference_images(record, form)
    result = dataset.build_gemini_prompt(
        record, form, scene="typing on a keyboard at a desk", resolve_llm=False,
    )

    halo = "data/Works_NumberTales/Images/DB_SemiPrimary/attr/halo/attr_haloNTS-3x11.png"
    detail_paths = [Path(ref).relative_to(creations_db).as_posix()
                    for ref in refs["local_paths"] if dataset.is_detail_reference(ref)]
    assert halo in detail_paths
    assert "/" + halo in [urlsplit(url).path for url in refs["urls"]]
    assert result["reference_local_paths"] == refs["local_paths"]
    assert result["reference_image_urls"] == refs["urls"]
    assert f"[部位図: {Path(halo).stem}]" in result["prompt"]
    assert not any(dataset.is_tails_unit_reference(ref)
                   for ref in refs["local_paths"] + refs["urls"])

    prompt = result["prompt"]
    if form == "humanoid":
        assert "Scorpion-type: 3 tails, 11 segments" in prompt
        assert "尾の立体解釈(en)" in prompt and "pose the tails for the scene" in prompt
    else:
        assert "尾の立体解釈(en)" not in prompt
        assert not re.search(r"\b(?:lower back|small of the back|waist|hips?|lumbar|sacrum)\b|腰|仙骨",
                             prompt, re.IGNORECASE)
