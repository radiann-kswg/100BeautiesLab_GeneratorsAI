"""尾の部位図（attr/tailsUnit）の添付ラベルに「背面から見た図」と書く仕組みの回帰テスト。

尾の部位図は、キャラクターを背面から見た向きで描いてある（User 2026-12-07）。背面から見た図では
画面の右が本人の右になる。生成・観察・検査のどの添付にも、この向きを書く。生成 API は使わない。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from PIL import Image  # noqa: E402

from src.pipeline import image_pipeline  # noqa: E402
from src.utils.dataset import (  # noqa: E402
    LATERALITY_RULE, TAILS_UNIT_VIEW_NOTE, detail_view_note, find_character, is_tails_unit_reference,
)

WORK = "#Works_NumberTales"
TAILS = "data/Works_NumberTales/Images/DB_SemiPrimary/attr/tailsUnit/attr_tailsUnitNTS-333.png"
NUMBER = "data/Works_NumberTales/Images/DB_SemiPrimary/attr/numberMark/attr_numberMarkNTS-333.png"


def _png(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), "white").save(path)
    return path


def test_only_tails_unit_reference_gets_the_back_view_note():
    assert is_tails_unit_reference(TAILS) and is_tails_unit_reference(TAILS.replace("/", "\\"))
    assert detail_view_note(TAILS) == TAILS_UNIT_VIEW_NOTE
    assert detail_view_note(NUMBER) == "" and detail_view_note("a/concept/cnsp_imgNTS-333.png") == ""
    assert "背面から見た" in TAILS_UNIT_VIEW_NOTE and "画面の右が本人の右" in TAILS_UNIT_VIEW_NOTE
    # 既存の左右の決まり（背面から見た図では逆）と食い違わない
    assert "背面から見た図では逆になる" in LATERALITY_RULE


def test_joint_labels_say_the_tails_unit_is_drawn_from_behind(tmp_path):
    trinitia, izuna = find_character(333, WORK), find_character(57, WORK)
    renders = [_png(tmp_path / "render_333.png"), _png(tmp_path / "render_57.png")]
    labels = image_pipeline._joint_ref_labels([trinitia, izuna], renders, [[TAILS, NUMBER], []])
    assert labels[TAILS].startswith("333(トリニティア) の公式部位図") and labels[TAILS].endswith(TAILS_UNIT_VIEW_NOTE)
    assert TAILS_UNIT_VIEW_NOTE not in labels[NUMBER]


def test_observation_label_says_the_tails_unit_is_drawn_from_behind(tmp_path, monkeypatch):
    from src.pipeline import design_reference

    tails = _png(tmp_path / "attr" / "tailsUnit" / "attr_tailsUnitNTS-333.png")
    concept = _png(tmp_path / "concept" / "cnsp_imgNTS-333.png")
    captured: list = []

    class FakeOpenAI:
        def __init__(self, **kwargs):
            reply = json.dumps({"observations": ["尾が 3 本"], "unknowns": [], "conflicts": []})
            message = SimpleNamespace(content=reply)
            create = lambda **kw: captured.append(kw) or SimpleNamespace(  # noqa: E731
                choices=[SimpleNamespace(message=message)])
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=create))

    import openai

    monkeypatch.setattr(openai, "OpenAI", FakeOpenAI)
    monkeypatch.setenv("OPENAI_API_KEY", "dummy")
    design_reference._observe("観察して", {"local_paths": [str(concept), str(tails)]})
    texts = [part["text"] for part in captured[0]["messages"][0]["content"] if part["type"] == "text"]
    assert any(t.startswith("公式部位図") and t.endswith(TAILS_UNIT_VIEW_NOTE) for t in texts), texts
    assert any(t.startswith("公式全体図") and TAILS_UNIT_VIEW_NOTE not in t for t in texts), texts
