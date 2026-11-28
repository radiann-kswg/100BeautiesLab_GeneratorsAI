"""--badge 引数: DB の Num_Badge からレコードを解決できることの回帰テスト (課金なし)。"""
from src.utils.dataset import find_character, get_characters, resolve_badge

_WORK = "#Works_NumberTales"


def _manifest_ready() -> bool:
    """manifest.jsonl (submodule 前提) が読めるか (未配置環境では skip)。"""
    try:
        return bool(get_characters())
    except Exception:  # noqa: BLE001
        return False


def test_resolve_badge_maps_to_record_num():
    assert resolve_badge(57) == 57
    assert resolve_badge("57") == 57
    if not _manifest_ready():
        return
    assert resolve_badge("2B") == "2-alt"       # バイナ (Num:"2-alt", Num_Badge:"2B")
    assert resolve_badge("2b") == "2-alt"       # 大文字小文字は区別しない
    assert resolve_badge("67B") == "67-old"
    assert resolve_badge("2-alt") == "2-alt"    # 旧来の特殊 ID はそのまま通す
    assert resolve_badge("バイナ") == "バイナ"   # 名前解決は image_pipeline 側の責務


def test_zero_badges_point_to_three_different_characters():
    """バッジは文字列の完全一致で引く (ShapeChangerAI と同じ)。以前は 0 / 00 / 000 がどれも 000 (チトセ) になった。"""
    if not _manifest_ready():
        return
    from src.pipeline.image_pipeline import _resolve_num_arg
    from src.utils.dataset import resolve_target

    for badge, db in (("0", "#DB_PrimaryHuman"), ("00", "#DB_PrimaryHuman"), ("000", "#DB_Primary")):
        for given in (badge, f"NTS-{badge}", _resolve_num_arg(badge)):
            num, _form, work = resolve_target(given)
            found = find_character(num, work)
            assert num == badge and found["db_key"] == db and found["data"]["Num"] == badge, (given, num)
    assert find_character(0, _WORK)["data"]["Num"] == "0"      # 数値の 0 は "0" (零 零)。"000" とは別
    assert resolve_badge("057") == 57 and find_character("057", _WORK)["data"]["Num"] == 57   # ゼロ埋めの番号は従来どおり


def test_every_record_is_reachable_by_its_badge():
    if not _manifest_ready():
        return
    for rec in get_characters():
        if rec.get("work_key") != _WORK:
            continue
        badge = rec["data"].get("Num_Badge")
        assert badge, rec["data"].get("Num")
        found = find_character(badge, _WORK)
        assert found is not None and str(found["data"]["Num"]) == str(rec["data"]["Num"]), badge


def test_find_character_badge_does_not_collide_with_plain_num():
    if not _manifest_ready():
        return
    assert find_character(2, _WORK)["data"]["Num"] == 2          # ツグ
    assert find_character("2B", _WORK)["data"]["Num"] == "2-alt"  # バイナ
