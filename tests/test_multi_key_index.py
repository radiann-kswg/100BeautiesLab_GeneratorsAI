"""インデックスが複数キーの作品 (アンオースドロジカ #DB_PrimaryMobs) をバッジで指す回帰テスト (課金なし)。

`Logic.LogicSeries` "74x" と `Logic.Num` 181 の 2 キーで指すため、先頭の値 "74x" だけでは一意にならない。
先頭のレコード以外を "74x" で指すと、同じ "74x" を持つ最初のレコード (ノアンド) に化けていた。
"""
import json

import pytest

from src.utils import dataset

_UAL = "#Works_UnauthedLogica"


def _record(name, series, num):
    return {
        "_type": "character", "id": name, "work_key": _UAL, "db_key": "#DB_PrimaryMobs",
        "db_source": "data/Works_UnauthedLogica/DataBases/db_PrimaryMobs.json",
        "record_identity": {"work_key": _UAL, "db_key": "#DB_PrimaryMobs",
                            "index": {"Logic.LogicSeries": series, "Logic.Num": num}},
        "data": {"Logic": {"LogicSeries": series, "Num": num}},
    }


def test_multi_key_index_records_are_named_by_badge(tmp_path, monkeypatch):
    records = [_record("noand", "74x", "00"), _record("arith", "74x", 181), _record("looka", "74x", 182)]
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records), encoding="utf-8")
    badges = {"noand": "74x00", "arith": "74x181", "looka": "74x182"}
    monkeypatch.setattr(dataset, "record_badge", lambda r: badges[r["id"]])
    path = str(manifest)

    assert dataset.record_num(records[0], path) == "74x"          # 先頭は従来どおり識別子
    assert dataset.record_num(records[1], path) == "74x181"       # 以降はバッジで指す
    assert dataset.record_num(records[2], path) == "74x182"
    assert dataset.resolve_badge("74x181", _UAL, path) == "74x181"
    assert dataset.resolve_badge("74X182", _UAL, path) == "74x182"


def _automaton():
    record = _record("arith", "74x", 181)
    record["data"]["RaceType"] = "Automaton"
    return record


def test_automaton_profile_replaces_humanoid_rules():
    arith = _automaton()
    assert "人型とは限らない" in dataset.other_work_form_lock(arith)
    assert "腕は 2 本" not in dataset.other_work_form_lock(arith)
    assert dataset.body_negatives(arith) == []
    assert "耳" not in dataset.preserved_traits(arith) and "ear type" not in dataset.preserved_traits(arith, "en")
    # 宣言の無い種族・作品は従来の人型の規則のまま
    other = dict(arith, data={**arith["data"], "RaceType": "Human"})
    assert dataset.other_work_form_lock(other) == dataset._OTHER_WORK_FORM_LOCK
    assert dataset.body_negatives(other) == ["extra arms", "extra hands", "more than two arms"]
    assert "耳" in dataset.preserved_traits(other)


def test_automaton_profile_reads_single_candidate_race_type():
    """RaceType が単一候補の {"value": ...} / [{"value": ...}] でも同じ種族プロファイルを使う（GeneratorsAI #77 のレビュー）。"""
    plain = dataset.race_profile(_automaton())
    assert plain
    for value in ({"value": "Automaton"}, [{"value": "Automaton", "about_JP": "機体"}]):
        record = _automaton()
        record["data"]["RaceType"] = value
        assert dataset.race_profile(record) == plain
        assert dataset.body_negatives(record) == []
    # 候補が複数で決まらないときは LLM を呼ばず、宣言の無い種族と同じ扱い
    record = _automaton()
    record["data"]["RaceType"] = [{"value": "Automaton"}, {"value": "Human"}]
    assert dataset.race_profile(record) == {}


def test_automaton_inspection_does_not_demand_two_arms(monkeypatch):
    """種族プロファイルのある機体は、Stage 4 の検査で 2本腕・2本脚を求めない（GeneratorsAI #77 のレビュー）。"""
    from src.pipeline import db_collector

    for name in ("_build_number_print_block", "build_appearance_detail_block"):
        monkeypatch.setattr(db_collector, name, lambda record, form: "")
    monkeypatch.setattr(db_collector, "extract_color_palette", lambda record, form: [])
    spec = db_collector._build_character_spec(_automaton(), "humanoid")
    assert not any("two arms" in v or "extra limbs" in v for v in spec["violation_features"])
    assert spec["violation_features"] and "2本腕" not in spec["correction_instruction"]
    human = dict(_automaton(), data={**_automaton()["data"], "RaceType": "Human"})
    assert "more than two arms" in db_collector._build_character_spec(human, "humanoid")["violation_features"]


def test_design_brief_reaches_the_record_and_prompt_block(tmp_path, monkeypatch):
    records = [_record("noand", "74x", "00"), _automaton()]
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records), encoding="utf-8")
    monkeypatch.setattr(dataset, "record_badge", lambda r: {"noand": "74x00", "arith": "74x181"}[r["id"]])
    brief_file = tmp_path / "brief.txt"
    brief_file.write_text("頭頂に 181 と書く\n", encoding="utf-8")
    brief = dataset.load_design_brief(str(brief_file))
    assert brief == "頭頂に 181 と書く"
    with dataset.design_brief_scope({(_UAL, "74x181"): brief}):
        arith = dataset.find_character("74x181", _UAL, str(manifest))
        noand = dataset.find_character("74x", _UAL, str(manifest))
    assert arith["_design_brief"] == brief and "_design_brief" not in noand
    block = dataset.build_appearance_detail_block(arith, "humanoid")
    assert block.startswith("[作者指定の設計メモ]") and brief in block
    assert dataset.build_appearance_detail_block(noand, "humanoid") == ""
    assert "_design_brief" not in dataset.find_character("74x181", _UAL, str(manifest))   # スコープの外では付かない
    with pytest.raises(ValueError):
        dataset.load_design_brief("x" * (dataset.DESIGN_BRIEF_MAX_CHARS + 1))


def _manifest_has_57() -> bool:
    try:
        return dataset.find_character(57) is not None
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.skipif(not _manifest_has_57(),
                    reason="_creations-ai サブモジュール/manifest 未配置環境では実データ依存テストを skip")
def test_connector_passes_design_brief_to_dry_run_and_job(monkeypatch):
    # コネクタからも CLI の --design-brief と同じ設計メモを渡せる。ジョブは別スレッドで動くので、
    # その中で設計メモが有効になっていること（文そのものだけを使い、サーバーのファイルは読まない）
    pytest.importorskip("mcp")
    import asyncio
    import threading
    from types import SimpleNamespace

    from src.mcp_server import server
    from src.pipeline import image_pipeline

    brief = "テスト用の設計メモ: 胸に番号を描く"
    plan = json.loads(asyncio.run(server.numbertales_generate_character(
        server.GenerateCharacterInput(num=57, scene="窓辺で振り返る", design_brief=brief, dry_run=True))))
    base = plan["characters"][0]["base_prompt"]
    assert "[作者指定の設計メモ]" in base and brief in base
    plain = json.loads(asyncio.run(server.numbertales_generate_character(
        server.GenerateCharacterInput(num=57, scene="窓辺で振り返る", dry_run=True))))
    assert "[作者指定の設計メモ]" not in plain["characters"][0]["base_prompt"]
    with pytest.raises(ValueError):
        server.GenerateCharacterInput(num=57, design_brief="x" * (dataset.DESIGN_BRIEF_MAX_CHARS + 1))

    seen = {}

    def fake_pipeline(**kwargs):
        seen["brief"] = dataset.find_character(kwargs["num"], kwargs["work_key"]).get("_design_brief")
        return {}

    def submit(kind, params, fn, job_id=None):
        worker = threading.Thread(target=fn)
        worker.start()
        worker.join()
        return SimpleNamespace(job_id=job_id, status="done", kind=kind)

    monkeypatch.setattr(image_pipeline, "run_image_pipeline", fake_pipeline)
    monkeypatch.setattr(server, "_run_and_publish", lambda result: result)
    monkeypatch.setattr(server.MANAGER, "submit", submit)
    asyncio.run(server.numbertales_generate_character(server.GenerateCharacterInput(num=57, design_brief=brief)))
    assert seen["brief"] == brief
    assert "_design_brief" not in dataset.find_character(57)    # 呼び出しの外では付かない
