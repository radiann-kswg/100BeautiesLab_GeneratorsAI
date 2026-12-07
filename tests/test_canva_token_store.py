"""Canva のトークンを Secret Manager から読む（src/canva/token_store.py）。"""

from types import SimpleNamespace

import pytest

from src.canva import token_store


class FakeClient:
    def __init__(self, values=None, fail=False):
        self.values, self.fail = dict(values or {}), fail

    def access_secret_version(self, request):
        if self.fail:
            raise PermissionError("denied")
        name = request["name"].split("/secrets/")[1].split("/")[0]
        return SimpleNamespace(payload=SimpleNamespace(data=self.values[name].encode("utf-8")))



@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    token_store._cache.clear()
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "proj")
    monkeypatch.delenv("CANVA_TOKEN_SOURCE", raising=False)
    yield
    token_store._cache.clear()


def test_outside_cloud_run_the_env_value_is_used(monkeypatch):
    monkeypatch.delenv("K_SERVICE", raising=False)
    monkeypatch.setenv("CANVA_ACCESS_TOKEN", "from-env")
    assert token_store.access_token(client_factory=lambda: pytest.fail("Secret Manager を読まない")) == "from-env"


def test_on_cloud_run_the_latest_secret_wins_over_the_startup_env(monkeypatch):
    # 環境変数はインスタンス起動時の値。定期更新のあとは Secret Manager の最新版が正しい
    monkeypatch.setenv("K_SERVICE", "generators-ai")
    monkeypatch.setenv("CANVA_ACCESS_TOKEN", "stale")
    client = FakeClient({"CANVA_ACCESS_TOKEN": "fresh"})
    assert token_store.access_token(client_factory=lambda: client) == "fresh"


def test_the_secret_is_cached_briefly_and_fresh_rereads(monkeypatch):
    monkeypatch.setenv("K_SERVICE", "generators-ai")
    client = FakeClient({"CANVA_REFRESH_TOKEN": "one"})
    now = [0.0]
    read = lambda **kw: token_store.secret("CANVA_REFRESH_TOKEN", client_factory=lambda: client,
                                           clock=lambda: now[0], **kw)
    assert read() == "one"
    client.values["CANVA_REFRESH_TOKEN"] = "two"
    assert read() == "one"
    assert read(fresh=True) == "two"
    client.values["CANVA_REFRESH_TOKEN"] = "three"
    now[0] = token_store.CACHE_SECONDS + 1
    assert read() == "three"


def test_an_unreadable_secret_falls_back_to_the_env(monkeypatch):
    monkeypatch.setenv("K_SERVICE", "generators-ai")
    monkeypatch.setenv("CANVA_ACCESS_TOKEN", "from-env")
    assert token_store.access_token(client_factory=lambda: FakeClient(fail=True)) == "from-env"
    # 読み直しの確認（strict）では環境変数に戻らない。戻ると、失効した値で「読み直せた」と答えてしまう
    assert token_store.access_token(fresh=True, strict=True, client_factory=lambda: FakeClient(fail=True)) == ""


def test_reload_tool_never_calls_canva(monkeypatch):
    """MCP の読み直しは更新用トークンを使わない（使うと Actions の鎖が切れる）。"""
    from src.tools import refresh_canva_token as tool

    monkeypatch.setattr(tool.urllib.request, "urlopen", lambda *a, **k: pytest.fail("Canva を呼びました"))
    monkeypatch.delenv("K_SERVICE", raising=False)
    with pytest.raises(EnvironmentError, match="Refresh Canva token"):
        tool.reload_token()
    monkeypatch.setenv("K_SERVICE", "generators-ai")
    monkeypatch.setattr(token_store, "secret", lambda name, fresh=False, strict=False: "latest" if fresh and strict else "")
    result = tool.reload_token()
    assert result["status"] == "ok" and "latest" not in str(result)
    monkeypatch.setattr(token_store, "secret", lambda name, fresh=False, strict=False: "")
    with pytest.raises(RuntimeError, match="読めませんでした"):
        tool.reload_token()


def test_cli_has_no_refresh_token_mode(monkeypatch, capsys):
    from src.tools import refresh_canva_token as tool

    monkeypatch.setattr("sys.argv", ["refresh_canva_token", "--use-refresh-token"])
    with pytest.raises(SystemExit) as exit_:
        tool.main()
    assert exit_.value.code == 2
