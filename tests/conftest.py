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


@pytest.fixture(autouse=True)
def without_style_vision(monkeypatch):
    """清書の前の作風の採点（final_generator.style_gate）で API を呼ばない。採点できない扱いで、ラフは色付きのまま渡る。"""
    from src.pipeline import final_generator

    def refuse(prompt, images):
        raise RuntimeError("tests do not call the style vision")

    monkeypatch.setattr(final_generator, "_style_vision", refuse)


@pytest.fixture(autouse=True)
def without_rough_counting(monkeypatch):
    """Stage 4 の数え上げ（correction_generator.measure）で API を呼ばない。番号も尾も見つからない絵として流す。"""
    from src.pipeline import correction_generator

    monkeypatch.setattr(correction_generator, "measure",
                        lambda *_, **_kw: {"tail_tips": [], "numbers": [], "figure_count": 1})
