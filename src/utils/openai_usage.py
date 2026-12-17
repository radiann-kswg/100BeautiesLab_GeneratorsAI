"""OpenAI 呼び出しの記録（Issue #119。Gemini 側は src/utils/gemini_usage.py）。

3段と5段の費用を比べるには、Gemini の画像だけでなく OpenAI の文章・観察・画像の呼び出しも数える必要がある。
OpenAI の呼び出しはパイプラインのあちこちにあるので、SDK の ``create`` / ``generate`` / ``edit`` を 1 度だけ
包み、:func:`run_scope` の中の呼び出しだけを記録する。範囲の外では何もしない（数えるだけで呼び出しは変えない）。

記録はモデル名・種類（chat / responses / image_generate / image_edit）・成否・``usage`` のトークン数。
MCP サーバーはジョブをスレッドで並べて動かすので、記録は ``contextvars`` で実行ごとに分ける。
"""

from __future__ import annotations

import contextvars
import functools
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator

#: usage から拾うトークン数の項目（chat は prompt/completion、responses と画像は input/output）。
_TOKEN_FIELDS = ("prompt_tokens", "completion_tokens", "input_tokens", "output_tokens", "total_tokens")


def _tokens(usage: Any) -> dict[str, int]:
    tokens: dict[str, int] = {}
    for name in _TOKEN_FIELDS:
        value = usage.get(name) if isinstance(usage, dict) else getattr(usage, name, None)
        if isinstance(value, int) and not isinstance(value, bool):
            tokens[name] = value
    return tokens


@dataclass
class RunUsage:
    """1 回の実行の OpenAI 呼び出し。"""

    calls: list[dict] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record(self, *, kind: str, model: str, ok: bool, usage: Any = None, images: int = 0, error: str = "") -> None:
        entry: dict[str, Any] = {"kind": kind, "model": model, "ok": bool(ok)}
        if images:
            entry["images"] = images
        tokens = _tokens(usage) if usage is not None else {}
        if tokens:
            entry["usage"] = tokens
        if error:
            entry["error"] = error[:300]
        with self._lock:
            self.calls.append(entry)

    def summary(self) -> dict[str, Any]:
        with self._lock:
            calls = list(self.calls)
        totals: dict[str, int] = {}
        by_model: dict[str, dict[str, int]] = {}
        for call in calls:
            row = by_model.setdefault(f"{call['kind']}:{call['model']}", {"calls": 0, "failed": 0})
            row["calls"] += 1
            row["failed"] += 0 if call["ok"] else 1
            for name, value in (call.get("usage") or {}).items():
                totals[name] = totals.get(name, 0) + value
                row[name] = row.get(name, 0) + value
        return {
            "calls": calls,
            "totals": {
                "calls": len(calls),
                "failed": sum(1 for c in calls if not c["ok"]),
                "image_calls": sum(1 for c in calls if c["kind"].startswith("image_")),
                "text_calls": sum(1 for c in calls if not c["kind"].startswith("image_")),
                **totals,
            },
            "by_model": by_model,
        }


_CURRENT: contextvars.ContextVar[RunUsage | None] = contextvars.ContextVar("openai_run_usage", default=None)
_INSTALL_LOCK = threading.Lock()
_INSTALLED = False


def current() -> RunUsage | None:
    """いまの実行の記録。:func:`run_scope` の外では None。"""
    return _CURRENT.get()


def _wrap(method: Any, kind: str) -> Any:
    @functools.wraps(method)
    def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        usage = _CURRENT.get()
        if usage is None:
            return method(self, *args, **kwargs)
        model = str(kwargs.get("model") or "")
        try:
            response = method(self, *args, **kwargs)
        except Exception as err:
            usage.record(kind=kind, model=model, ok=False, error=type(err).__name__)
            raise
        images = len(getattr(response, "data", None) or []) if kind.startswith("image_") else 0
        usage.record(kind=kind, model=model or str(getattr(response, "model", "") or ""), ok=True,
                     usage=getattr(response, "usage", None), images=images)
        return response

    wrapper.__openai_usage_wrapped__ = True  # type: ignore[attr-defined]
    return wrapper


def install() -> bool:
    """SDK の呼び出しを 1 度だけ包む。openai が入っていなければ何もせず False。"""
    global _INSTALLED
    with _INSTALL_LOCK:
        if _INSTALLED:
            return True
        try:
            from openai.resources.chat.completions import Completions
            from openai.resources.images import Images
            from openai.resources.responses import Responses
        except ImportError:
            return False
        for owner, name, kind in ((Completions, "create", "chat"), (Responses, "create", "responses"),
                                  (Images, "generate", "image_generate"), (Images, "edit", "image_edit")):
            method = getattr(owner, name, None)
            if method is not None and not getattr(method, "__openai_usage_wrapped__", False):
                setattr(owner, name, _wrap(method, kind))
        _INSTALLED = True
        return True


@contextmanager
def run_scope() -> Iterator[RunUsage]:
    """1 回の実行を囲む。すでに囲まれていれば外側の記録をそのまま使う。"""
    outer = _CURRENT.get()
    if outer is not None:
        yield outer
        return
    install()
    usage = RunUsage()
    token = _CURRENT.set(usage)
    try:
        yield usage
    finally:
        _CURRENT.reset(token)
