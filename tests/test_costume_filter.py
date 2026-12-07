"""課金なし: 別衣装の記述を生成に混ぜず、AI に渡さない衣装と画像を外す。"""
import json

from src.utils import dataset


def costume_record():
    def entry(costume, text, element="#Element_CostumeItem"):
        return {"Formation": "humanoid", "Costume": costume, "DesignElement": element,
                "Attrs": [{"AttrLabel": "#DesignAttr_Overview", "value_EN": text},
                          {"AttrLabel": "#DesignAttr_Color", "value_EN": "dark"}]}
    tags = ["pink vest (usual outfit)", "red uniform (idol outfit)", "On both shoulders (idol outfit), dark",
            "long ponytail"]
    return {
        "work_key": "#Works_NumberTales",
        "data": {"Num": 61, "AppearanceDetail": [
            entry("usual", "pink vest (usual outfit)"),
            entry("idol", "red uniform (idol outfit)"),
            entry("idol", "On both shoulders (idol outfit)", "#Element_NumberMark"),
            entry(None, "long ponytail"),
        ]},
        "ai_hints": {
            "common": {"identity_tags": list(tags),
                       "immutable_traits": ["number '61' marking: On both shoulders (idol outfit), dark"]},
            "forms": {"humanoid": {"ai_tags": list(tags), "prompt_export": ", ".join(tags)}},
        },
        "images": {"corefolder": ["a/emstk_corefolderNTS-61-1.png", "a/emstk_corefolderNTS-61-idol1.png"],
                   "design_alt": [{"path": "a/chr-dsgn-alt_wipNTS-61-idol.png", "form": None}]},
        "preferred_reference_images": {"common": {"concept": "a/cnsp_imgNTS-61.png",
                                                  "design_sheet": "a/chr-dsgn-alt_wipNTS-61-idol.png"}},
    }


def test_other_costumes_are_dropped_from_details_and_hints():
    record = costume_record()
    result = dataset.drop_costumes(record, lambda costume: costume != "usual")

    assert [e["Costume"] for e in result["data"]["AppearanceDetail"]] == ["usual", None]
    hints = result["ai_hints"]
    assert hints["common"]["identity_tags"] == ["pink vest (usual outfit)", "long ponytail"]
    assert hints["common"]["immutable_traits"] == []
    assert hints["forms"]["humanoid"]["ai_tags"] == ["pink vest (usual outfit)", "long ponytail"]
    # つないだ文は空にして、generation_ai_hints() に ai_tags から組み直させる
    assert hints["forms"]["humanoid"]["prompt_export"] == ""
    assert "idol" not in dataset.generation_ai_hints(result)["forms"]["humanoid"]["prompt_export"]
    # 元のレコードは変えない。残す項目と共通の文面（"dark"）では照合しない
    assert len(record["data"]["AppearanceDetail"]) == 4
    assert "red uniform (idol outfit)" in record["ai_hints"]["common"]["identity_tags"]


def test_record_without_costume_tags_is_returned_as_is():
    record = {"data": {"AppearanceDetail": [{"Formation": "humanoid", "Attrs": []}]}}
    assert dataset.drop_costumes(record, lambda costume: True) is record


def test_rights_excluded_costume_and_images_are_stripped_on_load():
    record = costume_record()
    result = dataset._strip_ai_excluded(record, "chr-dsgn-alt_wipNTS-61-idol emstk_corefolderNTS-61-idol1")

    assert [e["Costume"] for e in result["data"]["AppearanceDetail"]] == ["usual", None]
    assert result["images"] == {"corefolder": ["a/emstk_corefolderNTS-61-1.png"], "design_alt": []}
    assert result["preferred_reference_images"] == {"common": {"concept": "a/cnsp_imgNTS-61.png"}}
    # ほかの作品の同名の衣装は、権利上の除外の対象にしない
    other = dataset._strip_ai_excluded(dict(record, work_key="#Works_Other"))
    assert len(other["data"]["AppearanceDetail"]) == 4


def test_excluded_image_is_recognised_in_any_spelling():
    assert dataset.is_ai_excluded_image("data/x/corefolder/61/emstk_corefolderNTS-61-idol2.png")
    assert dataset.is_ai_excluded_image("catalog\\chr-dsgn-alt_wipNTS-61-idol")
    assert not dataset.is_ai_excluded_image("data/x/corefolder/61/emstk_corefolderNTS-61-1.png")
    assert not dataset.is_ai_excluded_image(None)


def test_commissioned_artwork_is_never_a_reference():
    # 他の作家への依頼絵（db_type.json の commissioned_PNGPath は AI_Optout: true）は、総当たりの収集でも外す
    base = "data/Works_NumberTales/Images/DB_Primary"
    assert dataset.is_ai_excluded_image(f"{base}/commissioned/NTS-61_skeb-NEO_lapis_-43.png")
    assert dataset.is_ai_excluded_image(f"C:\\db\\{base}\\commissioned\\NTS-24_skeb-minikitty-12_1.png")
    assert dataset.is_ai_excluded_image(f"https://database.example/{base}/commissioned/NTS-57_skeb-surume_aburi-12.png")
    # ファイル名に同じ語を含むだけのものは外さない
    assert not dataset.is_ai_excluded_image(f"{base}/concept/cnsp_imgNTS-61-commissioned.png")
    assert not dataset.is_ai_excluded_image(f"{base}/concept/cnsp_imgNTS-61.png")


def test_forced_local_scan_skips_commissioned_artwork():
    from pathlib import Path
    root = Path(dataset.__file__).resolve().parents[2] / "_creations-ai" / "creations-db"
    if not (root / "data/Works_NumberTales/Images/DB_Primary/commissioned").is_dir():
        import pytest
        pytest.skip("creations-db サブモジュールが無い")
    record = {"work_key": "#Works_NumberTales", "data": {"Num": 61, "Index": "61"}}
    found = dataset._collect_forced_local_images(record, "humanoid", str(root))
    refs = dataset.collect_reference_images(dataset.find_character(61), form="humanoid")
    assert not any("/commissioned/" in p.replace("\\", "/") for p in found + refs["local_paths"] + refs["urls"])


def test_ai_generated_images_are_never_used_as_references(monkeypatch):
    """上流が ai_generation の印を付けた画像（AI 生成物）は、参照画像の候補から外す（CreationsDB #98）。"""
    record = {
        "work_key": "#Works_UnauthedLogica",
        "images": {"design_alt": [
            {"path": "data/Works_UnauthedLogica/Images/DB_PrimaryMobs/designAlt/rough_gpt.png", "ai_generation": True},
            {"path": "data/Works_UnauthedLogica/Images/DB_PrimaryMobs/designAlt/official.png"},
        ]},
    }
    line = '{"images": {"design_alt": [{"path": "rough_gpt.png", "ai_generation": true}]}}'
    result = dataset._strip_ai_excluded(record, line)
    assert [e["path"].rsplit("/", 1)[-1] for e in result["images"]["design_alt"]] == ["official.png"]
    assert len(record["images"]["design_alt"]) == 2          # 元のレコードは変えない

    # 画像の項目でも、image-index.json の印でも判定する。印が無いものは AI 生成物として扱わない
    monkeypatch.setattr(dataset, "_image_meta",
                        lambda path: {"ai_generation": True} if "rough" in path else {})
    assert dataset.is_ai_generated_image({"path": "x/official.png", "ai_generation": True})
    assert dataset.is_ai_generated_image("data/x/designAlt/rough_gemini.png")
    assert not dataset.is_ai_generated_image("data/x/designAlt/official.png")
    assert not dataset.is_ai_generated_image({"path": "data/x/designAlt/official.png", "ai_generation": False})
    assert not dataset.is_ai_generated_image(None)


def test_hint_references_to_an_image_flagged_only_on_its_item_are_dropped():
    """画像の項目だけに印があっても、同じ画像を指す ai_hints の参照 URL を残さない（GeneratorsAI #77 のレビュー）。"""
    rough = "data/Works_UnauthedLogica/Images/DB_PrimaryMobs/designAlt/rough_gpt.png"
    record = {
        "work_key": "#Works_UnauthedLogica",
        "images": {"design_alt": [{"path": rough, "ai_generation": True}]},
        "preferred_reference_images": {"common": {"design_sheet": rough, "main": "data/x/concept/official.png"}},
        "ai_hints": {"common": {"reference_images": {
            "rough": "https://database.example/" + rough, "official": "https://database.example/data/x/concept/official.png",
        }}},
    }
    result = dataset._strip_ai_excluded(record, '"ai_generation": true')
    assert result["images"]["design_alt"] == []
    assert result["preferred_reference_images"]["common"] == {"main": "data/x/concept/official.png"}
    assert list(result["ai_hints"]["common"]["reference_images"]) == ["official"]


def test_index_flags_are_read_for_urls_with_a_query_string(tmp_path, monkeypatch):
    """公開 URL にクエリ (?v=1 など) が付いていても、索引の AI 生成の印で外す（GeneratorsAI #77 のレビュー）。"""
    rel = "data/Works_UnauthedLogica/Images/DB_PrimaryMobs/designAlt/74x181/rough.png"
    index = tmp_path / "image-index.json"
    index.write_text(json.dumps({"works": {"#Works_UnauthedLogica": {"images": [
        {"path": rel, "ai_generation": True},
        {"path": rel.replace("rough", "official")},
    ]}}}), encoding="utf-8")
    monkeypatch.setenv("IMAGE_INDEX_PATH", str(index))
    dataset._image_index_meta.cache_clear()
    try:
        url = "https://database.numbertales-radiann.net/" + rel
        assert dataset._image_meta(url + "?v=1") == {"path": rel, "ai_generation": True}
        assert dataset.is_ai_generated_image(url + "?v=1")
        assert dataset.is_ai_generated_image({"path": url + "?v=2#top"})
        assert not dataset.is_ai_generated_image(url.replace("rough", "official") + "?v=1")
        assert dataset.is_ai_excluded_image(
            "https://database.example/data/x/emstk_corefolderNTS-61-idol2.png?v=3")
        # フラグメントだけ・クエリとフラグメントの両方が付いた URL も同じ画像として扱う
        assert dataset._image_meta(url + "#top") == {"path": rel, "ai_generation": True}
        assert dataset._image_rel(url + "?v=1#top") == rel
        assert dataset.is_ai_excluded_image("https://database.example/data/x/emstk_corefolderNTS-61-idol2.png#a")
        assert dataset._flagged_by_record({"_ai_generated_images": [rel]}, url + "#top")
        # ローカルのパスの # はファイル名の一部として残す
        assert dataset._bare_image_path("data/x/a#1.png") == "data/x/a#1.png"
    finally:
        dataset._image_index_meta.cache_clear()


def test_images_flagged_only_on_their_item_stay_out_after_the_item_is_removed(tmp_path, monkeypatch):
    """項目だけに印がある画像は、項目を外したあとも再走査や部位図から戻さない（GeneratorsAI #77 のレビュー）。"""
    base = tmp_path / "cdb"
    rel_rough = "data/Works_UnauthedLogica/Images/DB_PrimaryMobs/designAlt/74x181/rough.png"
    rel_official = "data/Works_UnauthedLogica/Images/DB_PrimaryMobs/designAlt/74x181/official.png"
    for rel in (rel_rough, rel_official):
        (base / rel).parent.mkdir(parents=True, exist_ok=True)
        (base / rel).write_bytes(b"x")
    record = {
        "work_key": "#Works_UnauthedLogica",
        "data": {"Num": 181},
        "images": {"design_alt": [{"path": rel_rough, "characters": [181], "ai_generation": True},
                                  {"path": rel_official, "characters": [181]}]},
    }
    stripped = dataset._strip_ai_excluded(record, '"ai_generation": true')
    assert [e["path"] for e in stripped["images"]["design_alt"]] == [rel_official]
    assert stripped["_ai_generated_images"] == [rel_rough]
    assert "_ai_generated_images" not in record                # 元のレコードは変えない

    # 索引には印が無い（項目だけの印）。総当たりの再走査と部位図の照合が同じ画像を拾っても戻さない
    monkeypatch.setattr(dataset, "_image_meta", lambda path: {})
    rough_abs = str(base / rel_rough)
    monkeypatch.setattr(dataset, "_collect_forced_local_images", lambda *a, **k: [rough_abs])
    monkeypatch.setattr(dataset, "_collect_appearance_detail_images", lambda *a, **k: [rough_abs])
    refs = dataset.collect_reference_images(stripped, "humanoid", str(base))
    names = [p.replace("\\", "/").rsplit("/", 1)[-1] for p in refs["local_paths"]]
    assert "official.png" in names
    assert "rough.png" not in names
    assert not dataset._flagged_by_record(stripped, rel_official)
    assert dataset._flagged_by_record(stripped, "https://database.example/" + rel_rough + "?v=1")


def test_arts_and_work_common_references_skip_images_flagged_in_the_index(tmp_path, monkeypatch):
    """索引だけに印がある画像も、arts / design_alt と作品共通の参照から外す（GeneratorsAI #77 のレビュー）。"""
    base = tmp_path / "cdb"
    rel_rough = "data/Works_UnauthedLogica/Images/DB_PrimaryMobs/designAlt/74x181/rough.png"
    rel_official = "data/Works_UnauthedLogica/Images/DB_PrimaryMobs/designAlt/74x181/official.png"
    rel_common = "data/References/Images/Ref_Glossary/concept-figure/rough_common.png"
    for rel in (rel_rough, rel_official, rel_common):
        (base / rel).parent.mkdir(parents=True, exist_ok=True)
        (base / rel).write_bytes(b"x")
    monkeypatch.setattr(dataset, "_image_meta", lambda path: {"ai_generation": True} if "rough" in path else {})
    record = {
        "work_key": "#Works_UnauthedLogica",
        "data": {"Num": 181},
        "images": {"design_alt": [{"path": rel_rough, "characters": [181]},
                                  {"path": rel_official, "characters": [181]}]},
        "ai_hints": {"work_common": {"reference_images": {"humanoid_reference": [rel_common]}}},
    }
    refs = dataset.collect_reference_images(record, "humanoid", str(base))
    names = [p.replace("\\", "/").rsplit("/", 1)[-1] for p in refs["local_paths"]]
    assert "official.png" in names
    assert "rough.png" not in names and "rough_common.png" not in names
