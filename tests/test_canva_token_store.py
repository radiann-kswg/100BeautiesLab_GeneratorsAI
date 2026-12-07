"""Canva のトークンを Secret Manager から読み書きする（src/canva/token_store.py）。"""

from types import SimpleNamespace

import pytest

from src.canva import token_store


class FakeClient:
    def __init__(self, values=None, fail=False):
        self.values, self.fail, self.added, self.destroyed = dict(values or {}), fail, [], []

    def access_secret_version(self, request):
        if self.fail:
            raise PermissionError("denied")
        name = request["name"].split("/secrets/")[1].split("/")[0]
        return SimpleNamespace(payload=SimpleNamespace(data=self.values[name].encode("utf-8")))

    def add_secret_version(self, request):
        self.added.append(request["parent"].rsplit("/", 1)[1])
        return SimpleNamespace(name=f"{request['parent']}/versions/5")

    def destroy_secret_version(self, request):
        self.destroyed.append(request["name"])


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


def test_store_saves_the_refresh_token_first_and_destroys_the_previous_version():
    client = FakeClient()
    assert token_store.store({"CANVA_ACCESS_TOKEN": "a", "CANVA_REFRESH_TOKEN": "r"},
                             client_factory=lambda: client) == ""
    assert client.added == ["CANVA_REFRESH_TOKEN", "CANVA_ACCESS_TOKEN"]
    assert client.destroyed == ["projects/proj/secrets/CANVA_REFRESH_TOKEN/versions/4",
                                "projects/proj/secrets/CANVA_ACCESS_TOKEN/versions/4"]


def test_store_reports_why_it_could_not_save():
    def broken():
        raise PermissionError("denied")
    assert token_store.store({"CANVA_ACCESS_TOKEN": "a"}, client_factory=broken) == "PermissionError"
