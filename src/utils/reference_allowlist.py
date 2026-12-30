"""AI に送る画像を、CreationsAI の許可済み索引 (image-index.json) と送信の直前に照合する。

公式 DB (creations-db) の画像と公開 URL は、索引に載っているものだけを送る。索引が読めないときは
1 枚も送らない。DB の外のファイル (生成したラフ・依頼者の入力画像・作者が env で指定した画像) は照合しない。
``AI_OPTOUT_ENFORCE`` では切れない。
"""
from __future__ import annotations

from functools import lru_cache
from os.path import abspath
import re
from pathlib import Path
from urllib.parse import unquote, urlparse

from src.utils import dataset

PUBLIC_HOST = "database.numbertales-radiann.net"
_DB_DATA_URL = re.compile(r"https?://database\.numbertales-radiann\.net/data/[^\s<>\]\[()\"',、。]+", re.I)


@lru_cache(maxsize=4)
def _listed(index_path: str) -> frozenset[str]:
    return frozenset(rel for items in dataset._image_index_meta(index_path).values() for rel, _ in items)


def _local_allowed(path: Path) -> bool:
    """DB 内外をリンク解決の前後で確認し、DB 内なら実体も索引に照合する。"""
    root = dataset._creations_db_repo_root()
    try:
        lexical = Path(abspath(path))
        lexical_root = Path(abspath(root))
        resolved, resolved_root = path.resolve(), root.resolve()
    except (OSError, RuntimeError, ValueError):
        return False
    if not resolved.is_relative_to(resolved_root):
        return not lexical.is_relative_to(lexical_root)
    listed = _listed(dataset._image_index_path())
    if lexical.is_relative_to(lexical_root) and lexical.relative_to(lexical_root).as_posix() not in listed:
        return False
    return resolved.relative_to(resolved_root).as_posix() in listed


def allowed(ref: Path | str) -> bool:
    """この画像（ローカルパスか URL）を AI に送ってよいか。送らないときは理由を 1 行出す。"""
    text = str(ref)
    if text.lower().startswith("data:"):
        return True
    if text.lower().startswith(("http://", "https://")):
        label = "URL"
        try:
            parsed = urlparse(text)
            label = parsed.path or label
            rel = unquote(parsed.path).lstrip("/") if parsed.netloc.lower() == PUBLIC_HOST else ""
        except ValueError:
            rel = ""
        permitted = bool(rel) and rel in _listed(dataset._image_index_path())
    else:
        path = Path(text)
        label = path.name
        permitted = _local_allowed(path)
    if permitted:
        return True
    print(f"[ai-optout] 許可済み索引に無いので AI に送りません: {label}")
    return False


def allowed_url(url: str) -> bool:
    """公開参照の欄には、許可済み索引にある HTTP(S) の画像だけを通す。"""
    return url.lower().startswith(("http://", "https://")) and allowed(url)


def filter_prompt(prompt: str) -> str:
    """保存済みの指示や上書き指示に残った DB の未許可 URL を送信前に除く。"""
    return _DB_DATA_URL.sub(lambda match: match[0] if allowed_url(match[0]) else "", prompt)
