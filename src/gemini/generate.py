"""
gemini/generate.py — Gemini を使ったキャラクター画像生成スクリプト
Copyright © RadianN_kswg — CC BY-NC 4.0

使用方法:
    python -m src.gemini.generate --num 57 --form corefolder

保存先:
    実行ごとに ``{OUTPUT_BASE_DIR}/{YYYYMMDD_HHMMSS}_gemini_{form}_num{NNN}/`` を作成し、
    過去の生成結果が上書きされないようにします。``--out`` でベースを上書き可能。

必要な環境変数 (.env):
    GEMINI_API_KEY       — Google AI Studio の API キー
    GEMINI_REFERENCE_MODEL — 画像モデル (デフォルト: models/gemini-3.1-flash-image)
    GEMINI_IMAGE_SLEEP   — 複数枚生成時の待機秒 (デフォルト: 6)
    GEMINI_MAX_IMAGE_CALLS_PER_RUN — 1 回の実行の画像呼び出しの上限 (未設定・0 は上限なし。429 の再試行は数えない)
    OUTPUT_BASE_DIR      — 出力ベースディレクトリ (デフォルト: output)
"""

from __future__ import annotations

import argparse
import mimetypes
import os
import sys
import time
from pathlib import Path
from typing import Any

import requests

from dotenv import load_dotenv

load_dotenv()

# プロジェクトルートを sys.path に追加（-m なしで直接実行した場合の対策）
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from src.utils import content_policy, reference_allowlist  # noqa: E402
from src.utils import gemini_usage, openai_usage  # noqa: E402
from src.utils import (  # noqa: E402
    apply_generation_gate,
    build_gemini_prompt,
    build_run_output_dir,
    collect_record_capabilities,
    finalize_run_logs,
    find_character,
    format_num,
    initialize_run_logs,
    next_iteration_label,
    parse_revisions,
    resolve_iterate_source,
    save_image_bytes,
)


from src.utils.dataset import (  # noqa: E402
    IMAGE_TEXT_POLICY, _build_number_print_block, build_appearance_detail_block, detail_view_note, is_detail_reference,
    _creations_db_repo_root, _try_resolve_url_to_local_path, resolve_badge, resolve_target,
    TAILS_PRIORITY, is_tails_unit_reference,
)


# 429 リトライの既定回数と上限。
_DEFAULT_MAX_RETRIES = 2
_MAX_RETRIES_CEILING = 4


def _max_retries() -> int:
    """環境変数 GEMINI_MAX_RETRIES を 0〜_MAX_RETRIES_CEILING に丸めて返す。"""
    raw = os.environ.get("GEMINI_MAX_RETRIES", "").strip()
    try:
        value = int(raw) if raw else _DEFAULT_MAX_RETRIES
    except ValueError:
        value = _DEFAULT_MAX_RETRIES
    return max(0, min(value, _MAX_RETRIES_CEILING))


def _is_rate_limit(err: Exception) -> bool:
    s = str(err)
    return "429" in s or "RESOURCE_EXHAUSTED" in s


def _generate_content_with_retry(client, types, model, prompt_text, ref_parts,
                                  max_retries: int | None = None, base_delay: float = 30.0):
    """429 リトライ付き generate_content。
    Returns (response, error) のタプル。"""
    max_retries = _max_retries() if max_retries is None else max(0, min(max_retries, _MAX_RETRIES_CEILING))
    delay = base_delay
    for attempt in range(max_retries + 1):
        try:
            resp = client.models.generate_content(
                model=model,
                contents=[types.Part.from_text(text=prompt_text), *ref_parts],
                config=types.GenerateContentConfig(
                    response_modalities=[types.Modality.IMAGE],
                    image_config=types.ImageConfig(aspect_ratio="1:1"),
                ),
            )
            return resp, None
        except Exception as err:
            if _is_rate_limit(err) and attempt < max_retries:
                print(f"[WARN] 参照入力モード 429 超過。{delay:.0f}秒後にリトライ ({attempt + 1}/{max_retries})...")
                time.sleep(delay)
                delay *= 2
            else:
                return None, err
    return None, Exception("最大リトライ回数に達しました (参照入力)")


def _guess_mime_type(path_or_url: str) -> str:
    mime, _ = mimetypes.guess_type(path_or_url)
    return mime or "image/png"


# 参照画像の役割ラベル。プロンプト本文は「先頭 1 枚は前回生成」「後続は公式 DB」と
# 位置で役割を説明するが、API には画像バイト列が無名で並ぶだけで、モデル側からは
# どれが原典でどれがラフか区別できなかった (ラフの崩れ・蛇足を原典として引き継ぐ原因)。
# 各画像の直前にテキストパートで役割を差し込み、原典を明示する。
REF_LABEL_ITERATE = "起点画像（前回生成）: 構図・ポーズの起点。色・特徴・作風の正典ではない。"
REF_LABEL_EXTRA = "下絵・ラフ: 構図の参考のみ。作風・線の乱れ・配色・余計な要素は引き継がない。"
REF_LABEL_DB = "公式原典: 作風・配色・識別要素はこの画像を正とする。ここに無い要素を足さない。"


def _build_reference_parts(
    types_module,
    ref_urls: list[str],
    ref_local_paths: list[str],
    limit: int = 4,
    labels: dict[str, str] | None = None,
    required_local: Path | None = None,
    attached: list[dict[str, str]] | None = None,
) -> list[Any]:
    """参照画像を Part 列にする。labels があれば各画像の直前に役割ラベルのテキストを挟む。
    limit は画像枚数の上限 (ラベルは数えない)。改稿の起点は先頭に添付し、読めなければ失敗する。"""
    parts: list[Any] = []
    n_images = 0
    attached_locals: set[Path] = set()

    from src.utils.image_io import load_reference_bytes

    def _push(data: bytes, mime: str, key: str) -> None:
        nonlocal n_images
        n_images += 1
        default_label = ("公式部位図: " + Path(key).name
                         + " — 部位の字形・形状の拡大資料。全身・構図は全体図を参照。" + detail_view_note(key)
                         if is_detail_reference(key) else REF_LABEL_DB)
        label = "" if labels is None else labels.get(key, default_label)
        if label:
            parts.append(types_module.Part.from_text(text=f"[参照{n_images}｜{label}]"))
        parts.append(types_module.Part.from_bytes(data=data, mime_type=mime))
        if attached is not None:
            attached.append({"path": key, "role": label})

    if required_local is not None:
        loaded = load_reference_bytes(required_local, strict=True)
        if loaded is None:
            raise ValueError(f"修正対象の画像を読めません: {required_local}")
        _push(*loaded, str(required_local))
        attached_locals.add(required_local.resolve())
        if n_images >= limit:
            return parts

    for path in ref_local_paths:
        p = Path(path)
        if p == required_local:
            continue
        if not p.exists() or not p.is_file():
            continue
        loaded = load_reference_bytes(p)
        if loaded is None:  # 壊れ画像はスキップ (image_io 側で警告表示済み)
            continue
        data, mime = loaded
        _push(data, mime, str(path))
        attached_locals.add(p.resolve())
        if n_images >= limit:
            return parts

    for url in ref_urls:
        if not reference_allowlist.allowed_url(url):
            continue
        # 同じ公式画像の URL で参照枠を二重消費しない。未添付でもローカルがあれば再利用。
        local = _try_resolve_url_to_local_path(url, str(_creations_db_repo_root()))
        if local:
            if Path(local).resolve() in attached_locals:
                continue
            loaded = load_reference_bytes(local)
            if loaded:
                _push(*loaded, url)
                attached_locals.add(Path(local).resolve())
                if n_images >= limit:
                    break
                continue
        # Gemini API (非 Vertex) では Part.from_uri(file_uri=任意の公開URL) は
        # サーバー側フェッチに失敗し 400 INVALID_ARGUMENT になる。
        # ここで実バイトを取得して from_bytes で渡す。取得失敗した URL はスキップ。
        try:
            resp = requests.get(url, timeout=20, allow_redirects=False)
            if resp.is_redirect:
                continue
            resp.raise_for_status()
            data = resp.content
            if not data:
                raise ValueError("空レスポンス")
            mime = resp.headers.get("Content-Type") or _guess_mime_type(url)
            if not str(mime).startswith("image/"):
                mime = _guess_mime_type(url)
            _push(data, mime, url)
        except Exception as err:  # noqa: BLE001
            print(f"[WARN] 参照URL取得失敗のためスキップ: {url} ({err})")
            continue
        if n_images >= limit:
            break

    return parts


def _extract_generated_image_bytes(response: object) -> list[bytes]:
    candidates = getattr(response, "candidates", None) or []
    out: list[bytes] = []

    for cand in candidates:
        content = getattr(cand, "content", None)
        parts = getattr(content, "parts", None) or []
        for part in parts:
            inline_data = getattr(part, "inline_data", None)
            data = getattr(inline_data, "data", None)
            if isinstance(data, (bytes, bytearray)) and data:
                out.append(bytes(data))

    if out:
        return out

    generated_images = getattr(response, "generated_images", None) or []
    for item in generated_images:
        image = getattr(item, "image", None)
        image_bytes = getattr(image, "image_bytes", None)
        if isinstance(image_bytes, (bytes, bytearray)) and image_bytes:
            out.append(bytes(image_bytes))

    return out


def _normalize_generate_content_model_name(model_name: str) -> str:
    return model_name if model_name.startswith("models/") else f"models/{model_name}"


# 画像の送り先。既定は OpenAI で、GENERATORS_IMAGE_PROVIDER=gemini で Gemini に戻す（2026-12-30 User 決定）。
def image_backend(explicit: str | None = None) -> str:
    value = (explicit or os.environ.get("GENERATORS_IMAGE_PROVIDER", "")).strip().lower() or "openai"
    if value not in ("openai", "gemini"):
        raise ValueError(f"GENERATORS_IMAGE_PROVIDER は openai か gemini です: {value}")
    return value


def generate_image(
    num: int,
    form: str = "corefolder",
    work_key: str = "#Works_NumberTales",
    out_dir: str | None = None,
    count: int = 1,
    scene: str = "",
    style: str = "",
    composition: str = "",
    background: str = "",
    iterate_from: str | None = None,
    revisions: list[str] | None = None,
    prompt_override: str | None = None,
    extra_ref_locals: list[str] | None = None,
    skip_db_refs: bool = False,
    skip_ref_urls: bool = False,
    extra_ref_label: str = REF_LABEL_EXTRA,
    trailing_ref_locals: list[str] | None = None,
    ref_label_overrides: dict[str, str] | None = None,
    joint_content_restrictions: list[dict] | None = None,
    content_subjects: list[str] | None = None,
    backend: str | None = None,
) -> list[Path]:
    """キャラクター画像を生成して保存する。送り先は OpenAI (既定) か Gemini。

    Parameters
    ----------
    num:      キャラクター番号 (例: 57)
    form:     形態 ("corefolder" または "humanoid")
    work_key: 作品キー
    out_dir:  出力ベースディレクトリ (None の場合は環境変数
              ``OUTPUT_BASE_DIR`` → ``OUTPUT_DIR`` → ``output`` を使用し、
              ``{YYYYMMDD}/{YYYYMMDD_HHMMSS}_gemini_{form}_num{NNN}/`` を切る)。
              out_dir を明示した場合 (パイプラインの各ステージ配下) は日付フォルダを
              作らず ``{out_dir}/{YYYYMMDD_HHMMSS}_gemini_{form}_num{NNN}/`` をフラットに切る。
    count:    生成枚数 (1–4)
    trailing_ref_locals: 公式 DB 参照の後ろに添付する追加参照 (依頼者が渡した参考画像など)。
    ref_label_overrides: {パス: ラベル}。起点画像・追加参照の役割ラベルを、パスごとに差し替える
                         (依頼者が渡した入力画像の役割。src/pipeline/input_images.py)。
    joint_content_restrictions: 合同合成で先頭以外の作品にも適用するガイドラインの禁止事項。
                                同じ作品でキャラクター宛ての許可により制限が違う人物の制限も含む（``subjects`` 付き）。
    content_subjects: 先頭の人物の制限を当てるキャラクター（``作品コード-バッジ``）。同じ作品の中で制限が違う
                      合同だけ渡す。

    Returns
    -------
    保存したファイルパスのリスト
    """
    backend = image_backend(backend)
    if backend == "openai":
        from src.openai import reference_images

        genai, types = None, reference_images.PartTypes
        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            sys.exit("[ERROR] OPENAI_API_KEY が設定されていません。.env を確認してください。")
        model = reference_images.model_name()
    else:
        try:
            from google import genai
            from google.genai import types
        except ImportError:
            sys.exit(
                "[ERROR] google-genai がインストールされていません。\n"
                "  pip install google-genai  を実行してください。"
            )
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            sys.exit("[ERROR] GEMINI_API_KEY が設定されていません。.env を確認してください。")
        model = _normalize_generate_content_model_name(
            os.environ.get("GEMINI_REFERENCE_MODEL", "models/gemini-3.1-flash-image")
        )
    _inter_image_sleep = float(os.environ.get("GEMINI_IMAGE_SLEEP", "6"))
    _api_timeout = int(os.environ.get("GEMINI_API_TIMEOUT", "120000"))  # ミリ秒; デフォルト 120 秒
    reference_model = model

    # iterate-from が指定されている場合、起点画像と次の iter ラベルを解決する。
    iterate_source_path: Path | None = None
    iterate_source_dir: Path | None = None
    iter_label: str | None = None
    revision_items: list[str] = []
    if iterate_from:
        try:
            iterate_source_path, iterate_source_dir = resolve_iterate_source(iterate_from)
        except (FileNotFoundError, ValueError) as err:
            sys.exit(f"[ERROR] --iterate-from の解決に失敗: {err}")
        iter_label = next_iteration_label(iterate_source_path)
        if isinstance(revisions, str):
            revision_items = parse_revisions(revisions)
        else:
            revision_items = list(revisions or [])
        print(
            f"[INFO] iterate-from: {iterate_source_path}"
            f" -> 次ラベル: {iter_label} / 修正指示 {len(revision_items)} 件"
        )

    num, form, work_key = resolve_target(num, form, work_key)  # バッジ → Num / 他作品は humanoid
    # out_dir 明示時 (パイプラインの各ステージ配下) は日付フォルダを作らずフラットに置く。
    output_dir = build_run_output_dir(
        provider=backend,
        num=num,
        form=form,
        base_dir=out_dir,
        suffix=iter_label,
        date_group=out_dir is None,
    )
    print(f"[INFO] 出力先: {output_dir}")

    # キャラクターデータ取得
    record = find_character(num, work_key)
    if record is None:
        sys.exit(f"[ERROR] キャラクター #{num} ({work_key}) が見つかりません。")

    # AI 学習/生成オプトアウト・ゲート（権利軸=中止、充填軸=警告のうえ続行）
    proceed, ai_gate = apply_generation_gate(record, usage="image", num=num, printer=print)
    if not proceed:
        return []

    data = build_gemini_prompt(
        record,
        form,
        scene=scene,
        style=style,
        composition=composition,
        background=background,
        revisions=revision_items or None,
    )
    prompt_text = prompt_override if prompt_override else data["prompt"]
    # 参照画像内のテキストが生成画像に転写されるのを防ぐ安全装置 (prompt_override でも維持)
    _no_text_suffix = "\n" + IMAGE_TEXT_POLICY
    # Stage1 の要約や i2i の短い上書きでも、原典の字形・位置指定を失わない。
    if not skip_db_refs:
        for spec in (_build_number_print_block(record, form), build_appearance_detail_block(record, form)):
            if spec and spec not in prompt_text:
                prompt_text += "\n" + spec
    if _no_text_suffix not in prompt_text:
        prompt_text = prompt_text + _no_text_suffix
    # 原著作者のガイドラインの禁止事項 (prompt_override でも維持)
    primary_restriction = content_policy.restriction_for(record)
    if primary_restriction and content_subjects:
        primary_restriction = {**primary_restriction, "subjects": list(content_subjects)}
    content_block = content_policy.prompt_block(primary_restriction)
    if content_block and content_block not in prompt_text:
        prompt_text += "\n" + content_block
    for restriction in joint_content_restrictions or []:
        joint_block = content_policy.prompt_block(restriction)
        if joint_block and joint_block not in prompt_text:
            subjects = "、".join(restriction.get("subjects") or [])
            prompt_text += ("\n対象作品: " + restriction["work_key"] + (f"（{subjects}）" if subjects else "")
                            + "\n" + joint_block)
    prompt_text = reference_allowlist.filter_prompt(prompt_text)
    ref_url = data["reference_image_url"]
    ref_urls = data.get("reference_image_urls") or []
    ref_locals = data.get("reference_local_paths") or []

    # i2i 最小修正時は DB 参照画像を除外する。DB 画像があると Gemini が
    # 「DB に合わせてほしい」と解釈して余計な要素を追加することがあるため。
    if skip_db_refs:
        ref_locals = []
        ref_urls = []
    elif skip_ref_urls:
        # DB サーバーの URL が Gemini のデータセンターからフェッチできず
        # 400 INVALID_ARGUMENT になるケースがあるため URL のみ除外する。
        # ローカルキャッシュ済みの参照画像は引き続き使用する。
        ref_urls = []

    # 参照画像の役割ラベル (未登録のパス/URL は公式原典扱い)。
    ref_labels: dict[str, str] = {}

    # iterate-from の起点画像を参照ローカルの先頭へ差し込む (最高優先で添付)。
    if iterate_source_path is not None:
        iterate_path_str = str(iterate_source_path)
        if iterate_path_str in ref_locals:
            ref_locals.remove(iterate_path_str)
        ref_locals.insert(0, iterate_path_str)
        ref_labels[iterate_path_str] = REF_LABEL_ITERATE

    # extra_ref_locals (Stage 5 合成ラフ等) を iterate_from の直後に差し込む。
    # limit を 1 増やして合成参照が確実に含まれるようにする。
    ref_limit = 4
    if extra_ref_locals:
        for ep in reversed(extra_ref_locals):
            ep_str = str(ep)
            if ep_str not in ref_locals:
                ref_locals.insert(0 if iterate_source_path is None else 1, ep_str)
            if not is_detail_reference(ep_str):
                ref_labels[ep_str] = extra_ref_label
        ref_limit = 5

    # 公式 DB 参照の後ろに添付する追加参照 (依頼者の参考画像)。枠は下の non_detail_count が確保する。
    for tp in trailing_ref_locals or []:
        if str(tp) not in ref_locals:
            ref_locals.append(str(tp))
            ref_labels[str(tp)] = extra_ref_label
    ref_labels.update(ref_label_overrides or {})

    # 非部位参照 (キャラクター単体レンダー等) は全員分を必ず収める。合同生成で
    # extra_ref_locals に 6 キャラ分のレンダーが渡されるケースのように、既定の
    # base 枠 (4/5) より多い場合は、その枚数を下限として ref_limit を引き上げる。
    non_detail_count = sum(1 for p in ref_locals if not is_detail_reference(p))
    ref_limit = max(ref_limit, non_detail_count)

    # 部位図を追加しても全体図・構図ガイドの参照枠を減らさない。
    ref_limit += sum(is_detail_reference(p) for p in ref_locals)

    print(f"[INFO] キャラクター: {record['data'].get('Name_JP') or record['data'].get('Name') or num} / 形態: {form}")
    print(f"[INFO] 参照画像: {ref_url or '(なし)'}")
    print(f"[INFO] 参照画像候補: URL {len(ref_urls)}件 / ローカル {len(ref_locals)}件")
    print(f"[INFO] モデル: {model} / 生成枚数: {count}")

    attached: list[dict[str, str]] = []
    ref_parts, images = [], []
    ref_error = None
    if backend == "openai":
        ref_limit = min(ref_limit, reference_images.MAX_IMAGES)
    try:
        ref_parts = _build_reference_parts(
            types, ref_urls, ref_locals, limit=ref_limit, labels=ref_labels,
            required_local=iterate_source_path, attached=attached,
        )
    except ValueError as err:
        ref_error = err

    guide_paths = {str(path) for path in extra_ref_locals or [] if not is_detail_reference(path)}
    if iterate_source_path is not None:
        guide_paths.add(str(iterate_source_path))
    # ラフを公式画の後ろに回す白黒の構図ガイドも含め、実際の添付で判定する。
    has_guide = any(item["path"] in guide_paths or "（白黒）" in item["role"] for item in attached)
    if has_guide and any(is_tails_unit_reference(item["path"]) for item in attached) and TAILS_PRIORITY not in prompt_text:
        prompt_text += "\n" + TAILS_PRIORITY
    if backend == "openai" and ref_error is None:
        prompt_text, images, _ = reference_images.build_request(prompt_text, ref_parts, has_guide=has_guide)

    log_paths = initialize_run_logs(
        output_dir,
        provider=backend,
        num=num,
        form=form,
        work_key=work_key,
        model=model,
        prompt_text=prompt_text,
        meta={
            "character_name": record["data"].get("Name_JP") or record["data"].get("Name") or str(num),
            "count": int(count),
            "reference_model": reference_model,
            "reference_image_url": ref_url,
            "reference_image_urls": ref_urls,
            "reference_local_paths": ref_locals,
            "scene": scene or "",
            "style": style or "",
            "composition": composition or "",
            "background": background or "",
            "iteration": (
                {
                    "label": iter_label,
                    "source_image": str(iterate_source_path),
                    "source_dir": str(iterate_source_dir) if iterate_source_dir else None,
                    "revisions": revision_items,
                }
                if iterate_source_path is not None
                else None
            ),
            "record_capabilities": collect_record_capabilities(record, form=form),
            "ai_training_gate": ai_gate,
            "content_restrictions": primary_restriction,
            "image_backend": backend,
            "multimodal_model": model,
            "use_reference_input": bool(ref_parts),
            "attached_references": attached,
            **({"quality": reference_images.quality()} if backend == "openai" else {}),
            **({"joint_content_restrictions": joint_content_restrictions} if joint_content_restrictions else {}),
            # この呼び出しは画像の内容を検査しない（パイプラインは Stage 4/5 で検査する）。未検査であることを残す
            "content_review": content_policy.verdict([], [primary_restriction, *(joint_content_restrictions or [])]),
        },
    )
    print(f"[INFO] ログ: {log_paths['meta']}")

    if ref_error is not None:
        print(f"[ERROR] {ref_error}")
        finalize_run_logs(output_dir, status="failed", results=[], errors=[{"messages": [str(ref_error)]}])
        return []
    multimodal_model = model
    if backend == "openai":
        client = reference_images.ImageClient(api_key=api_key, images=images,
                                              timeout=max(300.0, _api_timeout / 1000))  # GPT Image は時間がかかる
    else:
        client = genai.Client(api_key=api_key, http_options={"timeout": _api_timeout})
    if ref_parts:
        print(f"[INFO] 参照入力モード: {multimodal_model} を使用")

    saved: list[Path] = []
    results: list[dict[str, object]] = []
    errors: list[dict[str, object]] = []
    # 呼び出しの記録と 1 回の実行あたりの画像の上限（Issue #112）。パイプラインの中なら、その実行の記録に足す。
    stage_label = Path(out_dir).name if out_dir else "standalone"
    with gemini_usage.run_scope() as usage, openai_usage.run_scope() as openai_calls:
        first_call = len(usage.calls)
        first_openai_call = len(openai_calls.calls)
        _generate_loop(
            usage, stage_label, count, num, form, output_dir, client, types, multimodal_model,
            prompt_text, ref_parts, _inter_image_sleep, saved, results, errors, backend=backend,
        )
        own = usage.summary()
        own_calls = own["calls"][first_call:]
        own_openai_calls = openai_calls.summary()["calls"][first_openai_call:]

    final_status = "ok" if saved and not errors else (
        "partial" if saved else "failed"
    )
    skipped = [r for r in results if r.get("status") == "skipped_limit"]
    finalize_run_logs(
        output_dir,
        status=final_status,
        results=results,
        errors=errors,
        extra={
            "saved_count": len(saved),
            "gemini_usage": {
                "calls": own_calls,
                "image_call_limit": own["image_call_limit"],
                "run_image_calls": own["totals"]["image_calls"],
                "skipped_images": len(skipped),
                **({"image_limit_reached": True} if skipped else {}),
            },
            **({"openai_usage": {"calls": own_openai_calls}} if backend == "openai" else {}),
        },
    )

    return saved


def _generate_loop(usage, stage_label, count, num, form, output_dir, client, types, multimodal_model,
                   prompt_text, ref_parts, inter_image_sleep, saved, results, errors, *, backend="gemini") -> None:
    """generate_image の枚数分の呼び出し。上限に達したら残りを呼ばずに省く。"""
    for i in range(count):
        out_path = output_dir / f"num{format_num(num)}_{form}_{i + 1:02d}.png"
        if not usage.reserve_image_call():
            print(f"[WARN] 1 回の実行の画像呼び出しの上限（GEMINI_MAX_IMAGE_CALLS_PER_RUN={usage.image_call_limit}）"
                  f"に達したので、画像 {i + 1}/{count} 以降を生成しません。")
            for j in range(i, count):
                if j > i:
                    usage.reserve_image_call()      # 省いた枚数を数える（上限に達しているので枠は取らない）
                results.append({"index": j + 1,
                                "file": f"num{format_num(num)}_{form}_{j + 1:02d}.png",
                                "status": "skipped_limit"})
                errors.append({"index": j + 1, "messages": ["画像呼び出しの上限に達したため生成しませんでした。"]})
            return
        # レートリミット対策: 2枚目以降は待機
        if i > 0:
            print(f"[INFO] レートリミット対策: {inter_image_sleep:.0f}秒待機 (画像 {i + 1}/{count})...")
            time.sleep(inter_image_sleep)

        image_data: bytes | None = None
        attempt_errors: list[str] = []

        if backend == "openai":
            # 呼び出しの記録は openai_usage が SDK を包んで取る
            image_data, err = client.generate(multimodal_model, prompt_text, max_retries=_max_retries())
        else:
            response, err = _generate_content_with_retry(
                client, types, multimodal_model, prompt_text, ref_parts
            )
            generated = _extract_generated_image_bytes(response) if err is None and response is not None else []
            if generated:
                image_data = generated[0]
            usage.record(
                kind="image", model=multimodal_model, stage=stage_label,
                ok=image_data is not None,
                usage_metadata=getattr(response, "usage_metadata", None),
                error=type(err).__name__ if err is not None else ("missing_image" if image_data is None else ""),
            )
        if err is not None:
            attempt_errors.append(f"画像 {i + 1}: 生成に失敗しました ({err})")
        elif image_data is None:
            attempt_errors.append(f"画像 {i + 1} の生成結果が空でした。")

        if image_data is None:
            print(f"[WARN] 画像 {i + 1}: 画像データが取得できませんでした。スキップします。")
            results.append({"index": i + 1, "file": str(out_path.name), "status": "failed"})
            errors.append({"index": i + 1, "messages": attempt_errors})
            continue
        # 実体 MIME を判定し、拡張子を実体に合わせて保存 (JPEG が返ることがあるため)
        out_path = save_image_bytes(image_data, out_path)
        print(f"[OK] 保存: {out_path}")
        saved.append(out_path)
        results.append({"index": i + 1, "file": str(out_path.name), "status": "ok"})
        if attempt_errors:
            errors.append({"index": i + 1, "messages": attempt_errors})


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Gemini でナンバーテールズキャラクターの画像を生成します。"
    )
    parser.add_argument("--badge", "--num", dest="num", type=resolve_badge, required=True, help="キャラクターのバッジ/番号 (DB の Num_Badge, 例: 57 / 2B / 67B)")
    parser.add_argument(
        "--form",
        choices=["corefolder", "humanoid"],
        default="corefolder",
        help="生成する形態 (デフォルト: corefolder)",
    )
    parser.add_argument("--work", default="#Works_NumberTales", help="作品キー")
    parser.add_argument(
        "--out",
        default=None,
        help=(
            "出力ベースディレクトリ (省略時は OUTPUT_BASE_DIR / OUTPUT_DIR / 'output')。"
            "実際は配下に {YYYYMMDD_HHMMSS}_gemini_{form}_num{NNN}/ を作って保存します。"
        ),
    )
    parser.add_argument("--count", type=int, default=1, choices=range(1, 5), help="生成枚数 (1-4)")
    parser.add_argument(
        "--scene",
        default="",
        help="生成時に追加で指定するシーン/ポーズ説明 (例: 「図書館で本を読んでいるシーン」)",
    )
    parser.add_argument(
        "--style",
        default="",
        help="作風ヒント (例: 'watercolor' / 'pixel art' / 'official artwork')",
    )
    parser.add_argument(
        "--composition",
        default="",
        help="構図ヒント (例: 'low angle, full body' / 'bust shot' / 'dynamic action')",
    )
    parser.add_argument(
        "--background",
        default="",
        help="背景ヒント (例: 'sunset library' / 'white background')",
    )
    parser.add_argument(
        "--iterate-from",
        dest="iterate_from",
        default=None,
        help=(
            "i2i 起点となる前回生成画像 (ファイル) または run ディレクトリ。"
            " 指定すると先頭参照に差し込み、出力先サブフォルダ名末尾に iterN ラベルを付与する。"
        ),
    )
    parser.add_argument(
        "--revisions",
        default=None,
        help=(
            "iterate-from と併用する修正指示。';' または改行で複数項目に分割される。"
            " 例: '尻尾は元のまま; 表情だけ笑顔にして'"
        ),
    )
    args = parser.parse_args()

    paths = generate_image(
            backend="gemini",
        num=args.num,
        form=args.form,
        work_key=args.work,
        out_dir=args.out,
        count=args.count,
        scene=args.scene,
        style=args.style,
        composition=args.composition,
        background=args.background,
        iterate_from=args.iterate_from,
        revisions=parse_revisions(args.revisions),
    )
    if paths:
        print(f"\n[完了] {len(paths)} 枚の画像を生成しました。")
    else:
        print("\n[完了] 画像は生成されませんでした。")


if __name__ == "__main__":
    main()
