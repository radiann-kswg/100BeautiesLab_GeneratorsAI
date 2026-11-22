"""100 を超える番号 (333 番機など SemiPrimary) をコネクタが受け付けることの回帰テスト (課金なし)。"""
from __future__ import annotations

import pytest

from src.utils import dataset


def test_connector_accepts_numbers_over_100():
    pytest.importorskip("mcp")
    from src.mcp_server import server

    assert server.GenerateCharacterInput(num=333).num == 333
    assert server.GenerateCharacterInput(num="333").num == 333
    assert server.GenerateJointInput(nums=[57, "333"]).nums == [57, 333]
    assert server.IterateInput(num=333, iterate_from="output/run", revisions="表情を笑顔に").num == 333


@pytest.mark.parametrize("bad", [0, -1])
def test_connector_rejects_numbers_below_one(bad):
    pytest.importorskip("mcp")
    from pydantic import ValidationError
    from src.mcp_server import server

    with pytest.raises(ValidationError):
        server.GenerateCharacterInput(num=bad)
    with pytest.raises(ValidationError):
        server.GenerateJointInput(nums=[57, bad])
    with pytest.raises(ValidationError):
        server.IterateInput(num=bad, iterate_from="output/run", revisions="表情を笑顔に")


def test_api_fallback_escapes_non_ascii_ids(monkeypatch):
    """名前など ASCII 以外の値でも、URL の組み立てで落ちずに問い合わせへ進む。"""
    seen: list[str] = []

    def fake_urlopen(req, timeout=10):  # noqa: ARG001
        url = req.full_url
        url.encode("ascii")  # エスケープされていなければここで落ちる
        seen.append(url)
        raise OSError("offline")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    assert dataset._fetch_record_via_api(num="333(トリニティア)", work_key="#Works_NumberTales") is None
    assert seen and "/records/333%28%E3%83%88" in seen[0]
