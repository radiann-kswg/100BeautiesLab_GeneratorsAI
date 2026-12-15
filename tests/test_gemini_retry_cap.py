"""Gemini 画像生成の 429 リトライ上限 (GEMINI_MAX_RETRIES) の回帰テスト。"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.gemini import generate as g


class _RateLimited(Exception):
    pass


class _Models:
    def __init__(self):
        self.calls = 0

    def generate_content(self, **kwargs):
        self.calls += 1
        raise _RateLimited("429 RESOURCE_EXHAUSTED")


class _Client:
    def __init__(self):
        self.models = _Models()


class _Types:
    class Part:
        @staticmethod
        def from_text(text):
            return text

    class Modality:
        IMAGE = "IMAGE"

    @staticmethod
    def GenerateContentConfig(**kwargs):
        return kwargs

    @staticmethod
    def ImageConfig(**kwargs):
        return kwargs


def _with_env(value, fn):
    old = os.environ.get("GEMINI_MAX_RETRIES")
    if value is None:
        os.environ.pop("GEMINI_MAX_RETRIES", None)
    else:
        os.environ["GEMINI_MAX_RETRIES"] = value
    try:
        return fn()
    finally:
        if old is None:
            os.environ.pop("GEMINI_MAX_RETRIES", None)
        else:
            os.environ["GEMINI_MAX_RETRIES"] = old


def test_max_retries_default_and_clamp():
    assert _with_env(None, g._max_retries) == 2
    assert _with_env("0", g._max_retries) == 0
    assert _with_env("99", g._max_retries) == 4
    assert _with_env("-3", g._max_retries) == 0
    assert _with_env("abc", g._max_retries) == 2


def test_content_retry_stops_at_cap(monkeypatch=None):
    orig_sleep = g.time.sleep
    g.time.sleep = lambda _s: None
    try:
        client = _Client()
        resp, err = _with_env("1", lambda: g._generate_content_with_retry(client, _Types, "m", "p", []))
        assert resp is None and err is not None
        assert client.models.calls == 2
        client = _Client()
        g._generate_content_with_retry(client, _Types, "m", "p", [], max_retries=50)
        assert client.models.calls == 5
    finally:
        g.time.sleep = orig_sleep


def test_content_generation_with_and_without_references():
    class Models:
        def __init__(self):
            self.calls = []

        def generate_content(self, **kwargs):
            self.calls.append(kwargs)
            return "response"

    client = _Client()
    client.models = Models()
    for parts in ([], ["reference"]):
        response, error = g._generate_content_with_retry(client, _Types, "image-model", "prompt", parts)
        assert response == "response" and error is None
        assert client.models.calls[-1]["contents"] == ["prompt", *parts]


if __name__ == "__main__":
    test_max_retries_default_and_clamp()
    test_content_retry_stops_at_cap()
    print("ok")
