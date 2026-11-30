import pytest


@pytest.fixture(autouse=True)
def isolate_finishing_credentials(monkeypatch):
    """Keep local Canva and Tripo credentials out of pipeline tests."""
    monkeypatch.setenv("TRIPO_API_KEY", "")
    monkeypatch.setenv("CANVA_ACCESS_TOKEN", "")


@pytest.fixture(autouse=True)
def without_content_policy(monkeypatch):
    """原著作者のガイドラインの禁止事項は tests/test_content_policy.py で確かめる。

    ほかのテストは上流に宣言が無い版として流す（生成前の判定が LLM を呼ばない）。
    """
    from src.utils import content_policy

    monkeypatch.setattr(content_policy, "load", lambda: None)
