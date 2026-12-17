"""prompt-pack（確定済みの構図の受け渡し, Issue #112）の読み込みと、ラフの枚数の指定 (課金なし)。"""
import asyncio
import sys

import pytest

from src.pipeline.prompt_pack import ROUGH_COUNT_MAX, ROUGH_COUNT_MIN, load_pack, parse_pack

_PACK = """
schema: prompt-pack/v1
approved_by: radiann
tested_in: gemini-app
target:
  num: 25
  form: humanoid
scene: "図書館で本を読んでいる"
composition: "斜め前から、上半身"
prompt_additions: |
  午後のやわらかい自然光
avoid: ["文字", "背景の人物"]
run:
  rough_count: 3
notes: "Gemini 試行 2026-12-12"
"""


def _data(**changes):
    import yaml

    data = yaml.safe_load(_PACK)
    data.update(changes)
    return data


def test_pack_maps_to_pipeline_arguments():
    pack = load_pack(_PACK)
    kwargs = pack.generate_kwargs()
    assert kwargs["num"] == 25 and kwargs["form"] == "humanoid" and kwargs["rough_count"] == 3
    assert kwargs["composition"] == "斜め前から、上半身"
    assert kwargs["scene"] == "図書館で本を読んでいる; 補足: 午後のやわらかい自然光; 描かないもの: 文字、背景の人物"
    assert pack.meta() == {"schema": "prompt-pack/v1", "source": "inline", "approved_by": "radiann",
                           "tested_in": "gemini-app", "notes": "Gemini 試行 2026-12-12", "rough_count": 3,
                           "final_count": None, "observation_cache": False, "route": "five_stage",
                           "candidate_count": None}
    assert pack.run_options() == {"final_count": None, "observation_cache": False, "route": "five_stage",
                                  "candidate_count": None}
    assert "final_count" not in kwargs and "observation_cache" not in kwargs   # MCP の入力欄には混ぜない


def test_pack_without_extras_keeps_scene_and_default_roughs():
    data = _data(prompt_additions="", avoid=[])
    del data["run"]
    pack = parse_pack(data)
    assert pack.scene_text() == "図書館で本を読んでいる"
    assert pack.rough_count is None


def test_pack_file_is_read_by_path(tmp_path):
    path = tmp_path / "20261212_25-library.yaml"
    path.write_text(_PACK, encoding="utf-8")
    pack = load_pack(str(path))
    assert pack.num == 25 and pack.source == path.as_posix()


def test_missing_pack_file_is_reported(tmp_path):
    with pytest.raises(ValueError, match="見つかりません"):
        load_pack(str(tmp_path / "missing.yaml"))


def test_path_is_not_read_when_paths_are_not_allowed(tmp_path):
    """MCP は本文だけを受け付ける。パスを渡しても、サーバーのファイルを読まない。"""
    path = tmp_path / "pack.yaml"
    path.write_text(_PACK, encoding="utf-8")
    with pytest.raises(ValueError, match="対応表"):
        load_pack(str(path), allow_path=False)


@pytest.mark.parametrize("changes, message", [
    ({"schema": "prompt-pack/v2"}, "schema"),
    ({"approved_by": ""}, "approved_by"),
    ({"scene": ""}, "scene"),
    ({"target": {"nums": [25, 52], "form": "humanoid"}}, "単体生成だけ"),
    ({"target": {"num": 25, "form": "sphere"}}, "target.form"),
    ({"target": {"num": 0, "form": "humanoid"}}, "1 以上"),
    ({"target": {"form": "humanoid"}}, "target.num"),
    ({"avoid": [1, 2]}, "avoid"),
    ({"run": {"rough_count": ROUGH_COUNT_MIN - 1}}, "rough_count"),
    ({"run": {"rough_count": ROUGH_COUNT_MAX + 1}}, "rough_count"),
    ({"run": {"rough_count": True}}, "rough_count"),
    ({"features": "耳は狐"}, "知らない項目"),
    ({"scene": "あ" * 601}, "長すぎ"),
    ({"scene": "あ" * 400, "prompt_additions": "い" * 400}, "合わせた場面の文が長すぎ"),
    ({"target": {"num": 25, "from": "humanoid"}}, "target に知らない項目"),
    ({"run": {"rough_counts": 2}}, "run に知らない項目"),
    ({"run": {1: 2, "rough_counts": 2}}, "run に知らない項目"),
    ({"run": False}, "run は対応表"),
])
def test_invalid_packs_are_rejected(changes, message):
    with pytest.raises(ValueError, match=message):
        parse_pack(_data(**changes))


def test_broken_yaml_is_reported():
    with pytest.raises(ValueError, match="YAML"):
        load_pack("schema: [prompt-pack/v1")


def test_rough_count_is_checked_before_any_output(tmp_path):
    """範囲外のラフの枚数は、出力フォルダーを作る前（課金の前）に止める。"""
    from src.pipeline.image_pipeline import _ROUGH_COUNT, _rough_count_or_default, _run_image_pipeline

    assert _rough_count_or_default(None) == _ROUGH_COUNT
    assert _rough_count_or_default(3) == 3
    with pytest.raises(ValueError, match="rough_count"):
        _run_image_pipeline(25, "humanoid", out_dir=str(tmp_path), rough_count=1)
    assert not any(tmp_path.iterdir())


def test_rough_count_reaches_stage3_and_pack_is_recorded(tmp_path, monkeypatch):
    """pack のラフの枚数が Stage 3 に渡り、pack の要約が pipeline_summary.json に残る (API は呼ばない)。"""
    import json
    from pathlib import Path

    from src.pipeline import image_pipeline
    from src.utils import find_character

    if find_character(25, "#Works_NumberTales") is None:
        pytest.skip("CreationsAI のサブモジュールが無い環境")
    seen = {}

    def fake_rough(*_args, count, **_kwargs):
        seen["count"] = count
        return {"all": []}      # ラフ 0 枚 → Stage 3 の失敗として、ここで終わる

    monkeypatch.setattr(image_pipeline, "_screen_content", lambda *a, **k: False)
    monkeypatch.setattr(image_pipeline, "refine_prompt_dual", lambda *a, **k: {"openai": "o", "gemini": "g"})
    monkeypatch.setattr(image_pipeline, "collect_character_data", lambda *a, **k: {
        "record": find_character(25, "#Works_NumberTales"),
        "spec": {"char_name": "25", "violation_features": []},
        "references": {"urls": [], "local_paths": []},
    })
    monkeypatch.setattr(image_pipeline, "add_design_reference", lambda prompts, _spec: prompts)
    monkeypatch.setattr(image_pipeline, "generate_rough_images", fake_rough)
    result = image_pipeline._run_image_pipeline(
        25, "humanoid", out_dir=str(tmp_path), scene="図書館で本を読んでいる", skip_canva=True, tripo_check=False,
        rough_count=3, prompt_pack={"approved_by": "radiann", "rough_count": 3})
    assert seen["count"] == 3
    summary = json.loads((Path(result.pipeline_dir) / "pipeline_summary.json").read_text("utf-8"))
    assert summary["prompt_pack"] == {"approved_by": "radiann", "rough_count": 3}


def test_mcp_input_fills_fields_from_pack():
    from src.mcp_server.server import GenerateCharacterInput

    params = GenerateCharacterInput(pack=_PACK)
    assert params.num == 25 and params.form.value == "humanoid" and params.rough_count == 3
    assert params.scene.startswith("図書館で本を読んでいる")
    with pytest.raises(ValueError, match="pack に書いてあります"):
        GenerateCharacterInput(pack=_PACK, num=52)
    with pytest.raises(ValueError):
        GenerateCharacterInput(num=25, rough_count=1)
    with pytest.raises(ValueError, match="num"):
        GenerateCharacterInput()
    with pytest.raises(ValueError, match="images は pack と一緒に"):
        GenerateCharacterInput(pack=_PACK, images=[
            {"object_key": "test-image.png", "role": "composition", "provenance": "own_work"},
        ])


def test_mcp_rejects_oversize_pack_before_parsing(monkeypatch):
    from src.mcp_server.server import GenerateCharacterInput
    from src.pipeline import prompt_pack

    def unexpected_load(*args, **kwargs):
        pytest.fail("上限を超える入力を YAML として読み込んだ")

    monkeypatch.setattr(prompt_pack, "load_pack", unexpected_load)
    with pytest.raises(ValueError, match="4000"):
        GenerateCharacterInput(pack="a" * 4001)


def test_mcp_schema_accepts_num_or_pack():
    """実際に公開された MCP スキーマで num と pack の入力契約を確かめる。"""
    from jsonschema import Draft202012Validator
    from src.mcp_server.server import mcp

    tool = next(tool for tool in asyncio.run(mcp.list_tools()) if tool.name == "numbertales_generate_character")
    validator = Draft202012Validator(tool.inputSchema)
    assert validator.is_valid({"params": {"pack": _PACK, "dry_run": True}})
    assert validator.is_valid({"params": {"num": 25}})
    assert not validator.is_valid({"params": {"dry_run": True}})
    assert not validator.is_valid({"params": {"pack": " ", "dry_run": True}})
    assert not validator.is_valid({"params": {"num": 25, "pack": _PACK}})


@pytest.mark.parametrize("flag, value", [("--story", "story.md"), ("--form", "corefolder")])
def test_cli_rejects_conflicts_before_reading_pack(flag, value, monkeypatch, capsys):
    from src.pipeline.image_pipeline import main

    monkeypatch.setattr(sys, "argv", ["image_pipeline", "--from-pack", "missing.yaml", flag, value])
    with pytest.raises(SystemExit) as err:
        main()
    assert err.value.code == 2
    assert f"--from-pack は {flag} と一緒に使えません" in capsys.readouterr().err


def test_mcp_dry_run_receives_joined_pack_scene(monkeypatch):
    import yaml
    from src.mcp_server import server

    payload = yaml.safe_dump(_data(scene="場" * 400, prompt_additions="補" * 150), allow_unicode=True)
    seen = {}

    async def dry_run(**options):
        seen.update(options)
        return '{"status": "dry_run"}'

    monkeypatch.setattr(server, "_dry_run", dry_run)
    asyncio.run(server.mcp.call_tool("numbertales_generate_character", {"params": {"pack": payload, "dry_run": True}}))

    assert seen["scene"] == load_pack(payload, allow_path=False).scene_text()
    assert seen["nums"] == [25]
    assert seen["rough_count"] == 3
    assert seen["images"] == []


def test_run_section_reads_final_count_and_observation_cache():
    """3 段との比較 (#119) 用: 完成画像の枚数と観察キャッシュを pack の run 節で指定できる。"""
    pack = parse_pack(_data(run={"rough_count": 3, "final_count": 1, "observation_cache": True}))
    assert pack.run_options() == {"final_count": 1, "observation_cache": True, "route": "five_stage",
                                  "candidate_count": None}
    assert pack.meta()["final_count"] == 1 and pack.meta()["observation_cache"] is True


@pytest.mark.parametrize("run, message", [
    ({"final_count": 0}, "final_count"),
    ({"final_count": 4}, "final_count"),
    ({"final_count": True}, "final_count"),
    ({"observation_cache": "yes"}, "observation_cache"),
    ({"final_counts": 1}, "知らない項目"),
])
def test_invalid_run_options_are_rejected(run, message):
    with pytest.raises(ValueError, match=message):
        parse_pack(_data(run=run))


def test_final_count_is_checked_before_any_output(tmp_path):
    from src.pipeline.image_pipeline import _final_count_or_default, _run_image_pipeline

    assert _final_count_or_default(None) == 3
    assert _final_count_or_default(1) == 1
    with pytest.raises(ValueError, match="final_count"):
        _run_image_pipeline(25, "humanoid", out_dir=str(tmp_path), final_count=5)
    assert not any(tmp_path.iterdir())


def test_final_count_and_observation_cache_reach_their_stages(tmp_path, monkeypatch):
    """完成画像の枚数が Stage 5 に、観察キャッシュの置き場が Stage 2 に渡る (API は呼ばない)。"""
    from pathlib import Path

    from src.pipeline import image_pipeline
    from src.utils import find_character

    if find_character(25, "#Works_NumberTales") is None:
        pytest.skip("CreationsAI のサブモジュールが無い環境")
    seen = {}

    def fake_collect(*_args, observation_cache_dir=None, **_kwargs):
        seen["cache_dir"] = observation_cache_dir
        return {"record": find_character(25, "#Works_NumberTales"),
                "spec": {"char_name": "25", "violation_features": []},
                "references": {"urls": [], "local_paths": []}}

    rough = tmp_path / "rough.png"
    rough.write_bytes(b"x")

    def fake_final(*_args, count, **_kwargs):
        seen["count"] = count
        return {"synth": [], "canva": [], "all": []}

    monkeypatch.setattr(image_pipeline, "_screen_content", lambda *a, **k: False)
    monkeypatch.setattr(image_pipeline, "refine_prompt_dual", lambda *a, **k: {"openai": "o", "gemini": "g"})
    monkeypatch.setattr(image_pipeline, "collect_character_data", fake_collect)
    monkeypatch.setattr(image_pipeline, "add_design_reference", lambda prompts, _spec: prompts)
    monkeypatch.setattr(image_pipeline, "generate_rough_images", lambda *a, **k: {"all": [rough], "gemini": [rough]})
    monkeypatch.setattr(image_pipeline, "correct_rough_images", lambda *a, **k: {"all": [rough], "passed": [rough]})
    monkeypatch.setattr(image_pipeline, "generate_final_images", fake_final)
    out = tmp_path / "out"
    image_pipeline._run_image_pipeline(
        25, "humanoid", out_dir=str(out), scene="図書館で本を読んでいる", skip_canva=True, tripo_check=False,
        rough_count=3, final_count=1, observation_cache=True)
    assert seen["count"] == 1
    assert seen["cache_dir"] == Path(out) / "_cache" / "design_reference"
