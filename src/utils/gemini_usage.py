"""Gemini 呼び出しの記録と、1 回の実行あたりの画像呼び出しの上限（Issue #112 の PR A）。

1 回の実行（パイプライン 1 本、または単独の ``generate_image`` 1 回）を :func:`run_scope` で囲むと、
その中の Gemini 呼び出しを 1 件ずつ記録する。項目はモデル名・段階・成否・``usage_metadata`` のトークン数。
:func:`summary` は記録と集計を返し、パイプラインは ``pipeline_summary.json`` の ``gemini_usage`` に、
``generate_image`` は自分の ``run_meta.json`` の ``gemini_usage`` に書く。

Gemini と OpenAI の画像生成は、共通の枠 ``GEMINI_MAX_IMAGE_CALLS_PER_RUN`` で数える（未設定・0 は上限なし）。
数えるのは課金される呼び出しだけで、429 の再試行は数えない（1 枚につき 1 回だけ枠を取る）。
上限に達したあとの画像は呼ばずに省き、省いた枚数を記録する。

MCP サーバーはジョブをスレッドで並べて動かすので、記録は ``contextvars`` で実行ごとに分ける。
"""

from __future__ import annotations

import contextvars
import os
import threading
import functools
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, TypeVar

_F = TypeVar("_F", bound=Callable[..., Any])

#: usage_metadata から拾うトークン数の項目（SDK の GenerateContentResponseUsageMetadata）。
_TOKEN_FIELDS = (
    "prompt_token_count",
    "candidates_token_count",
    "thoughts_token_count",
    "cached_content_token_count",
    "total_token_count",
)


def max_image_calls() -> int:
    """環境変数 GEMINI_MAX_IMAGE_CALLS_PER_RUN を返す。未設定・0・負・数値以外は 0（上限なし）。"""
    raw = os.environ.get("GEMINI_MAX_IMAGE_CALLS_PER_RUN", "").strip()
    try:
        return max(0, int(raw)) if raw else 0
    except ValueError:
        return 0


def _tokens(usage_metadata: Any) -> dict[str, int]:
    if usage_metadata is None:
        return {}
    tokens: dict[str, int] = {}
    for name in _TOKEN_FIELDS:
        value = getattr(usage_metadata, name, None)
        if value is None and isinstance(usage_metadata, dict):
            value = usage_metadata.get(name)
        if isinstance(value, int) and not isinstance(value, bool):
            tokens[name] = value
    return tokens


@dataclass
class RunUsage:
    """1 回の実行の Gemini 呼び出し。"""

    image_call_limit: int = 0
    calls: list[dict] = field(default_factory=list)
    image_calls: int = 0
    skipped_images: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def reserve_image_call(self) -> bool:
        """送り先にかかわらず画像の枠を 1 回分取る。上限なら省いた枚数を数えて False を返す。"""
        with self._lock:
            if self.image_call_limit and self.image_calls >= self.image_call_limit:
                self.skipped_images += 1
                return False
            self.image_calls += 1
            return True

    def image_budget_exhausted(self) -> bool:
        """枠を消費せず、画像の共通上限に達したか確認する。"""
        with self._lock:
            return bool(self.image_call_limit and self.image_calls >= self.image_call_limit)

    def record(self, *, kind: str, model: str, stage: str, ok: bool,
               usage_metadata: Any = None, attempts: int = 1, error: str = "") -> None:
        entry: dict[str, Any] = {"kind": kind, "model": model, "stage": stage, "ok": bool(ok)}
        if attempts != 1:
            entry["attempts"] = attempts
        tokens = _tokens(usage_metadata)
        if tokens:
            entry["usage"] = tokens
        if error:
            entry["error"] = error[:300]
        with self._lock:
            self.calls.append(entry)

    def summary(self) -> dict[str, Any]:
        with self._lock:
            calls = list(self.calls)
            reserved, skipped = self.image_calls, self.skipped_images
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
                "image_calls": sum(1 for c in calls if c["kind"] == "image"),
                "text_calls": sum(1 for c in calls if c["kind"] == "text"),
                **totals,
            },
            "by_model": by_model,
            "image_calls_reserved": reserved,
            "image_call_limit": self.image_call_limit,
            "image_limit_reached": bool(self.image_call_limit and reserved >= self.image_call_limit
                                        and skipped),
            "skipped_images": skipped,
        }


_CURRENT: contextvars.ContextVar[RunUsage | None] = contextvars.ContextVar("gemini_run_usage", default=None)


def current() -> RunUsage | None:
    """いまの実行の記録。:func:`run_scope` の外では None。"""
    return _CURRENT.get()


@contextmanager
def run_scope() -> Iterator[RunUsage]:
    """1 回の実行を囲む。すでに囲まれていれば外側の記録をそのまま使う（パイプラインの中の generate_image など）。"""
    outer = _CURRENT.get()
    if outer is not None:
        yield outer
        return
    usage = RunUsage(image_call_limit=max_image_calls())
    token = _CURRENT.set(usage)
    try:
        yield usage
    finally:
        _CURRENT.reset(token)


def scoped(fn: _F) -> _F:
    """関数の実行を :func:`run_scope` で囲むデコレーター。"""
    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        with run_scope():
            return fn(*args, **kwargs)
    return wrapper  # type: ignore[return-value]


def record_text_call(model: str, purpose: str, *, ok: bool, response: Any = None, error: str = "") -> None:
    """テキストの呼び出しを、いまの実行の記録に足す（実行の外なら何もしない）。"""
    usage = current()
    if usage is not None:
        usage.record(kind="text", model=model, stage=purpose, ok=ok,
                     usage_metadata=getattr(response, "usage_metadata", None), error=error)
