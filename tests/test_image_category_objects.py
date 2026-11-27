"""images.* の文字列種別が {path, ...} へ広がっても参照に使えることの回帰テスト (課金なし)。

2026-11-26 (CreationsDB#75): 上流は Images_Appearance を arts / design_alt 以外の種別
(new_year 等) へも投影し、対応表にある画像は文字列から {path, form, ..., characters} になる。
"""
from __future__ import annotations

import copy

from src.utils import dataset

_WORK = "#Works_NumberTales"


def _record_with_concept(num: int = 333):
    try:
        record = dataset.find_character(num, _WORK)
    except Exception:  # noqa: BLE001  manifest 未配置の環境
        return None
    if not record or not (record.get("images") or {}).get("concept"):
        return None
    # 種別の一覧だけを経路にするため、上流の代表指定 (同じパスを別経路で渡す) は外す
    record = copy.deepcopy(record)
    record.pop("preferred_reference_images", None)
    return record


def _locals(record, form: str) -> set[str]:
    return {p.replace("\\", "/") for p in dataset.collect_reference_images(record, form)["local_paths"]}


def test_concept_objects_are_read_like_strings():
    record = _record_with_concept()
    if record is None:
        return
    before = _locals(record, "humanoid")
    widened = copy.deepcopy(record)
    widened["images"]["concept"] = [{"path": rel, "form_common": True} for rel in record["images"]["concept"]]
    assert _locals(widened, "humanoid") == before

