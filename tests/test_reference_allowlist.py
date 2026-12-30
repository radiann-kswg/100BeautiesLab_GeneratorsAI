"""送信直前の許可済み索引との照合。"""
import json

from PIL import Image

from src.utils import reference_allowlist
from src.utils.image_io import load_reference_bytes


def _db(tmp_path, monkeypatch, *listed):
    root = tmp_path / "creations-db"
    (root / "data").mkdir(parents=True)
    for name in ("ok.png", "ng.png"):
        Image.new("RGB", (4, 4)).save(root / "data" / name)
    index = tmp_path / "image-index.json"
    index.write_text(json.dumps({"works": {"w": {"images": [{"path": f"data/{n}"} for n in listed]}}}),
                     encoding="utf-8")
    monkeypatch.setenv("CREATIONS_DB_REPO_ROOT", str(root))
    monkeypatch.setenv("IMAGE_INDEX_PATH", str(index))
    return root


def test_only_listed_db_images_and_urls_are_sent(tmp_path, monkeypatch):
    root = _db(tmp_path, monkeypatch, "ok.png")
    monkeypatch.setenv("AI_OPTOUT_ENFORCE", "0")
    assert load_reference_bytes(root / "data" / "ok.png") is not None
    assert load_reference_bytes(root / "data" / "ng.png") is None
    host = "https://database.numbertales-radiann.net/data/"
    assert reference_allowlist.allowed(host + "ok.png?v=1")
    assert not reference_allowlist.allowed(host + "ng.png")
    assert not reference_allowlist.allowed("https://example.com/data/ok.png")


def test_files_outside_the_db_are_not_checked(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    rough = tmp_path / "rough.png"
    Image.new("RGB", (4, 4)).save(rough)
    assert load_reference_bytes(rough) is not None


def test_nothing_from_the_db_is_sent_without_the_index(tmp_path, monkeypatch):
    root = _db(tmp_path, monkeypatch, "ok.png")
    monkeypatch.setenv("IMAGE_INDEX_PATH", str(tmp_path / "missing.json"))
    assert load_reference_bytes(root / "data" / "ok.png") is None
