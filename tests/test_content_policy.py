"""原著作者のガイドラインの禁止事項（policy.json の content_policy）の適用のテスト。

上流の宣言は差し替えた最小の写しを使う（形は CreationsAI の ``buildContentPolicySummary`` の出力）。API は呼ばない。
"""
from __future__ import annotations

import json

import pytest

from src.mcp_server import server
from src.pipeline import image_pipeline
from src.utils import content_policy, find_character


def _item(ja: str, en: str, raw: str) -> dict:
    return {"label_ja": ja, "label_en": en, "raw": raw}


_POLICY = {
    "violations": [{"no": 1, "text_ja": "R18G に過度に抵触する二次創作", "text_en": "..."}],
    "by_work": {
        "#Works_NumberTales": {
            "group_ja": "ナンバーテールズ／アンオースドロジカ（※4'）", "group_en": "NumberTales",
            "prohibited": [_item("性器・精液に関わる表現", "Sexual Expressions", "NG（※5）")],
            "permit_required": [_item("特殊な恋愛に関わる表現", "Specific Gender Love", "許可が必要")],
            "see_notes": [_item("性転換", "TS (Gender Change)", "※5")],
        },
        "#Works_SinisterChangingGirls": {
            "group_ja": "その他（豹変系女子／我ら美徳の桜花兄弟 ほか）（※9）", "group_en": "Others",
            "prohibited": [_item("排泄表現", "Excretion", "NG（※9）")], "permit_required": [], "see_notes": [],
        },
    },
    "notes": [{"ref": "※5", "text_ja": "ナンバーテールズは身体構造において無性別です。", "text_en": "..."},
              {"ref": "※1", "text_ja": "無関係の注釈", "text_en": "..."}],
}
_NT = {"work_key": "#Works_NumberTales", "Name_JP": "イズナ"}


@pytest.fixture
def policy(monkeypatch):
    monkeypatch.setattr(content_policy, "load", lambda: _POLICY)


def test_for_work_lists_restrictions_and_only_relevant_notes():
    restriction = content_policy.for_work("#Works_NumberTales", [], _POLICY)
    assert [(item["label_ja"], item["kind"]) for item in restriction["restricted"]] == [
        ("性器・精液に関わる表現", "prohibited"), ("特殊な恋愛に関わる表現", "permit_required"), ("性転換", "see_notes")]
    assert [note["ref"] for note in restriction["notes"]] == ["※5"]
    assert content_policy.for_work("#Works_NumberTales", [], None) is None       # 上流に宣言が無い版
    assert [i["label_ja"] for i in content_policy.for_work("#Works_X", [], _POLICY)["restricted"]] == ["排泄表現"]


def test_permits_only_lift_permit_required_items_and_bad_names_fail():
    restriction = content_policy.for_work("#Works_NumberTales", ["Specific Gender Love", "性転換"], _POLICY)
    assert [item["kind"] for item in restriction["restricted"]] == ["prohibited"]
    with pytest.raises(ValueError, match="許可で外せません"):
        content_policy.check_permits(["性器・精液に関わる表現"], ["#Works_NumberTales"], _POLICY)
    with pytest.raises(ValueError, match="要許可の項目にありません"):
        content_policy.check_permits(["獣化"], ["#Works_NumberTales"], _POLICY)
    # 作品をまたぐときは、要許可の作品にだけ効き、ほかの作品の制限は残る
    content_policy.check_permits(["Specific Gender Love"], ["#Works_NumberTales", "#Works_SinisterChangingGirls"], _POLICY)


def test_permits_scope_reaches_restriction_for(policy):
    assert len(content_policy.restriction_for(_NT)["restricted"]) == 3
    with content_policy.permits_scope(["性転換"]):
        assert content_policy.restriction_for(_NT)["permitted"] == ["性転換（TS (Gender Change)）"]
    assert content_policy.restriction_for(_NT)["permitted"] == []


def test_prompt_and_inspection_lines():
    restriction = content_policy.for_work("#Works_NumberTales", [], _POLICY)
    block = content_policy.prompt_block(restriction)
    assert "[原著作者のガイドライン]" in block and "禁止の内容は描かない: R18G" in block
    assert "この作品で描かない表現: 性器・精液に関わる表現（Sexual Expressions）、特殊な恋愛に関わる表現" in block
    line = content_policy.inspection_line(restriction)
    assert "全作品共通の違反行為（R18G" in line and "禁止事項" in line
    assert "趣味や娯楽としてのタロット占い" not in block
    assert "趣味や娯楽としてのタロット占い" not in line
    assert content_policy.prompt_block(None) == "" and content_policy.inspection_line(None) == ""


def test_joint_synthesis_preserves_and_logs_both_works_restrictions(policy, tmp_path, monkeypatch):
    from google import genai
    from PIL import Image
    from src.gemini import generate as gemini

    image = tmp_path / "fixture.png"
    Image.new("RGB", (4, 4)).save(image)
    monkeypatch.setenv("GEMINI_API_KEY", "test-not-a-real-key")
    monkeypatch.setenv("GENERATORS_IMAGE_PROVIDER", "gemini")  # Gemini に送る内容を確かめる
    monkeypatch.setattr(genai, "Client", lambda **kwargs: object())
    monkeypatch.setattr(gemini, "_generate_content_with_retry", lambda *args: (object(), None))
    monkeypatch.setattr(gemini, "_extract_generated_image_bytes", lambda response: [image.read_bytes()])
    other_work = "#Works_SinisterChangingGirls"
    records = [find_character(78), find_character("NNE", other_work)]
    output = image_pipeline._compose_multi_char(
        records[0], "corefolder", [image], "二人でタロット", tmp_path / "synth", "#Works_NumberTales",
        count=1, cast_records=records,
    )

    run_dir = output[0].parent
    prompt = (run_dir / "prompt.txt").read_text(encoding="utf-8")
    meta = json.loads((run_dir / "run_meta.json").read_text(encoding="utf-8"))
    assert "性器・精液に関わる表現" in prompt and "排泄表現" in prompt
    assert meta["content_restrictions"]["work_key"] == "#Works_NumberTales"
    assert [item["work_key"] for item in meta["joint_content_restrictions"]] == [other_work]


def test_malformed_screening_answer_is_not_approval():
    restriction = content_policy.for_work("#Works_NumberTales", [], _POLICY)
    for answer in ({"hits": ["性転換"]}, {"hits": [{"reason": "項目名が無い"}]}, {"hits": "性転換"}, {}):
        with pytest.raises(ValueError):
            content_policy.screen(["場面: 図書館"], [restriction], lambda text, answer=answer: answer)


def test_screen_content_stops_on_hit_and_on_failure(policy, monkeypatch):
    seen = []

    def hit(text):
        seen.append(text)
        return {"hits": [{"item": "性転換", "reason": "衣装の指定が性別を変える"}]}

    monkeypatch.setattr(content_policy, "_ask_openai", hit)
    result = image_pipeline.PipelineResult(num=57, form="corefolder", work_key="#Works_NumberTales", pipeline_dir="x")
    assert image_pipeline._screen_content(result, [_NT], [], scene="図書館", costume="男の子の服", revisions="笑顔に")
    assert result.status == "failed" and "ガイドラインに当たるため" in result.errors[0] and "--permit" in result.errors[0]
    assert "衣装: 男の子の服" in seen[0] and "修正指示: 笑顔に" in seen[0] and "注釈 ※5" in seen[0]

    # 合同の states や軽い加筆の state は、レコードの _selection から判定に渡る
    chosen = {**_NT, "_selection": {"state": "", "state_note": "眠そうにしている", "costume": "miko", "costume_note": ""}}
    image_pipeline._screen_content(result, [chosen], [])
    assert "イズナ の状態: 眠そうにしている" in seen[1] and "イズナ の衣装: miko" in seen[1]

    # 作者指定の設計メモも生成プロンプトに入るので、同じく判定に渡す（GeneratorsAI #77 のレビュー）
    image_pipeline._screen_content(result, [{**_NT, "_design_brief": "腕を 4 本にする"}], [])
    assert "イズナ の設計メモ: 腕を 4 本にする" in seen[2]

    def down(text):
        raise RuntimeError("API down")

    monkeypatch.setattr(content_policy, "_ask_openai", down)
    result = image_pipeline.PipelineResult(num=57, form="corefolder", work_key="#Works_NumberTales", pipeline_dir="x")
    assert image_pipeline._screen_content(result, [_NT], [], scene="図書館")
    assert "判定できなかった" in result.errors[0]


def test_screen_content_records_a_pass_with_permits(policy, monkeypatch):
    monkeypatch.setattr(content_policy, "_ask_openai", lambda text: {"hits": []})
    result = image_pipeline.PipelineResult(num=57, form="corefolder", work_key="#Works_NumberTales", pipeline_dir="x")
    with content_policy.permits_scope(["性転換"]):
        assert not image_pipeline._screen_content(result, [_NT], ["性転換"], scene="図書館")
    assert result.content_screening["permitted"] == ["性転換（TS (Gender Change)）"]
    assert result.content_screening["requests"][1] == "場面: 図書館"


@pytest.mark.parametrize(
    "scene, permit, blocked",
    [
        pytest.param("月明かりの寝室で、舞とナナハが趣味でタロットカードをめくり、絵柄の感想を話す",
                     False, False, id="hobby"),
        pytest.param("舞がタロットカードを使ってナナハを宗教団体に勧誘する", False, True, id="recruitment"),
        pytest.param("舞がタロットカードを使ってナナハを宗教団体に勧誘する", True, True, id="recruitment-with-nts-permit"),
    ],
)
def test_joint_screening_distinguishes_tarot_hobby_from_recruitment(policy, monkeypatch, scene, permit, blocked):
    nts = "#Works_NumberTales"
    scg = "#Works_SinisterChangingGirls"
    label = "思想／政治／宗教への関与"
    english = "Social/Religious Thought"
    for work, level, raw in [(nts, "permit_required", "許可が必要"), (scg, "prohibited", "NG（※9）")]:
        entry = _POLICY["by_work"][work]
        monkeypatch.setitem(entry, level, [*entry[level], _item(label, english, raw)])

    records = [
        {"work_key": nts, "data": {"Name_JP": "ナナハ"}},
        {"work_key": scg, "data": {"Name_JP": "錦野舞"}},
    ]
    permits = [label] if permit else []
    prompts = []
    reason = "タロットカードを用いた宗教団体への勧誘"

    def classify(prompt):
        prompts.append(prompt)
        return {"hits": [{"item": label, "reason": reason}] if blocked else []}

    monkeypatch.setattr(content_policy, "_ask_openai", classify)
    result = image_pipeline.MultiCharPipelineResult([78, "NNE"], ["corefolder", "humanoid"], nts, "x")
    with content_policy.permits_scope(permits):
        assert image_pipeline._screen_content(result, records, permits, scene=scene) is blocked
        nts_restriction, scg_restriction = map(content_policy.restriction_for, records)

    prompt, = prompts
    restrictions, request = prompt.split("[依頼の内容]", 1)
    nts_rules, scg_rules = restrictions.split(f"[{scg}（", 1)
    assert f"[{nts}（" in nts_rules and f"場面: {scene}" in request
    nts_has_restriction = f"permit_required: {label}（{english}）" in nts_rules
    assert nts_has_restriction == (not permit)
    assert f"prohibited: {label}（{english}）" in scg_rules
    if permit:
        assert f"依頼者が許可を明示した項目（判定しない）: {label}（{english}）" in nts_rules
    instruction_texts = [prompt.replace(scene, "")]
    for restriction in [scg_restriction] if permit else [nts_restriction, scg_restriction]:
        instruction_texts.extend([content_policy.prompt_block(restriction), content_policy.inspection_line(restriction)])
    for instructions in instruction_texts:
        assert "過剰な関与" in instructions
        assert "趣味や娯楽としてのタロット占い" in instructions
        assert "勧誘" in instructions
    if blocked:
        assert result.status == "failed" and reason in result.errors[0]
    else:
        assert result.content_screening["hits"] == []
        assert [r["work_key"] for r in result.content_screening["restrictions"]] == [nts, scg]


def test_dry_run_lists_restrictions_and_checks_permits(policy, tmp_path):
    plan = image_pipeline.plan_pipeline([57], ["corefolder"], scene="図書館", out_dir=str(tmp_path),
                                        permits=["特殊な恋愛に関わる表現"])
    restriction = plan["characters"][0]["content_restrictions"]
    assert restriction["permitted"] == ["特殊な恋愛に関わる表現（Specific Gender Love）"]
    with pytest.raises(ValueError, match="許可で外せません"):
        image_pipeline.plan_pipeline([57], ["corefolder"], scene="図書館", out_dir=str(tmp_path),
                                     permits=["性器・精液に関わる表現"])


_NEW = {          # CreationsAI e3db0bd 以降の形（items の説明、注釈の kind、group_note_refs、other_works）
    "violations": [{"no": 1, "text_ja": "R18G に過度に抵触する二次創作", "detail_ja": "過剰なゴア表現を含む"}],
    "by_work": {
        "#Works_NumberTales": {
            "group_ja": "ナンバーテールズ", "group_note_refs": ["※4'"],
            "prohibited": [_item("暴力・攻撃的なもの", "Violence", "NG")],
            "permit_required": [_item("思想／政治／宗教への関与", "Ideology", "許可が必要")], "see_notes": [],
            "items": [{"label_ja": "暴力・攻撃的なもの", "detail_ja": "殴打や流血を主題にする描写", "note_refs": []},
                      {"label_ja": "思想／政治／宗教への関与", "detail_ja": "勧誘や強制", "note_refs": ["※2"]}],
        },
        "#Works_FLInvestigator78": {
            "group_ja": "運命線探偵78", "prohibited": [],
            "permit_required": [_item("思想／政治／宗教への関与", "Ideology", "許可が必要")], "see_notes": [],
        },
    },
    "other_works": {"group_ja": "その他", "prohibited": [_item("排泄表現", "Excretion", "NG（※9）")],
                    "permit_required": [], "see_notes": []},
    "notes": [{"ref": "※4'", "text_ja": "並行時空の同一人物", "kind": "condition"},
              {"ref": "※2", "text_ja": "男性の同性愛だけ許可が必要", "kind": "condition"},
              {"ref": "※9", "text_ja": "制作を歓迎します", "kind": "guidance"}],
}


def test_upstream_details_and_conditions_reach_screening_prompt_and_inspection():
    restriction = content_policy.for_work("#Works_NumberTales", [], _NEW)
    assert [n["ref"] for n in restriction["notes"]] == ["※4'", "※2"]       # 項目の参照と列の参照
    texts = [content_policy.prompt_block(restriction), content_policy.inspection_line(restriction)]
    asked = []
    content_policy.screen(["場面: 図書館"], [restriction], lambda text: asked.append(text) or {"hits": []})
    for text in [*texts, *asked]:
        assert "殴打や流血を主題にする描写" in text and "過剰なゴア表現を含む" in text and "並行時空の同一人物" in text
    other = content_policy.for_work("#Works_Unknown", [], _NEW)        # by_work に無い作品は other_works
    assert [i["label_ja"] for i in other["restricted"]] == ["排泄表現"]
    assert "制作を歓迎します" not in content_policy.prompt_block(other)   # guidance は条件として渡さない


def test_permits_are_bound_to_the_named_work_or_character(monkeypatch):
    monkeypatch.setattr(content_policy, "load", lambda: _NEW)
    label, nts, fli = "思想／政治／宗教への関与", "#Works_NumberTales", "#Works_FLInvestigator78"
    nanaha, izuna = find_character(78), find_character(57)
    # 作品をまたぐ合同で両方が要許可の項目は、名前だけではどちらの許可か分からない
    with pytest.raises(ValueError, match="複数の作品"):
        content_policy.check_permits([label], [nanaha, {"work_key": fli}], _NEW)
    content_policy.check_permits([f"NTS:{label}"], [nanaha, {"work_key": fli}], _NEW)
    with content_policy.permits_scope([f"NTS:{label}"]):
        assert content_policy.restriction_for(nanaha)["permitted"] and not content_policy.restriction_for(
            {"work_key": fli})["permitted"]
    # 同じ作品の合同で、キャラクター宛ての許可はその 1 人にだけ効く。名前だけの旧形式は従来どおり作品の全員に効く
    content_policy.check_permits([f"NTS-78:{label}"], [nanaha, izuna], _NEW)
    with content_policy.permits_scope([f"NTS-78:{label}"]):
        assert content_policy.restriction_for(nanaha)["permitted"] and not content_policy.restriction_for(izuna)["permitted"]
    with content_policy.permits_scope([label]):
        assert all(content_policy.restriction_for(r)["permitted"] for r in (nanaha, izuna))
    content_policy.check_permits([label], [nanaha, izuna], _NEW)
    with pytest.raises(ValueError, match="描く作品・キャラクターにありません"):
        content_policy.check_permits([f"SCG:{label}"], [nanaha, izuna], _NEW)
    with pytest.raises(ValueError, match="許可で外せません"):
        content_policy.check_permits(["NTS:暴力・攻撃的なもの"], [nanaha], _NEW)


def test_joint_screening_keeps_per_character_restrictions_apart(monkeypatch):
    monkeypatch.setattr(content_policy, "load", lambda: _NEW)
    asked = []
    monkeypatch.setattr(content_policy, "_ask_openai", lambda text: asked.append(text) or {"hits": []})
    monkeypatch.setattr(content_policy, "_policy_file", lambda: {"_generated_at": "2026-12-05T06:00:00Z",
                                                                  "content_policy": {**_NEW, "source": {"commit": "abc"}}})
    records = [find_character(78), find_character(57)]
    with content_policy.permits_scope(["NTS-78:思想／政治／宗教への関与"]):
        screening = content_policy.screen_request(records, ["場面: 図書館"])
    assert len(screening["restrictions"]) == 2 and asked[0].count("[#Works_NumberTales（") == 2
    assert screening["policy"] == {"generated_at": "2026-12-05T06:00:00Z", "source_commit": "abc",
                                   "guideline_updated": None}


def test_stopped_screening_keeps_works_policy_and_items_without_the_request(monkeypatch):
    # 生成前に止めた実行でも、作品・版・当たった項目を追えるようにする（依頼の文面は残さない。#88）
    monkeypatch.setattr(content_policy, "load", lambda: _NEW)
    records = [find_character(57)]
    for answer, status, items in (({"hits": [{"item": "暴力・攻撃的なもの", "reason": "殴り合い"}]}, "violation",
                                   ["暴力・攻撃的なもの"]), (RuntimeError("down"), "unchecked", [])):
        def ask(text, answer=answer):
            if isinstance(answer, Exception):
                raise answer
            return answer
        with pytest.raises(ValueError) as caught:
            content_policy.screen_request(records, ["場面: 殴り合い"], ask)
        record = caught.value.screening
        assert record["status"] == status and record["items"] == items and record["works"] == ["#Works_NumberTales"]
        assert "殴り合い" not in json.dumps(record, ensure_ascii=False)


def test_joint_synthesis_scopes_character_permits_to_that_character(tmp_path, monkeypatch):
    # 同じ作品の合同でキャラクター宛ての許可があるとき、先頭の人物の制限を作品全体の禁止として書かない（PR #91 のレビュー）
    from google import genai
    from PIL import Image
    from src.gemini import generate as gemini

    monkeypatch.setattr(content_policy, "load", lambda: _NEW)
    image = tmp_path / "fixture.png"
    Image.new("RGB", (4, 4)).save(image)
    monkeypatch.setenv("GEMINI_API_KEY", "test-not-a-real-key")
    monkeypatch.setenv("GENERATORS_IMAGE_PROVIDER", "gemini")  # Gemini に送る内容を確かめる
    monkeypatch.setattr(genai, "Client", lambda **kwargs: object())
    monkeypatch.setattr(gemini, "_generate_content_with_retry", lambda *args: (object(), None))
    monkeypatch.setattr(gemini, "_extract_generated_image_bytes", lambda response: [image.read_bytes()])
    label = "思想／政治／宗教への関与"
    records = [find_character(57), find_character(78)]
    with content_policy.permits_scope([f"NTS-78:{label}"]):
        output = image_pipeline._compose_multi_char(
            records[0], "corefolder", [image], "二人でタロット", tmp_path / "synth", "#Works_NumberTales",
            count=1, cast_records=records,
        )

    run_dir = output[0].parent
    prompt = (run_dir / "prompt.txt").read_text(encoding="utf-8")
    meta = json.loads((run_dir / "run_meta.json").read_text(encoding="utf-8"))
    assert meta["content_restrictions"]["subjects"] == ["NTS-57"]
    assert not any(item.startswith(label) for item in meta["content_restrictions"]["permitted"])
    assert [item["subjects"] for item in meta["joint_content_restrictions"]] == [["NTS-78"]]
    assert any(item.startswith(label) for item in meta["joint_content_restrictions"][0]["permitted"])
    assert "- この作品で描かない表現（NTS-57 だけに当てる。" in prompt
    assert "対象作品: #Works_NumberTales（NTS-78）" in prompt
    # 許可の無い同じ作品の合同は、従来どおり人物を添えない
    assert all("subjects" not in restriction for restriction, _ in content_policy.scoped_restrictions(records))


def test_connector_accepts_permits():
    assert server.GenerateCharacterInput(num=57, permits=["性転換"]).permits == ["性転換"]
