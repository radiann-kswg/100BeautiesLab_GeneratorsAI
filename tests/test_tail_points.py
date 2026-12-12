"""課金なし: 尾の要点を生成と検査の両方に文字で渡す（#63）。

333 の尾は部位図を背面視と書いても、コアフォルダの清書で束が細長くほどけ、先端が灰白色にならなかった（2026-12-10）。
"""
from src.pipeline import design_reference as dr
from src.utils import dataset

_333_NOTE = "編み込むように束ねられており、1本1本色が異なる。3本は互いにかみ合う短い一束にまとまる。各尾の先端は灰白色"


def _record(*units):
    return {"data": {"Num": 333, "TailsUnit": list(units)}}


def _scorpion(note=_333_NOTE):
    return {"TailShapeType": "#TailShapeType_Scorpion", "Count": 3, "Segment": 3, "Note_JP": note}


def _branched():
    return {"TailShapeType": "#TailShapeType_FoxBranched", "Count": 7, "Note_JP": "キツネ(枝分かれ)型7本16束",
            "Branches": [{"Laterality": "#Laterality_Center", "TailCount": 3, "ClusterCount": 3}]}


def test_corefolder_gets_only_the_scorpion_note():
    assert dataset.tail_point_lines(_record(_scorpion()), "corefolder") == [_333_NOTE]


def test_corefolder_skips_branched_and_other_types():
    bud = {"TailShapeType": "#TailShapeType_Bud", "Count": 1, "Note_JP": "大1束+小9束（大小の束構成）"}
    assert dataset.tail_point_lines(_record(_branched()), "corefolder") == []
    assert dataset.tail_point_lines(_record(bud), "corefolder") == []


def test_humanoid_gets_the_full_tails_unit_text():
    lines = dataset.tail_point_lines(_record(_scorpion()), "humanoid")
    assert len(lines) == 1 and "3本" in lines[0] and "3節" in lines[0] and "灰白色" in lines[0]


def test_no_tails_unit_gives_no_lines():
    assert dataset.tail_point_lines({"data": {"Num": 1}}, "corefolder") == []
    assert dataset.tail_point_lines({"data": {"Num": 1}}, "humanoid") == []


def _design(**extra):
    return {"ai_hints": {"common": {}, "form": {}}, "form": "corefolder",
            "observations": ["耳は上部", "尾は3本の節が互いに巻き込む短い束で、節の先は灰白色"],
            "unknowns": ["尾の3本目は隠れて見えない", "瞳孔の形"], "conflicts": [], "sources": []} | extra


def test_block_lists_db_note_and_tail_observations():
    block = dr.design_reference_block(_design(tail_points=[_333_NOTE]))
    tail = block.split("[尾の要点]", 1)[1]
    assert _333_NOTE in tail
    assert "節の先は灰白色" in tail and "耳は上部" not in tail
    assert "尾の3本目は隠れて見えない" in tail and "瞳孔の形" not in tail
    assert '"tail_points"' not in block      # JSON に重ねて入れない


def test_tail_block_preserves_canonical_humanoid_branches():
    record = {"data": {"Num": 57, "TailsUnit": [{
        "TailShapeType": "#TailShapeType_FoxBranched",
        "Count": 7,
        "Branches": [
            {"Laterality": "#Lat_Upper", "ClusterCount": 2, "TailCount": 5},
            {"Laterality": "#Lat_Lower", "ClusterCount": 1, "TailCount": 2},
        ],
    }]}}
    points = dataset.tail_point_lines(record, "humanoid")
    design = _design(form="humanoid", tail_points=points, observations=[], unknowns=[])

    block = dr.tail_block(design)

    assert "キツネ(枝分かれ)型7本(上2束5本+下1束2本)" in block
    assert "尾の本数・分岐・束ね方は原典どおり" in block
    assert "原典にない分岐を足さない" in block


def test_block_has_tail_item_from_observations_alone():
    assert "[尾の要点]" in dr.design_reference_block(_design())


def test_block_without_tail_text_has_no_tail_item():
    design = _design(observations=["耳は上部"], unknowns=[])
    assert "[尾の要点]" not in dr.design_reference_block(design)


def test_generation_prompts_carry_the_tail_item():
    spec = {"design_reference": _design(tail_points=[_333_NOTE])}
    prompts = dr.add_design_reference({"base_gemini": "scene", "openai": "scene"}, spec)
    assert all(_333_NOTE in prompts[key] for key in ("base_gemini", "openai"))
    assert dr.add_design_reference(prompts, spec) == prompts
