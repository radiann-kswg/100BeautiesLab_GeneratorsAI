"""Gemini Developer API client for text requests that use system instructions."""

from google import genai
from google.genai import types


def text_client(api_key: str) -> genai.Client:
    # Developer instructions require v1beta even when the SDK defaults to v1.
    return genai.Client(api_key=api_key, http_options=types.HttpOptions(api_version="v1beta"))
