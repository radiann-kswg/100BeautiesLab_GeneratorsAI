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


def test_connector_accepts_permits():
    assert server.GenerateCharacterInput(num=57, permits=["性転換"]).permits == ["性転換"]
