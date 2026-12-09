"""
tests/test_tails_unit_labels.py — TailsUnit の尾形状ラベル解決の回帰テスト。

pytest 非依存で書いてあり、どちらでも走る:
    python tests/test_tails_unit_labels.py   # 自己完結ランナー
    python -m pytest tests/                  # pytest を入れている場合

2026-08-08 の ai-dataset 更新で `#TailShapeType_BirdTailOnly` (888 / 999 / 1111) が
新登場したが `_TAIL_SHAPE_TYPE_LABELS` に無く、`_describe_tails_unit_entry()` が
`("", "")` を返して尾の形状が**黙って消える**状態だった (本数・節数だけが残る)。

正典ラベルを追加したうえで、未知コードは `_hashtag_fallback_label()` で可読ラベルへ
落とすようにした。上流が列挙値を追加しても情報が欠落しないことを固定する。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from src.utils.dataset import _describe_tails_unit_entry, _tail_structure_hints_en  # noqa: E402


def test_bird_tail_only_has_canonical_labels() -> None:
    """888 の実データ形状。db_meta の $EnumDef_TailShapeType と同じ文言が出ること。

    2026-11-15 に `Count` が `#Number|#Null` になり、888 / 999 は `Count: null`
    (Segment なし) へ変わった。本数を捏造せず、形状と補足だけが出ること。
    """
    jp, en = _describe_tails_unit_entry(
        {
            "TailShapeType": "#TailShapeType_BirdTailOnly",
            "Count": None,
            "Note_JP": "左右の翼部と尾羽が3つの「8」のような模様をしている",
            "Note_EN": "The left and right wings and tail feathers have a pattern resembling three '8's.",
        }
    )
    assert jp == "尾羽のみ(翼部形状と併せて設計) 左右の翼部と尾羽が3つの「8」のような模様をしている", jp
    assert en.startswith("Tail feathers only (designed in conjunction with wing shape) (The left"), en
    assert "本" not in jp and " tail," not in en and "segment" not in en, (jp, en)


def test_count_and_segment_are_independent() -> None:
    """111-mp の実データ形状 (1本3節) と、Count が null でも節数・分岐が EN から消えないこと。"""
    jp, en = _describe_tails_unit_entry(
        {"TailShapeType": "#TailShapeType_NekomataSpecial", "Count": 1, "Segment": 3}
    )
    assert jp == "猫又(特殊)型1本3節", jp
    assert en == "Nekomata (Special) type: 1 tail, 3 segments", en

    jp, en = _describe_tails_unit_entry(
        {
            "TailShapeType": "#TailShapeType_Scorpion",
            "Count": None,
            "Segment": 11,
            "Branches": [{"Laterality": "#Lat_Upper", "ClusterCount": 1, "TailCount": 2}],
        }
    )
    assert jp == "サソリ型11節(上1束2本)", jp
    assert en == "Scorpion-type: 11 segments (upper: 1 cluster x2)", en


def test_unknown_shape_code_falls_back_readable() -> None:
    """未知コードでも形状が欠落せず、可読ラベルへ落ちること。"""
    jp, en = _describe_tails_unit_entry(
        {"TailShapeType": "#TailShapeType_SomeNewShape", "Count": 2}
    )
    assert "some new shape" in jp, jp
    assert "some new shape" in en, en
    assert "2 tails" in en, en


def test_known_fox_branched_is_unchanged() -> None:
    """57 の 7 本枝分かれ。既知コードの文言が従来どおりであること (デグレ防止)。"""
    jp, en = _describe_tails_unit_entry(
        {
            "TailShapeType": "#TailShapeType_FoxBranched",
            "Count": 7,
            "Branches": [
                {"Laterality": "#Lat_Upper", "ClusterCount": 2, "TailCount": 5},
                {"Laterality": "#Lat_Lower", "ClusterCount": 1, "TailCount": 2},
            ],
        }
    )
    assert jp == "キツネ(枝分かれ)型7本(上2束5本+下1束2本)", jp
    assert en == "Fox (branched): 7 tails (upper: 2 clusters x5, lower: 1 cluster x2)", en


def test_scorpion_structure_hint() -> None:
    """Issue #103: サソリ型 (22 / 3x11 / 333) にだけ立体解釈の補足が付くこと。"""
    rec = {"data": {"TailsUnit": [{"TailShapeType": "#TailShapeType_Scorpion", "Segment": 11},
                                  {"TailShapeType": "#TailShapeType_Scorpion", "Segment": 3}]}}
    hints = _tail_structure_hints_en(rec)
    assert len(hints) == 1 and "segment count" in hints[0] and "pose the tails for the scene" in hints[0], hints
    fox = {"db_record": {"TailsUnit": [{"TailShapeType": "#TailShapeType_FoxBranched", "Count": 7}]}}
    assert _tail_structure_hints_en(fox) == []
    assert _tail_structure_hints_en({}) == []


def _run() -> int:
    tests = [v for k, v in sorted(globals().items())
             if k.startswith("test_") and callable(v)]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"PASS {t.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"ERROR {t.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(_run())
