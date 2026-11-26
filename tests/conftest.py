import pytest


@pytest.fixture(autouse=True)
def isolate_finishing_credentials(monkeypatch):
    """Keep local Canva and Tripo credentials out of pipeline tests."""
    monkeypatch.setenv("TRIPO_API_KEY", "")
    monkeypatch.setenv("CANVA_ACCESS_TOKEN", "")
