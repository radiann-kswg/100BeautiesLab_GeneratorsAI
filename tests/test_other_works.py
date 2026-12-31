"""NumberTales 以外の作品 (獣爾騎兵・豹変系女子) をバッジで指定して生成経路へ通す回帰テスト (課金なし)。"""
import asyncio
import json
from pathlib import Path

import pytest

from src import batch_generate
from src.pipeline import db_collector
from src.pipeline import design_reference as dr
from src.utils.dataset import (
    build_dalle_prompt, build_gemini_prompt, find_character, get_characters, record_badge,
    record_num, resolve_index_def, resolve_target,
)
from src.utils.paths import build_run_output_dir

_NTS, _SAR, _SCG = "#Works_NumberTales", "#Works_ShauErRiders", "#Works_SinisterChangingGirls"
_JOINT_SCENE = "月明かりの下でタロットカードをめくる"
_JOINT_CAST = [
    ("NTS-78", 78, "corefolder", _NTS, "char_NTS-078"),
    ("SCG-NNE", "NNE", "humanoid", _SCG, "char_SCG-NNE"),
]


def _manifest_ready() -> bool:
    try:
        return find_character("Mouse", _SAR) is not None
    except Exception:  # noqa: BLE001
        return False


pytestmark = pytest.mark.skipif(
    not _manifest_ready(),
    reason="_creations-ai サブモジュール/manifest 未配置環境では実データ依存テストを skip",
)


def test_badges_follow_the_upstream_declaration():
    # 作品別 db_type.json の $IndexDef.$badge どおり: Num_Badge / 辞書の Beast_Badge / 方位そのまま
    assert record_badge(find_character(57)) == "57"
    assert record_badge(find_character("2-alt")) == "2B"
    assert record_badge(find_character("Mouse", _SAR)) == "EZ1"
    assert record_badge(find_character("ENE", _SCG)) == "ENE"
    # 許可済みキャラクターは全員、作品コード付きのバッジ 1 語で本人に届く
    codes = {_NTS: "NTS", _SAR: "SAR", _SCG: "SCG"}
    # 同じ識別子 "W" を別 DB に持つ豹変系女子は、後ろの DB をバッジで指す
    assert find_character(resolve_target("SCG-W")[0], _SCG)["db_key"] == "#DB_Primary"
    assert find_character(resolve_target("SCG-AW")[0], _SCG)["db_key"] == "#DB_Regioministrators"
    for record in get_characters():
        code = codes.get(record["work_key"])
        if not code:
            continue
        num, _form, work = resolve_target(f"{code}-{record_badge(record)}")
        assert work == record["work_key"] and find_character(num, work)["id"] == record["id"], record["id"]


def test_badge_omits_a_series_already_in_the_number():
    # 上流 tests/graph.badge.test.js と同じ例。汎用オートマトンの実際の宣言で確かめる
    for series, num, badge in (("40", 4001, "4001"), ("40", "40106", "40106"), ("45", "4511", "4511"),
                               ("74x", "181", "74x181"), ("K155", "ID1", "K155ID1"), ("40", None, "40")):
        record = {"work_key": "#Works_UnauthedLogica", "db_key": "#DB_Mobs7274",
                  "data": {"Logic": {"LogicSeries": series, "Num": num}}}
        assert record_badge(record) == badge


def test_index_def_is_chosen_by_exact_name_then_longest_prefix_then_work_default():
    # 上流 lib/graph/graph-model.js の resolveIndexDef() と同じ順（宣言順には依らない）
    types = {"$IndexDef": {"hashTag": "Model"}, "$IndexDef_Mobs*": {"hashTag": "Logic"},
             "$IndexDef_Mobs72*": {"hashTag": "Logic72"}, "$IndexDef_Mobs755": {"hashTag": "Logic755"},
             "$IndexDef_*": {"hashTag": "Never"}}
    for db_key, root in (("#DB_Mobs755", "Logic755"), ("#DB_Mobs7274", "Logic72"), ("#DB_Mobs", "Logic"),
                         ("#DB_MobsX", "Logic"), ("#DB_PrimaryMobs", "Model"), ("#DB_Primary", "Model"),
                         (None, "Model")):
        assert resolve_index_def(types, db_key)["hashTag"] == root, db_key
    assert resolve_index_def({}, "#DB_Primary") == {}


@pytest.mark.parametrize("args, expected", [
    ((57,), (57, "corefolder", _NTS)),
    (("NTS-2B",), ("2-alt", "corefolder", _NTS)),
    (("2-alt",), ("2-alt", "corefolder", _NTS)),          # ハイフン入りの Num は作品コードと取り違えない
    (("EZ1", "corefolder", _SAR), ("Mouse", "humanoid", _SAR)),
    (("sar-ez13",), ("Cat", "humanoid", _SAR)),           # 作品コードから作品を決める。大小文字は問わない
    (("Mouse", "humanoid", _SAR), ("Mouse", "humanoid", _SAR)),
    (("SCG-ENE", "corefolder"), ("ENE", "humanoid", _SCG)),
    (("XX-1",), ("XX-1", "corefolder", _NTS)),            # 未知のコードはそのまま (見つからない扱いになる)
])
def test_resolve_target_maps_badges_to_internal_values(args, expected):
    assert resolve_target(*args) == expected
    assert resolve_target(*resolve_target(*args)) == expected   # 解決済みの値を通しても変わらない


def test_other_work_prompts_drop_numbertales_rules_and_keep_story_states():
    mouse = find_character("Mouse", _SAR)
    assert record_num(mouse) == "Mouse" and "Num" not in mouse["data"]
    for prompt in (build_gemini_prompt(mouse, "humanoid", scene="x")["prompt"],
                   build_dalle_prompt(mouse, "humanoid", scene="x")):
        assert "corefolder" not in prompt and "私服" not in prompt and "番号印字仕様" not in prompt
        # 2026-11-19 の上流で獣爾騎兵にも AIHints が入った。有無に応じて正典の書き方が変わる
        assert ("AIHints を正典とし" if mouse.get("ai_hints") else "AIHints を持たない作品のため") in prompt
        assert "Mouse (large and round)" in prompt and "count: 1" in prompt
        assert "共通配色の上書き #408784" in prompt
    runo = build_gemini_prompt(find_character("E", _SCG), "humanoid", scene="x")["prompt"]
    assert "- Eye / character's Both / Motif: reddish orange" in runo                      # 豹変前は通常の項目
    fox = [line for line in runo.splitlines() if "Fox" in line]
    assert fox and all(line.startswith("- [別状態 afterChanged だけの特徴。") for line in fox)
    izuna = build_gemini_prompt(find_character(57), "humanoid", scene="x")["prompt"]
    assert "私服寄りの humanoid 表現を優先すること" in izuna and "AIHints を正典とし" in izuna
    assert "別状態" not in izuna


def test_default_states_are_drawn_as_ordinary_entries():
    from src.utils.dataset import build_appearance_detail_block
    block = build_appearance_detail_block({"data": {"AppearanceDetail": [
        {"Formation": "normal", "BodyPart": ["#BodyPart_Tail"], "Attrs": [{"value_EN": "snake tail"}]},
        {"Formation": "beasted", "BodyPart": ["#BodyPart_Arm"], "Attrs": [{"value_EN": "scaled arms"}]},
    ]}}, "humanoid")
    assert "- Tail: snake tail" in block                           # 獣化前は通常の項目
    assert "- [別状態 beasted だけの特徴。" in block


def test_stage2_uses_appearance_detail_as_canon_only_for_works_without_ai_hints(tmp_path, monkeypatch):
    prompts = []

    def observe(prompt, refs):
        prompts.append(prompt)
        return {"observations": ["丸い耳"], "unknowns": [], "conflicts": [], "sources": ["official.png"]}

    monkeypatch.setattr(dr, "_observe", observe)
    data = db_collector.collect_character_data("Mouse", "humanoid", tmp_path / "sar", _SAR)
    assert data["spec"]["char_num"] == "Mouse" and data["spec"]["work_title"] == "獣爾騎兵"
    assert data["spec"]["design_reference"]["observations"] == ["丸い耳"]
    mouse = find_character("Mouse", _SAR)        # 上流が AIHints を足すと、正典の書き方が変わる
    if mouse.get("ai_hints"):
        assert "AIHints 文面が正典" in prompts[0] and "[DB部位別仕様] が正典" not in prompts[0]
    else:
        assert "[DB部位別仕様] が正典" in prompts[0]
    assert "#Mouse" not in prompts[0]
    summary = json.loads((tmp_path / "sar" / "stage2_db" / "db_summary.json").read_text(encoding="utf-8"))
    assert summary["num"] == "Mouse" and summary["reference_local_count"] >= 1
    # NumberTales は AIHints が正典のまま。無ければ観察へ進まず確認待ちになる
    bare = {"data": {"Num": 57, "AppearanceDetail": [{"BodyPart": ["#BodyPart_Ear"], "Attrs": [{"value_EN": "fox"}]}]},
            "ai_training": {"allowed": True}}

    def no_answer(warning):
        assert warning["reason"] == "CreationsAI の AIHints がありません"
        raise dr.ReferenceConfirmationRequired("回答待ち")

    with pytest.raises(dr.ReferenceConfirmationRequired):
        dr.collect_design_reference(bare, "humanoid", {}, tmp_path / "nts", no_answer)
    assert len(prompts) == 1


def test_pipeline_carries_an_other_work_badge_through_the_stages(tmp_path, monkeypatch):
    """作品コード付きのバッジ 1 語で、Stage 1〜3 の入口まで作品・識別子・形態が揃って届く (API は偽物)。"""
    from src.pipeline import image_pipeline as ip

    monkeypatch.setattr(dr, "_observe", lambda prompt, refs: {
        "observations": ["丸い耳"], "unknowns": [], "conflicts": [], "sources": ["official.png"]})
    monkeypatch.setattr(ip, "generate_random_scene", lambda record, form: "訓練場で構えているシーン")
    monkeypatch.setattr(ip, "refine_prompt_dual", lambda record, form, **kw: {
        "openai": "p", "gemini": "p", "base_gemini": "p", "base_dalle": "p", "ref_urls": [], "ref_locals": []})
    seen = {}

    def rough(record, form, **kwargs):
        seen["rough"] = (record_num(record), form, kwargs["work_key"])
        return {"all": []}      # ラフを返さず、Stage 3 で止める

    monkeypatch.setattr(ip, "generate_rough_images", rough)
    result = ip.run_image_pipeline("SAR-EZ1", out_dir=str(tmp_path), skip_canva=True)
    assert (result.num, result.form, result.work_key) == ("Mouse", "humanoid", _SAR)
    assert seen["rough"] == ("Mouse", "humanoid", _SAR) and result.status == "partial"
    run_dir = Path(result.pipeline_dir)
    assert run_dir.name.endswith("_pipeline_humanoid_numMouse")
    summary = json.loads((run_dir / "stage2_db" / "db_summary.json").read_text(encoding="utf-8"))
    assert (summary["num"], summary["num_badge"], summary["form"]) == ("Mouse", "EZ1", "humanoid")


@pytest.fixture
def joint_without_apis(monkeypatch):
    from src.gemini import generate
    from src.pipeline import image_pipeline, stage_cli

    monkeypatch.setenv("GEMINI_INTER_CHAR_SLEEP", "0")
    monkeypatch.setenv("GEMINI_IMAGE_SLEEP", "0")
    monkeypatch.setattr(dr, "_observe", lambda prompt, refs: {
        "observations": ["公式の外見"], "unknowns": [], "conflicts": [], "sources": ["official.png"]})

    def refine(record, form, **kwargs):
        return {"base_gemini": f"{record['work_key']} / {form}"}

    monkeypatch.setattr(image_pipeline, "refine_prompt_dual", refine)
    monkeypatch.setattr(stage_cli, "refine_prompt_dual", refine)
    rough_calls = []
    correction_calls = []

    def rough(**kwargs):
        out_dir = Path(kwargs["out_dir"])
        rough_calls.append((
            kwargs["num"], kwargs["form"], kwargs["work_key"], out_dir.parent.name,
        ))
        return [out_dir / "rough.png"]

    def correct(record, form, *, char_spec, pipeline_dir, work_key, **kwargs):
        assert (char_spec["char_num"], char_spec["form"]) == (record_num(record), form)
        correction_calls.append((record_num(record), form, work_key, pipeline_dir.name))
        return {"all": []}  # 清書候補を返さず Stage 4 で止める

    monkeypatch.setattr(generate, "generate_image", rough)
    monkeypatch.setattr(image_pipeline, "correct_rough_images", correct)
    monkeypatch.setattr(image_pipeline, "_compose_multi_char", lambda *args, **kwargs: [])
    return rough_calls, correction_calls


@pytest.mark.parametrize("cast, explicit_forms", [
    (_JOINT_CAST, True), (_JOINT_CAST[::-1], False),
], ids=["nts-first-explicit-forms", "scg-first-default-forms"])
def test_joint_mcp_dry_run_uses_each_badges_work(cast, explicit_forms):
    pytest.importorskip("mcp")
    from src.mcp_server import server

    params = server.GenerateJointInput(
        nums=[char[0] for char in cast], forms=[char[2] for char in cast] if explicit_forms else None,
        scene=_JOINT_SCENE, dry_run=True,
    )
    plan = json.loads(asyncio.run(server.numbertales_generate_joint(params)))

    assert plan["status"] == "dry_run", plan.get("message")
    assert plan["scene"] == _JOINT_SCENE
    assert [(c["num"], c["form"], c["work_key"]) for c in plan["characters"]] == [
        (num, form, work) for _, num, form, work, _ in cast
    ]
    for char, (badge, *_) in zip(plan["characters"], cast):
        assert f"cnsp_img{badge}.png" in char["official_references"]


def test_joint_dry_run_retains_first_badges_work_for_bare_badges():
    from src.pipeline.image_pipeline import plan_pipeline

    plan = plan_pipeline(["SAR-EZ1", "EZ4"], scene=_JOINT_SCENE)
    assert plan["work_key"] == _SAR
    assert [(c["num"], c["form"]) for c in plan["characters"]] == [("Mouse", "humanoid"), ("Rabbit", "humanoid")]


def test_joint_mcp_dry_run_retains_legacy_form_fallback_for_short_list():
    pytest.importorskip("mcp")
    from src.mcp_server import server

    params = server.GenerateJointInput(nums=[25, 57], forms=["humanoid"], dry_run=True, scene=_JOINT_SCENE)
    plan = json.loads(asyncio.run(server.numbertales_generate_joint(params)))

    assert plan["status"] == "dry_run", plan.get("message")
    assert [c["form"] for c in plan["characters"]] == ["humanoid", "humanoid"]


def _assert_stage2_summaries(run_dir, cast):
    for _, num, form, work, char_dir in cast:
        stage2 = run_dir / char_dir / "stage2_db"
        summary = json.loads((stage2 / "db_summary.json").read_text(encoding="utf-8"))
        assert (summary["num"], summary["form"]) == (num, form)
        design_log = json.loads((stage2 / "design_reference" / "run_meta.json").read_text(encoding="utf-8"))
        assert design_log["work_key"] == work


def test_joint_pipeline_passes_each_work_to_stages2_through4(tmp_path, joint_without_apis):
    from src.pipeline.image_pipeline import run_combined_pipeline

    result = run_combined_pipeline(
        nums=[char[0] for char in _JOINT_CAST], scene=_JOINT_SCENE, out_dir=str(tmp_path), skip_canva=True,
    )

    assert result.status == "partial", result.errors
    rough_calls, correction_calls = joint_without_apis
    assert rough_calls == correction_calls == [char[1:] for char in _JOINT_CAST]
    run_dir = Path(result.pipeline_dir)
    _assert_stage2_summaries(run_dir, _JOINT_CAST)
    summary = json.loads((run_dir / "pipeline_summary.json").read_text(encoding="utf-8"))
    assert summary["work_keys"] == [_NTS, _SCG]


def test_joint_pipeline_keeps_equal_ids_from_different_works_separate(tmp_path, monkeypatch, joint_without_apis):
    pytest.importorskip("mcp")
    from src.mcp_server.server import GenerateJointInput
    from src.pipeline.image_pipeline import run_combined_pipeline
    from src.utils import dataset

    records = [
        {
            "_type": "character", "work_key": work,
            "data": {"Num": "001", "Num_Badge": "001", "Name_JP": name},
            "ai_hints": {"common": {"identity_tags": [name]}},
            "ai_training": {"allowed": True},
        }
        for name, work in [("SCG sample", _SCG), ("NTS sample", _NTS)]
    ]
    monkeypatch.setattr(dataset, "load_manifest", lambda *args, **kwargs: records)
    params = GenerateJointInput(nums=["001", "NTS-001"], work_key=_SCG)
    result = run_combined_pipeline(
        nums=params.nums, work_key=params.work_key, scene=_JOINT_SCENE,
        out_dir=str(tmp_path), skip_canva=True,
    )

    assert result.status == "partial", result.errors
    rough_calls, correction_calls = joint_without_apis
    assert rough_calls == correction_calls == [
        ("001", "humanoid", _SCG, "char_SCG-001"),
        ("001", "corefolder", _NTS, "char_NTS-001"),
    ]


def test_joint_stage_cli_resumes_each_character_by_qualified_badge(tmp_path, joint_without_apis):
    from src.pipeline.stage_cli import build_parser

    parser = build_parser()

    def run(*args):
        parsed = parser.parse_args(args)
        parsed.func(parsed)

    cast = _JOINT_CAST[::-1]
    run("stage1", "--nums", ",".join(char[0] for char in cast), "--scene", _JOINT_SCENE, "--out", str(tmp_path))
    run_dir, = tmp_path.glob("*/*")
    run("stage2", "--run-dir", str(run_dir))
    for badge, *_ in cast:
        run("stage3", "--run-dir", str(run_dir), "--badge", badge)

    _assert_stage2_summaries(run_dir, cast)
    rough_calls, _ = joint_without_apis
    assert rough_calls == [char[1:] for char in cast]


def test_run_names_and_batch_plan_use_the_resolved_identity(tmp_path, capsys):
    run_dir = build_run_output_dir("pipeline", *resolve_target("SAR-EZ1")[:2], base_dir=tmp_path, create=False)
    assert run_dir.name.endswith("_pipeline_humanoid_numMouse")
    results = batch_generate.run_batch(["SAR-EZ1", "ez4"], ["corefolder", "humanoid"], ["gemini"], dry_run=True)
    assert [(r.num, r.form, r.detail) for r in results] == [
        ("Mouse", "humanoid", "dry-run"), ("Rabbit", "humanoid", "dry-run")]
    assert "NOT_FOUND" not in capsys.readouterr().out
