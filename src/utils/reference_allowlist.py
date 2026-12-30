"""AI に送る画像を、CreationsAI の許可済み索引 (image-index.json) と送信の直前に照合する。

公式 DB (creations-db) の画像と公開 URL は、索引に載っているものだけを送る。索引が読めないときは
1 枚も送らない。DB の外のファイル (生成したラフ・依頼者の入力画像・作者が env で指定した画像) は照合しない。
``AI_OPTOUT_ENFORCE`` では切れない。
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlparse

from src.utils import dataset

PUBLIC_HOST = "database.numbertales-radiann.net"


@lru_cache(maxsize=4)
def _listed(index_path: str) -> frozenset[str]:
    return frozenset(rel for items in dataset._image_index_meta(index_path).values() for rel, _ in items)


def _db_relative(path: Path) -> str | None:
    """creations-db の中なら相対パス、外なら None。リンクをたどる前と後の両方で判定する。"""
    root = dataset._creations_db_repo_root()
    for target, base in ((path.absolute(), root.absolute()), (path.resolve(), root.resolve())):
        if target.is_relative_to(base):
            return target.relative_to(base).as_posix()
    return None


def allowed(ref: Path | str) -> bool:
    """この画像（ローカルパスか URL）を AI に送ってよいか。送らないときは理由を 1 行出す。"""
    text = str(ref)
    if text.startswith("data:"):
        return True
    if text.startswith(("http://", "https://")):
        parsed = urlparse(text)
        rel = unquote(parsed.path).lstrip("/") if parsed.hostname == PUBLIC_HOST else ""
    else:
        rel = _db_relative(Path(text))
        if rel is None:
            return True
    if rel and rel in _listed(dataset._image_index_path()):
        return True
    print(f"[ai-optout] 許可済み索引に無いので AI に送りません: {rel or text}")
    return False
