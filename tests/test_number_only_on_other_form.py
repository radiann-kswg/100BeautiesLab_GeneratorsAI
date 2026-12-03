"""番号の表示箇所が別の形態にだけあるとき、その形態では番号を描かせないことの回帰テスト (課金なし)。

333(トリニティア) の番号は人型のドレスの裾にだけあり、コアフォルダの原画には無い。
汎用の「球体本体に 1 か所」を渡していたため、コアフォルダの胴に大きな「333」が描かれた (2026-11-22)。
"""
from __future__ import annotations

from src.utils import dataset

_WORK = "#Works_NumberTales"


def _record(marks_by_form: dict[str, list[str]]) -> dict:
    details = [
        {"BodyPart": ["#Body_Waist"], "DesignElement": "#Element_NumberMark", "Formation": form,
         "Attrs": [{"value_EN": text}]}
        for form, texts in marks_by_form.items() for text in texts
    ]
    return {"_type": "character", "work_key": _WORK,
            "data": {"Num": 333, "AppearanceDetail": details}}


def test_flags_a_form_without_marks_when_the_other_form_has_them(monkeypatch):
    marks = {"humanoid": [{"MarkPosition_EN": "left hem of the dress"}], "corefolder": []}
    monkeypatch.setattr(dataset, "_extract_number_mark_from_appearance_detail",
                        lambda record, form: marks[form])
    record = _record({})
    assert dataset.number_only_on_other_form(record, "corefolder") is True
    assert dataset.number_only_on_other_form(record, "humanoid") is False

    block = dataset._build_number_print_block(record, "corefolder")
    assert "番号・数字を描かないこと" in block
    assert "厳密に" not in block and "球体本体" not in block
    assert "厳密に \"333\"" in dataset._build_number_print_block(record, "humanoid")


def test_keeps_the_generic_position_when_no_form_has_marks(monkeypatch):
    monkeypatch.setattr(dataset, "_extract_number_mark_from_appearance_detail", lambda record, form: [])
    record = _record({})
    assert dataset.number_only_on_other_form(record, "corefolder") is False
    assert "球体本体の原典指定箇所に 1 か所" in dataset._build_number_print_block(record, "corefolder")


def test_real_records_only_skip_the_number_where_the_design_has_none():
    try:
        trinitia = dataset.find_character(333, _WORK)
        izuna = dataset.find_character(57, _WORK)
    except Exception:  # noqa: BLE001  manifest 未配置の環境
        return
    if not trinitia or not izuna:
        return
    assert dataset.number_only_on_other_form(trinitia, "corefolder") is True
    assert dataset.number_only_on_other_form(trinitia, "humanoid") is False
    assert dataset.number_only_on_other_form(izuna, "corefolder") is False


def test_part_diagram_text_is_not_drawn_as_an_icon():
    """光輪の「dial telephone ... motif」が、部位図の形ではなく受話器のアイコンとして描かれた (2026-11-22)。"""
    try:
        trinitia = dataset.find_character(333, _WORK)
    except Exception:  # noqa: BLE001
        return
    if not trinitia:
        return
    block = dataset.build_appearance_detail_block(trinitia, "corefolder")
    assert "[部位図: attr_haloNTS-333]" in block
    assert "その物の絵（アイコン・小物・記号）を描き足す指示ではない" in block


def _declared_record(form: str = "corefolder") -> dict:
    """CreationsDB #93 の「この形態では番号の印字なし」行だけを持つレコード（29・92 と同じ形）。"""
    return {"_type": "character", "work_key": _WORK, "data": {"Num": 29, "AppearanceDetail": [
        {"Formation": form, "BodyPart": None, "Laterality": None, "DesignElement": "#Element_NumberMark",
         "Attrs": [{"AttrLabel": "#DesignAttr_Overview", "value_JP": "この形態では番号の印字なし",
                    "value_EN": "no number marking on the body in this form"}]},
    ]}}


def test_declared_no_number_form_does_not_ask_for_a_number():
    """29・92 は人型にも表示箇所が無く、汎用の「球体本体に 1 か所」と「印字なし」が並んで渡っていた。"""
    record = _declared_record()
    assert dataset.form_declares_no_number(record, "corefolder") is True
    assert dataset.form_declares_no_number(record, "humanoid") is False
    assert dataset.form_without_number(record, "corefolder") is True
    block = dataset._build_number_print_block(record, "corefolder")
    assert "番号・数字を描かないこと" in block
    assert "厳密に" not in block and "球体本体" not in block and "別の形態" not in block


def test_mark_rows_with_a_position_are_not_a_no_number_declaration():
    record = _declared_record()
    record["data"]["AppearanceDetail"][0]["Attrs"].append(
        {"AttrLabel": "#DesignAttr_Position", "value_EN": "armband on the right shoulder"})
    assert dataset.form_declares_no_number(record, "corefolder") is False


def test_real_records_declared_without_a_number():
    try:
        records = {num: dataset.find_character(num, _WORK) for num in (29, 92, 57)}
    except Exception:  # noqa: BLE001  manifest 未配置の環境
        return
    if not all(records.values()) or not dataset.form_declares_no_number(records[29], "corefolder"):
        return  # CreationsDB #93 より前の固定
    assert dataset.form_without_number(records[92], "corefolder") is True
    assert dataset.form_without_number(records[57], "corefolder") is False
    assert "番号・数字を描かないこと" in dataset._build_number_print_block(records[29], "corefolder")
