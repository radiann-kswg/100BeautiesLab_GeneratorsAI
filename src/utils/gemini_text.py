"""Gemini Developer API client for text requests that use system instructions."""

from typing import Any

from google import genai
from google.genai import types

from src.utils import gemini_usage


class _RecordingModels:
    """``client.models`` の代わり。generate_content を、いまの実行の呼び出し記録に残す（Issue #112）。"""

    def __init__(self, models: Any, purpose: str) -> None:
        self._models = models
        self._purpose = purpose

    def generate_content(self, *, model: str, **kwargs: Any) -> Any:
        try:
            response = self._models.generate_content(model=model, **kwargs)
        except Exception as err:
            gemini_usage.record_text_call(model, self._purpose, ok=False, error=f"{type(err).__name__}: {err}")
            raise
        gemini_usage.record_text_call(model, self._purpose, ok=True, response=response)
        return response

    def __getattr__(self, name: str) -> Any:
        return getattr(self._models, name)


class _RecordingClient:
    def __init__(self, client: Any, purpose: str) -> None:
        self._client = client
        self.models = _RecordingModels(client.models, purpose)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)


def text_client(api_key: str, purpose: str = "text") -> Any:
    """テキスト用のクライアント。``purpose`` は呼び出し記録の段階欄に入る（例: prompt_refine）。"""
    # Developer instructions require v1beta even when the SDK defaults to v1.
    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(api_version="v1beta"))
    return _RecordingClient(client, purpose)
