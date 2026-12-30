"""Stage 2 の画像観察。AIHints を正典として Stage 3/4 へ渡す。"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from tempfile import TemporaryDirectory
from pathlib import Path
from typing import Callable
from urllib.parse import unquote, urlparse

from src.utils import reference_allowlist
from src.utils.image_io import load_reference_bytes
from src.utils.run_log import initialize_run_logs, write_run_meta
from src.utils.dataset import (_creations_db_repo_root, _image_category, extract_char_name,
                               is_detail_reference, detail_view_note, build_appearance_detail_block, generation_ai_hints,
                               record_num, _is_numbertales, state_names, _DEFAULT_STATES)


class ReferenceConfirmationRequired(RuntimeError):
    """非対話実行では警告を保存して止め、明示回答を待つ。"""


class ReferenceCancelled(RuntimeError):
    """利用者が画像観察なしの続行を拒否した。"""


def confirm_in_terminal(warning: dict) -> bool:
    print(json.dumps(warning, ensure_ascii=False, indent=2))
    try:
        return input("AIHints と既存参照画像だけで続行しますか？ [y/N]: ").strip().lower() == "y"
    except EOFError as exc:
        raise ReferenceConfirmationRequired(
            "画像観察に失敗し、入力端末がありません。分割CLIなら同じ run-dir の stage2 "
            "--reference-decision で回答できます。通しCLIは対話端末で起動してください（再起動は新規実行）。"
        ) from exc


def _observe(prompt: str, references: dict) -> dict:
    from openai import OpenAI

    if not os.environ.get("OPENAI_API_KEY"):
        raise ValueError("OPENAI_API_KEY が未設定のため画像観察を実行できません")

    content: list[dict] = [{"type": "text", "text": prompt}]
    sources: list[str] = []
    local_paths = references.get("local_paths", [])
    limit = 3 + sum(is_detail_reference(p) for p in local_paths)
    for path in local_paths:
        if not Path(path).is_file():
            continue
        loaded = load_reference_bytes(path)
        if loaded:
            raw, mime = loaded
            content.append({"type": "text", "text": (
                "公式部位図 (全身ではない): " if is_detail_reference(path) else "公式全体図: "
            ) + Path(path).name + detail_view_note(path)})
            content.append({"type": "image_url", "image_url": {
                "url": f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"}})
            sources.append(str(path))
        if len(sources) == limit:
            break
    # ローカルが無い環境でも DB が解決した公式 URL のみを利用する。
    if not sources:
        urls = references.get("urls", [])
        for url in [u for u in urls if reference_allowlist.allowed_url(u)][:3 + sum(is_detail_reference(u) for u in urls)]:
            content.append({"type": "text", "text": (
                "公式部位図 (全身ではない): " if is_detail_reference(url) else "公式全体図: "
            ) + Path(url).name + detail_view_note(url)})
            content.append({"type": "image_url", "image_url": {"url": url}})
            sources.append(url)
    if not sources:
        raise ValueError("利用できる公式設定画像がありません")
    response = OpenAI(timeout=90, max_retries=0).chat.completions.create(
        model=os.environ.get("GPT_MODEL", "gpt-4o"),
        messages=[{"role": "user", "content": content}],
        response_format={"type": "json_object"},
    )
    result = json.loads(response.choices[0].message.content or "null")
    if not isinstance(result, dict):
        raise ValueError("画像観察の応答が JSON オブジェクトではありません")
    for key in ("observations", "unknowns", "conflicts"):
        if not isinstance(result.get(key), list) or not all(isinstance(x, str) for x in result[key]):
            raise ValueError(f"画像観察の {key} が文字列配列ではありません")
    if not result["observations"]:
        raise ValueError("画像から特徴を読み取れませんでした")
    return {key: result[key] for key in ("observations", "unknowns", "conflicts")} | {"sources": sources}


def _official_settings(references: dict, designated: frozenset[str] = frozenset()) -> dict:
    """既存 resolver の本人・形態照合後、DB 内の設定画だけを観察対象にする。

    ``designated`` は、観察する状態の公式参照として作者が指定した画像（``data/…`` の相対パス）。設定画の
    種別でなくても通す（#53。巳刻カミツは状態ごとの姿が年賀絵にしか無い）。年賀絵やイラスト全般は通さない。
    """
    categories = {"concept", "concept_alt", "design", "design_alt", "catalog", "corefolder", "humanoid", "tails_unit"}
    root = _creations_db_repo_root().resolve()

    def observed(ref: str, rel: str) -> bool:
        return _image_category(ref) in categories or is_detail_reference(ref) or rel in designated

    local = [p for p in references.get("local_paths", [])
             if Path(p).resolve().is_relative_to(root)
             and observed(p, Path(p).resolve().relative_to(root).as_posix())]
    urls = [u for u in references.get("urls", [])
            if urlparse(u).scheme == "https" and urlparse(u).hostname == "database.numbertales-radiann.net"
            and urlparse(u).path.startswith("/data/") and observed(u, unquote(urlparse(u).path).lstrip("/"))]
    return {"local_paths": local, "urls": urls}


#: 観察キャッシュの形式。観察の指示文やキーの組み方を変えたら上げる（古いキャッシュを読まないように）。
OBSERVATION_CACHE_VERSION = 2


def _file_digest(path: str) -> str | None:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def observation_cache_key(prompt: str, canonical: dict, form: str, num: object,
                          official: dict, model: str) -> str | None:
    """実行をまたいで観察結果を使い回すときのキー（Issue #119 の 3 段化の準備段）。

    観察の指示文（AIHints 生成用文面・部位仕様・観察する状態を含む）、正典の AIHints、形態、番号、観察に渡す
    公式画像それぞれの中身の SHA-256、観察モデルから作る。URL だけでは画像の版を確かめられないため、キーを作らない。
    """
    local = [(path, _file_digest(path)) for path in official.get("local_paths") or []]
    if not local or any(digest is None for _, digest in local):
        return None
    payload = {
        "version": OBSERVATION_CACHE_VERSION, "model": model, "num": str(num), "form": form,
        "prompt": prompt, "ai_hints": canonical,
        "local": local,
    }
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def _read_cache(cache_dir: Path, key: str) -> dict | None:
    path = cache_dir / f"{key}.json"
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(saved, dict) or saved.get("key") != key or saved.get("version") != OBSERVATION_CACHE_VERSION:
        return None
    design = saved.get("design_reference")
    if not isinstance(design, dict) or design.get("fallback"):
        return None
    if not all(isinstance(design.get(field), list) and all(isinstance(item, str) for item in design[field])
               for field in ("observations", "unknowns", "conflicts", "sources")):
        return None
    return design if design["observations"] and design["sources"] else None


def _write_cache(cache_dir: Path, key: str, design: dict) -> None:
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".observation-", dir=cache_dir) as directory:
            tmp = Path(directory) / "observation.json"
            tmp.write_text(json.dumps({"version": OBSERVATION_CACHE_VERSION, "key": key, "design_reference": design},
                                      ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(cache_dir / f"{key}.json")
    except OSError as exc:      # 書けなくても生成は続ける（次回は観察し直すだけ）
        print(f"[WARN] 観察キャッシュを保存できませんでした: {type(exc).__name__}")


def collect_design_reference(
    record: dict, form: str, references: dict, stage_dir: Path,
    confirm: Callable[[dict], bool | None] | None = None,
    *,
    cache_dir: Path | None = None,
) -> dict:
    """同一実行の保存済み結果を再利用。失敗時は明示承認まで呼出元へ戻らない。

    cache_dir を渡すと、実行をまたいで観察結果を使い回す（:func:`observation_cache_key`）。保存するのは観察に
    成功した結果だけで、観察なしで続行を承認した結果（fallback_approved）は保存しない。
    """
    hints = record.get("ai_hints") or {}
    canonical = {"common": hints.get("common") or {},
                 "form": (hints.get("forms") or {}).get(form) or {}}
    current = generation_ai_hints(record)
    model_hints = {"common": current.get("common") or {},
                   "form": (current.get("forms") or {}).get(form) or {}}
    appearance_detail = build_appearance_detail_block(record, form)
    log_dir = stage_dir / "design_reference"
    meta_path = log_dir / "run_meta.json"
    saved = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    if saved:
        if (saved.get("ai_hints") != canonical or saved.get("references") != references
                or saved.get("form") != form or saved.get("appearance_detail") != appearance_detail):
            raise ValueError("同一実行の形態/AIHints/部位仕様/参照画像が変わっています。新規実行してください。")
        if saved.get("status") in ("ok", "fallback_approved"):
            return saved["design_reference"]
        if saved.get("status") == "cancelled":
            raise ReferenceCancelled("この実行は中止済みです。新規実行してください。")
    number = f"#{record_num(record)} " if _is_numbertales(record) else ""    # 番号で呼ぶのは NumberTales だけ
    head = (
        f"公式設定画像の {number}{extract_char_name(record)} の {form} 形態だけを観察してください。"
        "他キャラクターの特徴は含めないでください。以下の AIHints 文面が正典です。\n"
        "画像観察で AIHints を上書きしないでください。他形態の特徴を混ぜないでください。\n"
    )
    if not _is_numbertales(record) and not hints:
        head = (
            f"公式設定画像の {extract_char_name(record)} だけを観察してください。"
            "他キャラクターの特徴は含めないでください。以下の [DB部位別仕様] が正典です。\n"
            "画像観察で正典を上書きしないでください。"
            "「別状態」と書かれた項目の特徴を、通常の姿の特徴に混ぜないでください。\n"
        )
    # 設定画に複数の状態が並ぶ作品（豹変系女子・獣爾騎兵）では、どの状態を観察するかを書く。書かないと、
    # 描かない状態の耳・尾・瞳まで観察に混ざる。
    states = state_names(record)
    target = (record.get("_selection") or {}).get("state") or next((s for s in states if s in _DEFAULT_STATES), "")
    others = [s for s in states if s != target]
    if others:
        head += (f"観察するのは状態 {target or '通常'} の姿です。画像に別の状態（{' / '.join(others)}）の姿も"
                 "描かれているときは、その姿だけの特徴を observations に入れないでください。\n")
    prompt = (
        head +
        "耳・尻尾の本数と束構成・シルエット・配色・番号・非対称要素を観察してください。\n"
        "部位図では番号の字形・線幅・間隔・切れ目を観察し、全体図で装着位置を確認してください。\n"
        "左右はキャラクター自身の左右と画像上の左右を区別。隠れた部位は推測せず不明にしてください。\n"
        "JSON の observations / unknowns / conflicts に文字列配列で返してください。"
        "AIHints と矛盾する観察は conflicts のみに入れてください。\n[AIHints 生成用文面]\n"
        + json.dumps(model_hints, ensure_ascii=False) + "\n"
        + appearance_detail
    )
    design = {"ai_hints": canonical, "observations": [], "unknowns": [], "conflicts": [], "sources": []}
    design["num"] = record_num(record)
    design["form"] = form
    if not saved:
        model = os.environ.get("GPT_MODEL", "gpt-4o")
        initialize_run_logs(log_dir, provider="openai", num=record_num(record),
                            form=form, work_key=record.get("work_key", "#Works_NumberTales"),
                            model=model, prompt_text=prompt,
                            meta={"ai_hints": canonical, "generation_ai_hints": model_hints,
                                  "references": references, "appearance_detail": appearance_detail})
        cache_key = None
        try:
            # AIHints は NumberTales の正典。持たない作品は AppearanceDetail の文面を正典にする。
            if not hints and (_is_numbertales(record) or not build_appearance_detail_block(record, form)):
                raise ValueError("CreationsAI の AIHints がありません")
            # 観察する状態の代表として上流が指定した画像（preferred_reference_images.forms.<状態>）
            preferred = ((record.get("preferred_reference_images") or {}).get("forms") or {}).get(target) or {}
            designated = frozenset(rel for rel in preferred.values() if isinstance(rel, str))
            official = _official_settings(references, designated)
            if cache_dir is not None:
                cache_key = observation_cache_key(prompt, canonical, form, record_num(record), official, model)
                cached = _read_cache(cache_dir, cache_key) if cache_key else None
                if cached is not None:
                    print(f"[Stage2] 公式画の観察はキャッシュを使います ({cache_key[:12]})")
                    write_run_meta(log_dir, {"status": "ok", "design_reference": cached,
                                             "observation_cache": {"key": cache_key, "hit": True}})
                    return cached
            design.update(_observe(prompt, official))
        except Exception as exc:
            # SDK エラー本文には URL 等が入るため種類だけ公開する。
            reason = str(exc) if isinstance(exc, ValueError) else {
                "AuthenticationError": "OpenAI API の認証に失敗しました",
                "RateLimitError": "OpenAI API の利用上限またはレート制限に達しました",
                "APITimeoutError": "公式画像の観察 API が時間内に応答しませんでした",
                "APIConnectionError": "OpenAI API に接続できませんでした",
                "BadRequestError": "OpenAI API が参照画像または観察リクエストを受け付けませんでした",
                "ModuleNotFoundError": "画像観察に必要なライブラリがありません",
            }.get(type(exc).__name__, f"画像観察に失敗しました ({type(exc).__name__})")
            warning = {"status": "awaiting_confirmation", "num": record_num(record),
                       "form": form, "work_key": record.get("work_key"), "reason": reason, "log_dir": str(log_dir),
                       "question": "画像観察に失敗しました。AIHints と既存参照画像だけで続行しますか？"}
            write_run_meta(log_dir, {"status": "awaiting_confirmation", "warning": warning})
        else:
            meta = {"status": "ok", "design_reference": design}
            sources = design["sources"]
            if cache_dir is not None and cache_key and sources and all(path in official["local_paths"] for path in sources):
                _write_cache(cache_dir, cache_key, design)
                meta["observation_cache"] = {"key": cache_key, "hit": False}
            write_run_meta(log_dir, meta)
            return design
    else:
        warning = saved.get("warning") or {
            "status": "awaiting_confirmation", "reason": "前回の画像観察が未完了です",
            "num": record_num(record), "form": form, "log_dir": str(log_dir)}
    approved = (confirm or confirm_in_terminal)({**warning, "work_key": record.get("work_key")})
    if approved is not True:
        write_run_meta(log_dir, {"status": "cancelled",
                                "user_decision": "cancel" if approved is False else "not_received"})
        raise ReferenceCancelled("画像観察なしの続行が承認されなかったため、ラフ生成前に中止しました。")
    design["fallback"] = True
    write_run_meta(log_dir, {"status": "fallback_approved", "user_decision": "continue",
                            "design_reference": design})
    return design


def _is_tail_text(text: str) -> bool:
    return "尾" in text or "tail" in text.lower()


def tail_block(design: dict) -> str:
    """尾の要点を独立した項目にする（#63）。DB 原典の注記と、部位図・設定画の観察で尾に触れた行。

    観察は JSON の中にも入っているが、清書では束の形と先端の色が崩れた（333、2026-12-10）。SC は観察で背面視を
    正しく読めていたので、尾の観察を項目として残す。どちらも無ければ空文字。
    """
    points = [str(x) for x in design.get("tail_points") or [] if str(x).strip()]
    observed = [str(x) for x in design.get("observations") or [] if _is_tail_text(str(x))]
    unknown = [str(x) for x in design.get("unknowns") or [] if _is_tail_text(str(x))]
    if not (points or observed):
        return ""
    lines = ["[尾の要点]",
             "束の形・節の形・先端の色を守る。尾の本数・分岐・束ね方は原典どおりとし、原典にない分岐を足さない。"
             "本数の数え上げで判断せず、形と配色で合わせる。"]
    if points:
        lines.append("DB 原典の尾の記述（正典）:")
        lines += [f"- {item}" for item in points]
    if observed:
        lines.append("公式の部位図・設定画の観察で読めた尾（補助。DB 原典と食い違えば DB 原典を採る）:")
        lines += [f"- {item}" for item in observed]
    if unknown:
        lines.append("- 画像から分からなかった点（確定した特徴として描かない）: " + " / ".join(unknown))
    return "\n".join(lines) + "\n\n"


def design_reference_block(design: dict) -> str:
    canonical = design.get("ai_hints") or {}
    form = design.get("form", "corefolder")
    current = generation_ai_hints({"ai_hints": {"common": canonical.get("common") or {},
                                  "forms": {form: canonical.get("form") or {}}}})
    model_design = {key: value for key, value in design.items() if key != "tail_points"}
    model_design["ai_hints"] = {"common": current["common"], "form": current["forms"][form]}
    return (
        "[キャラクターデザイン遵守]\n"
        "AIHints は正典。対象形態の ai_tags を優先した以下の文面を守ること。画像観察は補助情報であり、"
        "AIHints と衝突したら採用しない。不明点・矛盾を確定特徴として描かない。\n"
        "公式画像は個体デザイン、構図ガイド・過去の生成画像は構図だけの参考。"
        "シーンや衣装変更でも不変特徴を変えない。\n"
        + json.dumps(model_design, ensure_ascii=False) + "\n\n"
        + tail_block(design)
    )


def add_design_reference(prompts: dict, spec: dict) -> dict:
    block = design_reference_block(spec["design_reference"])
    return {key: block + value if key in ("base_gemini", "gemini", "openai") and isinstance(value, str)
            and not value.startswith(block) else value for key, value in prompts.items()}
