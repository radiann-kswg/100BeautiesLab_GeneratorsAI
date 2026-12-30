"""公式部位画像と番号字形が生成・検査へ届くことを API 課金なしで確認する。"""
from pathlib import Path



import base64
import copy
import json
from argparse import Namespace
from types import SimpleNamespace as NS

import pytest

from src.utils.dataset import (
    IMAGE_TEXT_POLICY, _collect_appearance_detail_images, _creations_db_repo_root,
    _build_number_print_block, collect_reference_images, find_character, build_gemini_prompt,
    build_dalle_prompt, is_detail_reference,
)


def _submodule_ready() -> bool:
    """creations-db サブモジュール/manifest が揃っているか (未配置環境では skip)。"""
    try:
        return find_character(93) is not None
    except Exception:  # noqa: BLE001
        return False


pytestmark = pytest.mark.skipif(
    not _submodule_ready(),
    reason="_creations-ai サブモジュール/manifest 未配置環境では実データ依存テストを skip",
)


def test_kumi_number_mark_is_selected_for_both_forms():
    record = find_character(93)
    for form in ("corefolder", "humanoid"):
        refs = collect_reference_images(record, form)
        assert any(Path(p).name == "attr_numberMarkNTS-93.png"
                   for p in refs["local_paths"][:3])


def test_detail_binding_respects_form_real_name_and_work():
    record = copy.deepcopy(find_character(93))
    entry = record["db_record"]["AppearanceDetail"][0]
    entry["Formation"] = "humanoid"
    record["db_record"]["AppearanceDetail"] = [entry]
    record["data"]["AppearanceDetail"] = [entry]
    # 尾の部位図 (attr/tailsUnit) は AppearanceDetail の宣言とは別に、両形態へ渡す (2026-11-22)。
    assert not any(is_detail_reference(p) and "/attr/tailsunit/" not in p.replace("\\", "/").lower()
                   for p in collect_reference_images(record, "corefolder")["local_paths"])
    assert any("attr_numberMarkNTS-93.png" in p
               for p in collect_reference_images(record, "humanoid")["local_paths"])
    entry["img_PNGName"] = "attr_numberMarkNTS-999999"
    assert _collect_appearance_detail_images(record, "humanoid", str(_creations_db_repo_root())) == []
    entry["img_PNGName"] = "attr_numberMarkNTS-93"
    record["work_key"] = "#Works_Missing"
    assert _collect_appearance_detail_images(record, "humanoid", str(_creations_db_repo_root())) == []


@pytest.mark.parametrize("num", [11, 22, 28, 71, 93, 97])
def test_declared_detail_images_survive_selection(num):
    record = find_character(num)
    for form in ("corefolder", "humanoid"):
        expected = _collect_appearance_detail_images(record, form, str(_creations_db_repo_root()))
        assert expected
        refs = collect_reference_images(record, form)
        assert set(expected) <= set(refs["local_paths"])
        assert not is_detail_reference(refs["local_paths"][0]), "全体図より部位図を先頭にしない"


def test_prompts_preserve_stylized_mark_and_full_applicable_detail():
    record = find_character(93)
    for text in (build_gemini_prompt(record)["prompt"], build_dalle_prompt(record)):
        assert IMAGE_TEXT_POLICY in text
        assert "Arabic numeral '93' (stylized motif)" in text
        assert "attr_numberMarkNTS-93" in text
        assert "- Chest / NumberMark:" in text  # 平文化した部位仕様 (生 JSON の語彙トークンは送らない)
        assert "- Waist" not in text  # humanoid 限定の部位は corefolder に混ぜない
        assert "not as stylized shapes" not in text
        assert "一切描かないこと" not in text
    assert "汎用フォント" in _build_number_print_block(record, "corefolder")


def _mock_vision(monkeypatch, captured, result):
    import openai
    monkeypatch.setenv("OPENAI_API_KEY", "test-not-a-real-key")
    def create(**kwargs):
        captured.append(kwargs["messages"][-1]["content"])
        return NS(choices=[NS(message=NS(content=json.dumps(result)), finish_reason="stop")])
    monkeypatch.setattr(openai, "OpenAI", lambda **kw: NS(chat=NS(completions=NS(create=create))))


def _image_payloads(content):
    return [p["image_url"]["url"] for p in content if p["type"] == "image_url"]


def test_stage2_and_stage4_receive_actual_detail_bytes(tmp_path, monkeypatch):
    from src.pipeline import db_collector, correction_generator as cg, design_reference as dr
    record = find_character(93)
    refs = collect_reference_images(record)
    mark = next(Path(p) for p in refs["local_paths"] if is_detail_reference(p))
    expected = "data:image/png;base64," + base64.b64encode(mark.read_bytes()).decode("ascii")
    captured = []
    _mock_vision(monkeypatch, captured, {
        "observations": ["番号は固有字形"], "unknowns": [], "conflicts": [],
        "missing": ["番号の字形が原典と違う"], "violations": [],
        "composition_issues": [], "overall_ok": False,
    })
    collected = db_collector.collect_character_data(93, "corefolder", tmp_path)
    assert str(mark) in collected["spec"]["design_reference"]["sources"]
    assert expected in _image_payloads(captured[-1])
    analysis = cg._analyze_rough_with_openai(
        Path(refs["local_paths"][2]), collected["spec"], Path(refs["local_paths"][0]))
    assert not analysis["skipped"]
    assert expected in _image_payloads(captured[-1])
    assert "線幅・間隔・切れ目" in captured[-1][0]["text"]
    # ローカル画像なしの URL フォールバックも役割ラベル付きで動作する。
    url = next(u for u in refs["urls"] if is_detail_reference(u))
    dr._observe("test", {"urls": [url]})
    assert _image_payloads(captured[-1]) == [url]


@pytest.mark.parametrize("num,mode", [(93, "rough"), (93, "final"), (28, "final"), (93, "iterate")])
def test_gemini_payload_keeps_details_after_guides(tmp_path, monkeypatch, num, mode):
    from google import genai
    from src.gemini import generate as gg
    record = find_character(num)
    refs = collect_reference_images(record)
    expected = [Path(p).read_bytes() for p in refs["local_paths"] if is_detail_reference(p)]
    captured = []
    monkeypatch.setenv("GEMINI_API_KEY", "test-not-a-real-key")
    monkeypatch.setenv("GENERATORS_IMAGE_PROVIDER", "gemini")  # Gemini に送る内容を確かめる
    monkeypatch.setattr(genai, "Client", lambda **kw: object())
    monkeypatch.setattr(gg.requests, "get", lambda *a, **kw: pytest.fail("ローカルにある公式画像を再取得"))
    def generate(client, types, model, prompt, parts):
        captured.append((prompt, parts))
        return object(), None
    monkeypatch.setattr(gg, "_generate_content_with_retry", generate)
    monkeypatch.setattr(gg, "_extract_generated_image_bytes", lambda response: [expected[0]])
    guide = tmp_path / "guide.png"
    guide.write_bytes(expected[0])
    guide2 = tmp_path / "guide2.png"
    guide2.write_bytes(expected[0])
    kwargs = {"extra_ref_locals": [str(guide), str(guide2)]} if mode != "iterate" else {"iterate_from": str(guide)}
    assert gg.generate_image(num, out_dir=str(tmp_path / "out"), prompt_override="scene", **kwargs)
    prompt, parts = captured[-1]
    payloads = [p.inline_data.data for p in parts if p.inline_data]
    # 同じバイトのガイドと区別するため、公式部位図ラベルの直後の画像を検証する。
    detail_bytes = [parts[i + 1].inline_data.data for i, p in enumerate(parts)
                    if p.text and "公式部位図" in p.text]
    assert len(detail_bytes) == len(expected), "部位図をURLから二重添付しない"
    assert all(raw in detail_bytes for raw in expected)
    assert len(payloads) >= len(expected) + 2
    assert "番号印字仕様" in prompt and IMAGE_TEXT_POLICY in prompt
    assert "[DB部位別仕様]" in prompt


def test_appearance_block_keeps_shape_notes_and_counts():
    """辞書コードに添えた補足 (about_*) と本数 (value_Num) を [DB部位別仕様] から落とさない。"""
    from src.utils.dataset import build_appearance_detail_block
    record = {"data": {"AppearanceDetail": [{
        "Formation": None, "BodyPart": ["#BodyPart_Tail"], "DesignElement": "#Element_Motif",
        "Attrs": [
            {"AttrLabel": "#DesignAttr_Shape", "vdict_TailShapeType": "#TailShapeType_Mouse",
             "about_EN": "thread-like"},
            {"AttrLabel": "#DesignAttr_Count", "value_Num": 1},
        ]}]}}
    assert "- Tail / Motif: Mouse (thread-like); count: 1\n" in build_appearance_detail_block(record, "humanoid")
    assert "Fox (left ear droops)" in build_appearance_detail_block(find_character(1), "humanoid")


def test_openai_edit_receives_all_declared_details(tmp_path, monkeypatch):
    import openai
    from src.openai.generate import generate_image_dalle
    record = find_character(28)
    refs = collect_reference_images(record)
    expected = [Path(p).read_bytes() for p in refs["local_paths"] if is_detail_reference(p)]
    monkeypatch.setenv("OPENAI_API_KEY", "test-not-a-real-key")
    def edit(**kw):
        assert IMAGE_TEXT_POLICY in kw["prompt"]
        assert "[DB部位別仕様]" in kw["prompt"]
        payloads = [f.getvalue() for f in kw["image"]]
        assert all(raw in payloads for raw in expected)
        return NS(data=[NS(b64_json=base64.b64encode(expected[0]).decode("ascii"))])
    monkeypatch.setattr(openai, "OpenAI", lambda **kw: NS(images=NS(edit=edit)))
    assert generate_image_dalle(28, out_dir=str(tmp_path), model="gpt-image-1", prompt_override="fix")


def test_combined_stage_cli_passes_each_character_detail(tmp_path, monkeypatch):
    from src.pipeline import stage_cli
    chars = {}
    for num in (57, 93):
        record = find_character(num)
        refs = collect_reference_images(record)
        chars[str(num)] = {"record": record, "best": [refs["local_paths"][0]],
                           "spec": {"detail_reference_paths": [p for p in refs["local_paths"]
                                                                if is_detail_reference(p)]}}
    state = {"mode": "combined", "nums": [57, 93], "form": "corefolder",
             "work_key": "#Works_NumberTales", "chars": chars, "stages_done": []}
    (tmp_path / "pipeline_state.json").write_text(json.dumps(state), encoding="utf-8")
    captured = {}
    def compose(*args, **kwargs):
        captured.update(kwargs)
        return []
    monkeypatch.setattr(stage_cli, "_compose_multi_char", compose)
    stage_cli.cmd_stage5(Namespace(run_dir=str(tmp_path), count=1))
    assert {Path(p).name for p in captured["detail_refs"]} == {
        "attr_numberMarkNTS-57.png", "attr_numberMarkNTS-93.png",
        "attr_tailsUnitNTS-57.png", "attr_tailsUnitNTS-93.png"}
    assert "attr_numberMarkNTS-93" in captured["composition_prompt"]


def test_lilith_number_motifs_are_not_restricted_to_one_location():
    text = _build_number_print_block(find_character(666), "corefolder")
    assert "halo, brooch, and wings" in text
    assert "1 か所" not in text
    assert "指定された複数部位や回転配置を保持" in text


def test_appearance_details_spell_out_the_characters_own_side():
    # 「Left」だけでは画面の左と読まれ、25 の番号が 3 回とも本人の右胸に描かれた（2026-12-02 の合同）
    from src.utils.dataset import LATERALITY_RULE, build_appearance_detail_block
    block = build_appearance_detail_block(find_character(25), "corefolder")
    assert LATERALITY_RULE in block and "本人の左側は画面の右側" in block
    assert "- Chest / character's Left / NumberMark:" in block


def _edit_run(tmp_path, monkeypatch, refs, **kwargs):
    import openai
    from src.openai import generate as og
    monkeypatch.setenv("OPENAI_API_KEY", "test-not-a-real-key")
    monkeypatch.setattr(og, "collect_reference_images", lambda *a, **kw: {"urls": [], "local_paths": list(refs)})
    calls = []

    def edit(**kw):
        calls.append(kw)
        return NS(data=[NS(b64_json=base64.b64encode(Path(refs[0]).read_bytes()).decode("ascii"))])
    monkeypatch.setattr(openai, "OpenAI", lambda **kw: NS(images=NS(edit=edit)))
    result = og.generate_image_dalle(28, out_dir=str(tmp_path / "out"), model="gpt-image-2.6-sunburst",
                                     prompt_override="fix", **kwargs)
    meta = json.loads(next((tmp_path / "out").rglob("run_meta.json")).read_text(encoding="utf-8"))
    return result, calls, meta


def test_openai_edit_numbers_images_as_actually_attached(tmp_path, monkeypatch):
    refs = collect_reference_images(find_character(28))["local_paths"]
    rough = tmp_path / "rough.png"
    rough.write_bytes(Path(refs[0]).read_bytes())
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"not an image")
    result, (call,), meta = _edit_run(tmp_path, monkeypatch, [refs[0], str(broken), *refs[1:]],
                                      iterate_from=str(rough))
    attached = meta["attached_references"]
    images = call["image"]
    assert result and len(images) == len(attached)
    assert "Image 1: EDIT TARGET" in call["prompt"] and call["prompt"].count("EDIT TARGET") == 1
    assert "Image 2: official character design" in call["prompt"]
    for number, (image, item) in enumerate(zip(images, attached), start=1):
        assert Path(image.name).stem == Path(item["path"]).stem      # 壊れ画像で番号がずれない
        assert f"Image {number}: {item['role']}" in call["prompt"]
        if "/attr/numberMark/" in item["path"].replace("\\", "/"):
            assert "number mark" in item["role"]
    assert str(broken) not in [item["path"] for item in attached]
    logged = next((tmp_path / "out").rglob("prompt.txt")).read_text(encoding="utf-8")
    assert "Image 1: EDIT TARGET" in logged


@pytest.mark.parametrize("broken", [b"not an image", b"\x89PNG\r\n\x1a\n"])
def test_openai_edit_never_edits_an_official_image_when_the_rough_is_broken(tmp_path, monkeypatch, broken):
    refs = collect_reference_images(find_character(28))["local_paths"]
    rough = tmp_path / "rough.png"
    rough.write_bytes(broken)
    result, calls, meta = _edit_run(tmp_path, monkeypatch, refs, iterate_from=str(rough))
    assert result is None and calls == [] and meta["status"] == "failed"


def test_openai_edit_fails_when_the_resolved_rough_disappears(tmp_path, monkeypatch):
    from src.openai import generate as og

    refs = collect_reference_images(find_character(28))["local_paths"]
    rough = tmp_path / "disappeared.png"
    monkeypatch.setattr(og, "resolve_iterate_source", lambda _: (rough, tmp_path))
    result, calls, meta = _edit_run(tmp_path, monkeypatch, refs, iterate_from=str(rough))
    assert result is None and calls == [] and meta["status"] == "failed"


def test_openai_edit_caps_actual_attachments_and_replaces_unreadable_candidates(tmp_path, monkeypatch):
    from PIL import Image

    detail_dir = tmp_path / "attr" / "numberMark"
    detail_dir.mkdir(parents=True)
    broken = detail_dir / "broken.png"
    broken.write_bytes(b"not an image")
    references = []
    for index in range(17):
        path = detail_dir / f"part-{index}.png"
        Image.new("RGB", (8, 8)).save(path)
        references.append(str(path))
    result, (call,), meta = _edit_run(tmp_path, monkeypatch, [references[0], str(broken), *references[1:]])
    assert result and len(call["image"]) == 16
    assert [item["path"] for item in meta["attached_references"]] == references[:16]


def test_openai_edit_respects_the_shared_pipeline_limit(tmp_path, monkeypatch):
    from src.utils import gemini_usage

    refs = collect_reference_images(find_character(28))["local_paths"]
    monkeypatch.setenv("GEMINI_MAX_IMAGE_CALLS_PER_RUN", "1")
    with gemini_usage.run_scope() as usage:
        assert usage.reserve_image_call()
        result, calls, meta = _edit_run(tmp_path, monkeypatch, refs)
    assert result is None and calls == []
    assert meta["results"][0]["status"] == "skipped_limit"


def test_edit_reference_roles():
    from src.openai.generate import _edit_reference_role
    assert "from behind" in _edit_reference_role("x/attr/tailsUnit/a.png")
    assert "number mark" in _edit_reference_role("x/attr/numberMark/a.png")
    assert "design part" in _edit_reference_role("x/attr/emblem/a.png")
