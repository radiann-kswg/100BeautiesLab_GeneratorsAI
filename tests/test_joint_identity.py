"""合同生成で、識別要素 (番号・ラベル・タグ) が持ち主以外のキャラクターへ写らないようにする仕組みの回帰テスト。

2026-11-20 の合同 (20 とバイナ) で、バイナの「試用」ラベルがハツカにも付いた。生成 API は使わない。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import pytest  # noqa: E402
from PIL import Image  # noqa: E402

from src.pipeline import correction_generator as cg  # noqa: E402
from src.pipeline import image_pipeline  # noqa: E402
from src.utils.dataset import find_character  # noqa: E402

WORK = "#Works_NumberTales"


def _png(path: Path) -> Path:
    Image.new("RGB", (8, 8), "white").save(path)
    return path


def test_joint_references_are_labelled_with_their_owner(tmp_path, monkeypatch):
    hatsuka, binor = find_character(20, WORK), find_character("2-alt", WORK)
    renders = [_png(tmp_path / "render_20.png"), _png(tmp_path / "render_2b.png")]
    guide = _png(tmp_path / "guide.png")
    labels = image_pipeline._joint_ref_labels(
        [hatsuka, binor], renders, [["a/attr_numberMarkNTS-20.png"], ["a/attr_tagNTS-2B.png", "a/shared.png"]], guide=guide)
    assert labels[str(renders[0])].startswith("20(ハツカ) の単体レンダー")
    assert labels[str(renders[1])].startswith("バイナ の単体レンダー")
    assert labels["a/attr_tagNTS-2B.png"].startswith("バイナ の公式部位図") and "ほかのキャラクターには描かない" in labels["a/attr_tagNTS-2B.png"]
    assert labels[str(guide)].startswith("構図ガイド")
    both = image_pipeline._joint_ref_labels([hatsuka, binor], renders, [["a/shared.png"], ["a/shared.png"]])
    assert both["a/shared.png"].startswith("20(ハツカ)・バイナ の公式部位図")

    # ラベルは、合成の呼び出しまで届く
    captured: dict = {}
    import src.gemini.generate as gg

    monkeypatch.setattr(gg, "generate_image", lambda **kw: captured.update(kw) or [])
    monkeypatch.setenv("GEMINI_IMAGE_SLEEP", "0")
    image_pipeline._compose_multi_char(
        hatsuka, "corefolder", char_renders=renders, composition_prompt="COMPOSE", synth_dir=tmp_path / "synth",
        work_key=WORK, count=1, detail_refs=["a/attr_tagNTS-2B.png"], ref_labels=labels)
    assert captured["ref_label_overrides"][str(renders[1])].startswith("バイナ の単体レンダー")
    assert captured["ref_label_overrides"]["a/attr_tagNTS-2B.png"].startswith("バイナ の公式部位図")


def test_composition_prompt_names_the_owner_rule_and_an_explicit_reference_range():
    records = [find_character(20, WORK), find_character("2-alt", WORK)]
    forms = {20: "corefolder", "2-alt": "corefolder"}
    for has_guide in (True, False):
        prompt = image_pipeline._build_multi_char_composition_prompt(records, forms, "ソファ", has_comp_rough=has_guide)
        assert "[識別要素の持ち主]" in prompt and "持ち主のキャラクターにだけ描く" in prompt
        assert "以降" not in prompt.split("[キャラクター別形態ルール]")[0]


def test_identity_tags_fall_back_to_form_specific_hints():
    # バイナの common は種族の 1 語だけ。髪・瞳・「試用」ラベルは形態別にしか無い (CreationsDB #67)
    binor = find_character("2-alt", WORK)
    tags = cg._identity_tags(binor, "corefolder")
    for expected in ("Fox", "pale silver-gray long hair", "amber-orange eyes", "試用"):
        assert expected in tags, expected
    assert tags.count("Fox") == 1
    assert cg._identity_tags({"ai_hints": {"common": {"identity_tags": ["fox ears"]}}}, "corefolder") == "fox ears"
    assert cg._identity_tags({}, "humanoid") == ""


def test_joint_mixing_check_reports_marks_drawn_on_the_wrong_character(tmp_path, monkeypatch):
    image = _png(tmp_path / "final.png")
    characters = [(find_character(20, WORK), "corefolder"), (find_character("2-alt", WORK), "corefolder")]
    seen: dict = {}

    def ask(system, content):
        seen.update(system=system, text=content[0]["text"], image=content[1]["image_url"]["url"][:22])
        return {"mixed": ["20(ハツカ) に バイナ の「試用」ラベル", ""]}

    result = cg.check_joint_identity_mixing(image, characters, ask=ask)
    assert result == {"mixed": ["20(ハツカ) に バイナ の「試用」ラベル"], "skipped": False}
    assert "20(ハツカ) (corefolder): 番号 20" in seen["text"] and "バイナ (corefolder): Fox" in seen["text"]
    assert "試用" in seen["text"] and seen["image"] == "data:image/png;base64,"
    assert "2 体でなければ" in seen["text"]            # 体数も見る (構図ラフに顔が 3 つあった)
    for answer in ({"mixed": "x"}, {}, {"mixed": ["ok", 123]}):     # 形の崩れた答えは未完了にし、理由を残す
        failed = cg.check_joint_identity_mixing(image, characters, ask=lambda *a, answer=answer: answer)
        assert failed["mixed"] == [] and failed["skipped"] is True and failed["error"]

    def broken(*_args):
        raise RuntimeError("vision down")

    assert cg.check_joint_identity_mixing(image, characters, ask=broken)["error"] == "RuntimeError: vision down"
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)      # キーが無ければ呼ばない
    assert cg.check_joint_identity_mixing(image, characters) == {"mixed": [], "skipped": True}
    assert cg.check_joint_identity_mixing(tmp_path / "missing.png", characters, ask=ask)["skipped"] is True


def test_per_character_roughs_are_told_to_draw_one_figure_and_stage4_counts_them(tmp_path, monkeypatch):
    # 2026-11-20 の合同では、「寄り添って寝る」場面を受けたキャラ別のラフに 2 体が描かれ、Stage 4 を素通りした
    note = image_pipeline._solo_rough_note("バイナ")
    assert note.startswith("[このラフに描く人数]")
    assert "バイナ 1 体だけを描く" in note
    assert "原典の指定部位と数を維持" in note and "指定外へ重複" in note
    plan = image_pipeline.plan_pipeline([20, "2-alt"], ["corefolder", "corefolder"], scene="ソファで寄り添って寝る", out_dir=str(tmp_path))
    for character, name in zip(plan["characters"], ("20(ハツカ)", "バイナ")):
        assert character["base_prompt"].startswith(f"[このラフに描く人数]\n- {name} 1 体だけを描く")

    seen: dict = {}

    class _Completions:
        @staticmethod
        def create(**kwargs):
            seen.update(kwargs)
            message = type("M", (), {"content": '{"violations": [], "missing": [], "composition_issues": ["体数: 2 体。1 体だけを描く"], "overall_ok": false}'})
            return type("R", (), {"choices": [type("C", (), {"message": message, "finish_reason": "stop"})]})

    class _OpenAI:
        def __init__(self, **_kwargs):
            self.chat = type("Chat", (), {"completions": _Completions})

    import openai

    monkeypatch.setattr(openai, "OpenAI", _OpenAI)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    result = cg._analyze_rough_with_openai(_png(tmp_path / "rough.png"), {"form": "corefolder", "char_name": "バイナ"})
    text = seen["messages"][1]["content"][0]["text"]
    assert "体数: <何体いるか>" in text and "重複: <要素>" in text
    assert result["composition_issues"] == ["体数: 2 体。1 体だけを描く"] and result["skipped"] is False


def test_record_identifier_is_not_given_as_the_number_to_draw():
    # 2026-11-21 の合同で、バイナのラフの 1 枚に「Bi 2 alt」と描かれ、Stage 4 も通った。
    # 「番号は厳密に 2-alt」という指定が、描く側にも検査する側にも渡っていた
    from src.utils.dataset import _build_number_print_block

    binor = _build_number_print_block(find_character("2-alt", WORK), "corefolder")
    assert "厳密に" not in binor and 'exactly "2-alt"' not in binor
    assert '識別子 "2-alt" は表記ではない' in binor and "never write it in the image" in binor
    assert "Bi 2 nor" in binor and "表示箇所と数は以下の原典指定に従う" in binor     # 描く表記は原典指定から
    hatsuka = _build_number_print_block(find_character(20, WORK), "corefolder")
    assert '番号は厳密に "20" です' in hatsuka and "識別子" not in hatsuka


def test_joint_check_compares_colours_with_the_single_renders(tmp_path):
    # 2026-11-21 の合同の完成 3 枚目で、バイナの尾がオレンジに、ハツカの首輪が黒になった
    image, render_20, render_2b = (_png(tmp_path / name) for name in ("final.png", "r20.png", "r2b.png"))
    characters = [(find_character(20, WORK), "corefolder"), (find_character("2-alt", WORK), "corefolder")]
    seen: dict = {}

    def ask(system, content):
        seen["content"] = content
        return {"mixed": ["配色: バイナ の 尾 が オレンジ (基準は 銀灰色)"]}

    result = cg.check_joint_identity_mixing(image, characters, ask=ask, renders=[render_20, tmp_path / "missing.png"])
    assert result == {"mixed": ["配色: バイナ の 尾 が オレンジ (基準は 銀灰色)"], "skipped": False,
                      "unchecked_colours": ["バイナ"]}
    texts = [part["text"] for part in seen["content"] if part["type"] == "text"]
    assert "配色: <名前> の <部位>" in texts[0] and texts[1:] == ["20(ハツカ) の単体レンダー (配色の基準。検査対象ではない):"]
    assert sum(part["type"] == "image_url" for part in seen["content"]) == 2      # 開けないレンダーは添付しない
    assert "番号 20; " in texts[0] and "番号 2" not in texts[0].replace("番号 20", "")   # 識別子 (2-alt・2B) は番号として渡さない
    cg.check_joint_identity_mixing(image, characters, ask=ask)
    assert "配色:" not in seen["content"][0]["text"] and len(seen["content"]) == 2     # レンダーが無ければ配色は見ない

    cg.check_joint_identity_mixing(image, characters, ask=ask,
                                   renders=[render_20, None])
    texts = [part["text"] for part in seen["content"] if part["type"] == "text"]
    assert texts[1:] == ["20(ハツカ) の単体レンダー (配色の基準。検査対象ではない):"]


def test_each_checked_composition_rough_gets_one_final(tmp_path, monkeypatch):
    # 2026-11-21 の確認で、同じ構図ラフをガイドに 3 回合成した完成のうち 2 枚が、ほぼ同じ絵になった
    roughs = [_png(tmp_path / f"comp_{i}.png") for i in range(3)]
    verdicts = {"comp_0.png": {"mixed": [], "skipped": False},
                "comp_1.png": {"mixed": ["体数: 3 体。2 体を描く"], "skipped": False},
                "comp_2.png": {"mixed": [], "skipped": True}}
    monkeypatch.setattr(image_pipeline, "check_joint_identity_mixing",
                        lambda image, cast, renders=None, laterality=False: verdicts[Path(image).name])
    guides = image_pipeline._checked_guides(roughs, [], [])
    assert guides == [roughs[0]]                                    # 指摘のあるラフと、検査できなかったラフは使わない
    assert image_pipeline._synth_plans(guides) == [(roughs[0], 1)]
    assert image_pipeline._synth_plans(roughs) == [(roughs[0], 1), (roughs[1], 1)]      # 上限は 2 枚
    assert image_pipeline._synth_plans([]) == [(None, 2)]           # ガイドが無ければ、ガイドなしで 2 枚


def test_composition_roughs_get_different_composition_notes():
    # 2026-11-21 の確認 (#34 の配置後) で、構図ラフ 2 枚がほぼ同じ構図になり、完成 2 枚も似た絵になった
    first, second = (image_pipeline._comp_rough_variant_note(index) for index in range(2))
    assert first != second and "引きの構図" in first and "斜め上から見下ろす" in second
    for note in (first, second):
        assert note.startswith("\n\n[この構図ラフの構図]") and "識別要素の持ち主は変えない" in note
    # 依頼者が構図を指定したときは、その指定を守って寄り引きだけを変える
    asked = [image_pipeline._comp_rough_variant_note(index, "横並びで正面から") for index in range(2)]
    assert all("依頼の構図: 横並びで正面から。これを守り" in note for note in asked) and asked[0] != asked[1]
    assert "斜め上から見下ろす" not in asked[1]


def test_joint_member_rough_does_not_require_the_other_member_or_final_background(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import openai

    seen = {}

    def create(**kwargs):
        seen.update(kwargs)
        result = '{"overall_ok": true, "missing": [], "violations": [], "composition_issues": []}'
        return SimpleNamespace(choices=[SimpleNamespace(
            finish_reason="stop", message=SimpleNamespace(refusal=None, content=result))])

    monkeypatch.setattr(openai, "OpenAI", lambda **_: SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))))
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    cg._analyze_rough_with_openai(
        _png(tmp_path / "rough.png"), {"inspection_joint_rough": True}, scene="25 と 52 が卓を囲む",
    )
    text = seen["messages"][1]["content"][0]["text"]
    assert "25 と 52 が卓を囲む" in text
    assert "合同の清書で加える背景・小物が描かれていないことは指摘しない" in text


@pytest.mark.parametrize("renders", [None, [None]])
def test_final_mixing_can_use_official_palette_when_a_rough_did_not_pass(tmp_path, renders):
    record = find_character(20, WORK)
    official = _png(tmp_path / "official.png")

    def ask(_system, content):
        assert any("公式設定画。対象形態だけを配色の基準" in part.get("text", "") for part in content)
        return {"mixed": []}

    assert cg.check_joint_identity_mixing(
        _png(tmp_path / "joint.png"), [(record, "corefolder")], ask=ask, renders=renders, official_basis=[official],
    ) == {"mixed": [], "skipped": False, "official_colour_basis": {"20(ハツカ)": "official.png"}}


def test_colour_check_is_told_what_not_to_report(tmp_path):
    # 同じ確認で、配色の指摘 3 件がどれも誤検出だった (銀と銀白、閉じた瞳、ほかのキャラクターの首輪)
    hatsuka = find_character(20, WORK)
    texts: list[str] = []

    def ask(system, content):
        texts.extend(part["text"] for part in content if part["type"] == "text")
        return {"mixed": []}

    cg.check_joint_identity_mixing(_png(tmp_path / "joint.png"), [(hatsuka, "corefolder")], ask=ask,
                                   renders=[_png(tmp_path / "render.png")])
    for expected in ("そのキャラクター自身の単体レンダーとは別の色相", "明るさや彩度だけの差 (銀と銀白、濃淡)",
                     "閉じた目や隠れて見えない部位", "そのキャラクターの単体レンダーに無い部位"):
        assert expected in texts[0], expected


def test_rejected_composition_rough_is_redrawn_once(tmp_path, monkeypatch):
    # 2026-11-21 の確認 (#35 の配置後) で、構図ラフ 2 枚のうち 1 枚が検査に落ち、完成が 1 枚だけになった
    roughs = [_png(tmp_path / "comp_0.png"), _png(tmp_path / "comp_1.png"), _png(tmp_path / "comp_2.png")]
    verdicts = {"comp_0.png": {"mixed": ["20(ハツカ) に バイナ の 試用ラベル"], "skipped": False},
                "comp_1.png": {"mixed": [], "skipped": False},
                "comp_2.png": {"mixed": [], "skipped": True},
                "redo_0.png": {"mixed": [], "skipped": False}}
    monkeypatch.setattr(image_pipeline, "check_joint_identity_mixing",
                        lambda image, cast, renders=None, laterality=False: verdicts[Path(image).name])
    asked: list[tuple[int, list[str]]] = []

    def redraw(index, found):
        asked.append((index, found))
        return [_png(tmp_path / f"redo_{index}.png")]

    guides = image_pipeline._checked_guides(roughs, [], [], redraw=redraw)
    # 指摘のあった 1 枚だけを、指摘を添えて描き直す。検査できなかった 1 枚は描き直さない
    assert asked == [(0, ["20(ハツカ) に バイナ の 試用ラベル"])]
    assert [path.name for path in guides] == ["redo_0.png", "comp_1.png"]
    # 描き直しても指摘が残れば使わない。描き直しに失敗しても、ほかの構図ラフは使う
    verdicts["redo_0.png"] = {"mixed": ["体数: 3 体。2 体を描く"], "skipped": False}
    assert [path.name for path in image_pipeline._checked_guides(roughs, [], [], redraw=redraw)] == ["comp_1.png"]

    def failing(index, found):
        raise RuntimeError("generation failed")

    assert [path.name for path in image_pipeline._checked_guides(roughs, [], [], redraw=failing)] == ["comp_1.png"]


def test_empty_first_composition_rough_keeps_second_variant(tmp_path, monkeypatch):
    # 先頭の生成が空配列でも、残った 2 番目の構図ラフは variant=1 として再描画する
    second = _png(tmp_path / "comp_1.png")
    verdicts = {
        "comp_1.png": {"mixed": ["斜め上からの寄りではなく正面引きになっている"], "skipped": False},
        "redo_1.png": {"mixed": [], "skipped": False},
    }
    monkeypatch.setattr(image_pipeline, "check_joint_identity_mixing",
                        lambda image, cast, renders=None, laterality=False: verdicts[Path(image).name])
    asked: list[tuple[int, list[str]]] = []

    def redraw(variant, found):
        asked.append((variant, found))
        return [_png(tmp_path / f"redo_{variant}.png")]

    guides = image_pipeline._checked_guides([(second, 1)], [], [], redraw=redraw)
    assert asked == [(1, ["斜め上からの寄りではなく正面引きになっている"])]
    assert [path.name for path in guides] == ["redo_1.png"]


def test_stage4_compares_accessory_colours_with_the_official_image(tmp_path, monkeypatch):
    # 20 のコアフォルダの首輪は橙 (公式画像)。2026-11-21 の 2 回目の合同では、暗い首輪のラフが Stage 4 を通った
    seen: dict = {}

    class _Completions:
        @staticmethod
        def create(**kwargs):
            seen.update(kwargs)
            message = type("M", (), {"content": '{"violations": [], "missing": [], "composition_issues": [], "overall_ok": true}'})
            return type("R", (), {"choices": [type("C", (), {"message": message, "finish_reason": "stop"})]})

    class _OpenAI:
        def __init__(self, **_kwargs):
            self.chat = type("Chat", (), {"completions": _Completions})

    import openai

    monkeypatch.setattr(openai, "OpenAI", _OpenAI)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    cg._analyze_rough_with_openai(_png(tmp_path / "rough.png"), {"form": "corefolder", "char_name": "20(ハツカ)"},
                                  ref_image_path=_png(tmp_path / "official.png"), scene="ソファで寄り添って寝る")
    text = seen["messages"][1]["content"][0]["text"]
    assert "「配色: <要素> が <検査対象での色> (原典は <色>)」" in text and "橙の首輪が黒" in text
    assert "ソファで寄り添って寝る" in text and "閉眼で見えない虹彩" in text
    # 原典の画像が無いときは、色を照らす基準が無いので求めない
    cg._analyze_rough_with_openai(_png(tmp_path / "rough.png"), {"form": "corefolder", "char_name": "20(ハツカ)"})
    assert "原典は <色>" not in seen["messages"][1]["content"][0]["text"]


def test_joint_check_has_room_to_answer_and_records_why_it_failed(tmp_path, monkeypatch):
    # 2026-12-02: 推論するモデルが上限 400 の中で考える分も使い、検査が切れると清書のやり直しが全部止まった
    image = _png(tmp_path / "final.png")
    characters = [(find_character(25, WORK), "corefolder"), (find_character(52, WORK), "corefolder")]
    limits = []

    def ask(system, content, *, max_tokens=400):
        limits.append(max_tokens)
        raise ValueError("合同検査の応答が未完了です (length)")

    monkeypatch.setattr(cg, "_ask_openai_json", ask)
    # キーが無い環境では検査そのものを省くので、ダミーのキーを置いて検査の経路を通す
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    result = cg.check_joint_identity_mixing(image, characters)
    assert limits == [1500]
    assert result["skipped"] and "length" in result["error"]


def test_composition_guides_are_checked_for_sides_too(tmp_path, monkeypatch):
    # 2026-12-02: 25 だけが反転した構図ガイドを、清書がそのまま写した。ガイドの検査で左右も見る
    image = _png(tmp_path / "guide.png")
    characters = [(find_character(25, WORK), "corefolder"), (find_character(52, WORK), "corefolder")]
    seen = {}

    def ask(system, content):
        seen["text"] = content[0]["text"]
        return {"mixed": ["左右反転: 25(フィズ) の番号、本人の左胸、正面、画面左→画面右"]}

    result = cg.check_joint_identity_mixing(image, characters, ask=ask, laterality=True)
    assert result["mixed"][0].startswith("左右反転:")
    assert "[片側の特徴の左右]" in seen["text"] and "本人の左側は画面の右側" in seen["text"]
    assert "25(フィズ): Chest / character's Left / NumberMark" in seen["text"]
    cg.check_joint_identity_mixing(image, characters, ask=ask)
    assert "[片側の特徴の左右]" not in seen["text"]                  # 清書の左右は人物別の検査が見る

    calls = []
    monkeypatch.setattr(image_pipeline, "check_joint_identity_mixing",
                        lambda image, cast, renders=None, laterality=False: calls.append(laterality)
                        or {"mixed": ["左右反転: 25 の番号"], "skipped": False})
    assert image_pipeline._checked_guides([image], characters, []) == [] and calls == [True]
