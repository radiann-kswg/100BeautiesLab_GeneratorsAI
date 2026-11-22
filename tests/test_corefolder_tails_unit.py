"""コアフォルダにも尾の部位図 (attr/tailsUnit) を部位図の枠で渡すことの回帰テスト (課金なし)。

外していたあいだ、333(トリニティア) の房状の尾が「scorpion」の語どおりの節と毒針の尾で描かれた (2026-11-22)。
"""
from __future__ import annotations

from src.utils import dataset

_WORK = "#Works_NumberTales"


def _locals(num: int, form: str) -> list[str] | None:
    try:
        record = dataset.find_character(num, _WORK)
    except Exception:  # noqa: BLE001  manifest 未配置の環境
        return None
    if not record or not record.get("has_tails_unit"):
        return None
    return [p.replace("\\", "/") for p in dataset.collect_reference_images(record, form)["local_paths"]]


def test_corefolder_gets_the_tails_diagram_as_a_detail_reference():
    paths = _locals(333, "corefolder")
    if paths is None:
        return
    tails = [p for p in paths if "/attr/tailsUnit/" in p]
    assert tails and all(dataset.is_detail_reference(p) for p in tails)


def test_tails_diagram_does_not_push_out_whole_body_references():
    paths = _locals(333, "corefolder")
    if paths is None:
        return
    body = [p for p in paths if not dataset.is_detail_reference(p)]
    assert any("/corefolder/333/" in p for p in body)
    assert all("/attr/" not in p for p in body)
