"""
openai/generate.py — OpenAI DALL-E 3 / GPT-4o を使ったキャラクター画像生成スクリプト
Copyright © RadianN_kswg — CC BY-NC 4.0

使用方法:
    # DALL-E 3 で画像生成
    python -m src.openai.generate --num 57 --form corefolder

    # GPT-4o でプロンプト補助（テキスト出力）
    python -m src.openai.generate --num 57 --mode prompt-assist

保存先:
    実行ごとに ``{OUTPUT_BASE_DIR}/{YYYYMMDD_HHMMSS}_openai_{form}_num{NNN}/`` を作成し、
    過去の生成結果が上書きされないようにします。``--out`` でベースを上書き可能。

必要な環境変数 (.env):
    OPENAI_API_KEY   — OpenAI Platform の API キー
    DALLE_MODEL      — 使用モデル (デフォルト: dall-e-3)
    GPT_MODEL        — 使用モデル (デフォルト: gpt-4o)
    OUTPUT_BASE_DIR  — 出力ベースディレクトリ (デフォルト: output)
"""

from __future__ import annotations

import argparse
import base64
import mimetypes
import os
import sys
import urllib.request
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv()

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from src.utils.dataset import (  # noqa: E402
    IMAGE_TEXT_POLICY, _build_number_print_block, build_appearance_detail_block, is_detail_reference,
    is_tails_unit_reference,
    resolve_badge,
    resolve_target,
)

from src.utils import content_policy, gemini_usage, reference_allowlist  # noqa: E402
from src.utils import (  # noqa: E402
    apply_generation_gate,
    build_dalle_prompt,
    build_run_output_dir,
    collect_record_capabilities,
    collect_reference_images,
    finalize_run_logs,
    find_character,
    format_num,
    initialize_run_logs,
    next_iteration_label,
    parse_revisions,
    resolve_iterate_source,
    save_image_bytes,
)


def _local_image_to_data_url(path: str) -> str | None:
    p = Path(path)
    if not p.exists() or not p.is_file():
        return None
    # 2026-08-29: 巨大画像 (catalog 等) は共有ガードで縮小してから data URL 化する。
    from src.utils.image_io import load_reference_bytes

    loaded = load_reference_bytes(p)
    if loaded is None:  # 壊れ画像はスキップ
        return None
    raw, mime = loaded
    encoded = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{encoded}"


MAX_EDIT_IMAGES = 16  # images.edit に渡せる入力画像の上限 (修正対象も含む)
_DETAIL_ROLES = {
    "numbermark": "official close-up of the number mark: match its glyph shape and orientation",
    "halo": "official close-up of the halo: match its shape and structure",
    "wing": "official close-up of the wings: match their shape and structure",
}


def _edit_reference_role(path: str, *, target: bool = False) -> str:
    """images.edit に添付した 1 枚の役割。画像の番号と組にしてプロンプトに書く。"""
    if target:
        return "EDIT TARGET. Edit this image and keep everything the instructions below do not mention."
    if is_tails_unit_reference(path):
        return ("official close-up of the tails: match the count, bundles, branching and tip colours. "
                "Drawn from behind, so the right side of this image is the character's own right.")
    if is_detail_reference(path):
        folder = Path(path).parent.name.lower()
        return _DETAIL_ROLES.get(folder, "official close-up of a design part: match its shape and structure") + "."
    return ("official character design: the reference for face, hair, eyes, ears, outfit and colours. "
            "Do not copy its pose, composition or background.")


def _edit_reference_block(attached: list[dict[str, str]]) -> str:
    """実際に添付した順の「Image N: 役割」。読めずに外した画像は番号に数えない。"""
    return "\n".join([
        "[Input images, in the order attached]",
        *(f"Image {i}: {item['role']}" for i, item in enumerate(attached, start=1)),
        "Official images are for checking the design only. If the instructions below ask for a different outfit, "
        "state or prop, follow the instructions. Do not paste close-ups, captions or labels into the picture.",
    ])


def _load_edit_images(paths: list[str], iterate_source: Path | None) -> tuple[list[Any], list[dict[str, str]]]:
    """images.edit へ渡す画像と、その並びどおりの記録 ({path, role}) を返す。読めない画像は両方から外す。

    修正対象が読めないときは ValueError にする (公式画を修正対象と取り違えて編集させない)。
    """
    from io import BytesIO

    from src.utils.image_io import MIME_TO_EXTENSION, load_reference_bytes

    limit = min(MAX_EDIT_IMAGES, 4 + sum(is_detail_reference(p) for p in paths))  # 部位図に専用枠
    files: list[Any] = []
    attached: list[dict[str, str]] = []
    for path in paths:
        target = iterate_source is not None and path == str(iterate_source)
        # 2026-08-29: 巨大画像 (catalog 等) は共有ガードで縮小してから投入する。
        loaded = load_reference_bytes(path, strict=True)
        if loaded is None:  # 壊れ画像はスキップ
            if target:
                raise ValueError(f"修正対象の画像を読めません: {path}")
            continue
        data, mime = loaded
        buffer = BytesIO(data)
        buffer.name = Path(path).stem + MIME_TO_EXTENSION.get(mime, ".png")
        files.append(buffer)
        attached.append({"path": path, "role": _edit_reference_role(path, target=target)})
        if len(files) >= limit:
            break
    return files, attached


def generate_image_dalle(
    num: int,
    form: str = "corefolder",
    work_key: str = "#Works_NumberTales",
    out_dir: str | None = None,
    size: str = "1024x1024",
    scene: str = "",
    style: str = "",
    composition: str = "",
    background: str = "",
    iterate_from: str | None = None,
    revisions: list[str] | None = None,
    prompt_override: str | None = None,
    model: str | None = None,
) -> Path | None:
    """DALL-E 3 / gpt-image-1 でキャラクター画像を生成して保存する。

    Parameters
    ----------
    num:      キャラクター番号
    form:     形態 ("corefolder" または "humanoid")
    work_key: 作品キー
    out_dir:  出力ベースディレクトリ (None の場合は環境変数
              ``OUTPUT_BASE_DIR`` → ``OUTPUT_DIR`` → ``output`` を使用)。
              実際の保存先はその配下に
              ``{YYYYMMDD_HHMMSS}_openai_{form}_num{NNN}/`` を切る。
    size:     画像サイズ ("1024x1024" / "1792x1024" / "1024x1792")
    model:    モデル名を直接指定する場合に使用。省略時は DALLE_MODEL 環境変数を参照。

    Returns
    -------
    保存したファイルパス (失敗時は None)
    """
    try:
        from openai import OpenAI
    except ImportError:
        sys.exit(
            "[ERROR] openai がインストールされていません。\n"
            "  pip install openai  を実行してください。"
        )

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        sys.exit("[ERROR] OPENAI_API_KEY が設定されていません。.env を確認してください。")

    model = model or os.environ.get("DALLE_MODEL", "dall-e-3")
    requested_quality = os.environ.get("OPENAI_IMAGE_QUALITY", "standard")

    # iterate-from を解決して suffix を決める。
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
        provider="openai",
        num=num,
        form=form,
        base_dir=out_dir,
        suffix=iter_label,
        date_group=out_dir is None,
    )
    print(f"[INFO] 出力先: {output_dir}")

    record = find_character(num, work_key)
    if record is None:
        sys.exit(f"[ERROR] キャラクター #{num} ({work_key}) が見つかりません。")

    # AI 学習/生成オプトアウト・ゲート（権利軸=中止、充填軸=警告のうえ続行）
    proceed, ai_gate = apply_generation_gate(record, usage="image", num=num, printer=print)
    if not proceed:
        return None

    prompt_text = prompt_override or build_dalle_prompt(
        record,
        form,
        scene=scene,
        style=style,
        composition=composition,
        background=background,
        revisions=revision_items or None,
    )
    for spec in (_build_number_print_block(record, form), build_appearance_detail_block(record, form)):
        if spec and spec not in prompt_text:
            prompt_text += "\n" + spec
    if IMAGE_TEXT_POLICY not in prompt_text:
        prompt_text += "\n" + IMAGE_TEXT_POLICY
    content_block = content_policy.prompt_block(content_policy.restriction_for(record))
    if content_block and content_block not in prompt_text:
        prompt_text += "\n" + content_block
    prompt_text = reference_allowlist.filter_prompt(prompt_text)
    references = collect_reference_images(record, form=form)

    # iterate-from の起点画像を参照ローカルの先頭に差し込む。
    if iterate_source_path is not None:
        iterate_path_str = str(iterate_source_path)
        local_list = list(references.get("local_paths") or [])
        if iterate_path_str in local_list:
            local_list.remove(iterate_path_str)
        local_list.insert(0, iterate_path_str)
        references["local_paths"] = local_list

    # gpt-image 系はローカル参照画像があれば images.edit で投入する。読み込みはログより先に済ませ、
    # 実際に添付した並びの番号と役割を prompt.txt / run_meta.json にもそのまま残す。
    open_files: list[Any] = []
    attached: list[dict[str, str]] = []
    load_error: Exception | None = None
    if model.startswith("gpt-image") and references["local_paths"]:
        try:
            open_files, attached = _load_edit_images(references["local_paths"], iterate_source_path)
            if not attached and any(Path(p).is_file() for p in references["local_paths"]):
                raise ValueError("参照ローカル画像が全て読めませんでした (壊れ画像)")
        except (OSError, ValueError) as err:
            load_error = err
    if attached:
        prompt_text = _edit_reference_block(attached) + "\n\n" + prompt_text

    print(f"[INFO] キャラクター: {record['data'].get('Name_JP') or record['data'].get('Name') or num} / 形態: {form}")
    print(f"[INFO] モデル: {model} / サイズ: {size}")
    print(
        f"[INFO] 参照画像候補: URL {len(references['urls'])}件 / "
        f"ローカル {len(references['local_paths'])}件"
    )

    log_paths = initialize_run_logs(
        output_dir,
        provider="openai",
        num=num,
        form=form,
        work_key=work_key,
        model=model,
        prompt_text=prompt_text,
        meta={
            "mode": "dalle",
            "size": size,
            "quality_requested": requested_quality,
            "reference_urls": references["urls"],
            "reference_local_paths": references["local_paths"],
            "attached_references": attached,
            "character_name": record["data"].get("Name_JP") or record["data"].get("Name") or str(num),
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
            "content_restrictions": content_policy.restriction_for(record),
            # この呼び出しは画像の内容を検査しない（パイプラインは Stage 4/5 で検査する）。未検査であることを残す
            "content_review": content_policy.verdict([], [content_policy.restriction_for(record)]),
        },
    )
    print(f"[INFO] ログ: {log_paths['meta']}")

    client = OpenAI(api_key=api_key)

    quality = requested_quality
    if model.startswith("gpt-image") and quality == "standard":
        quality = "medium"

    out_path = output_dir / f"num{format_num(num)}_{form}_dalle.png"

    use_image_edit = bool(attached) or load_error is not None
    api_mode = "images.edit" if use_image_edit else "images.generate"
    print(f"[INFO] OpenAI API: {api_mode}")

    try:
        try:
            if load_error is not None:
                raise load_error
            usage = gemini_usage.current()
            if usage is not None and not usage.reserve_image_call():
                finalize_run_logs(
                    output_dir,
                    status="failed",
                    results=[{"file": str(out_path.name), "status": "skipped_limit"}],
                    errors=[{"messages": ["画像呼び出しの上限に達したため生成しませんでした。"]}],
                    extra={"quality": quality, "api_mode": api_mode},
                )
                return None
            if use_image_edit:
                image_arg = open_files[0] if len(open_files) == 1 else open_files
                print(
                    f"[INFO] images.edit に参照画像 {len(open_files)} 件を投入: "
                    + ", ".join(Path(item["path"]).name for item in attached)
                )
                response = client.images.edit(
                    model=model,
                    image=image_arg,
                    prompt=prompt_text,
                    size=size,
                    quality=quality,
                    n=1,
                )
            else:
                response = client.images.generate(
                    model=model,
                    prompt=prompt_text,
                    size=size,
                    quality=quality,
                    n=1,
                )
        except Exception as err:
            print(f"[ERROR] OpenAI 画像生成 API に失敗: {err}")
            finalize_run_logs(
                output_dir,
                status="failed",
                results=[{"file": str(out_path.name), "status": "failed"}],
                errors=[{"messages": [str(err)]}],
                extra={"quality": quality, "api_mode": api_mode},
            )
            return None
    finally:
        for f in open_files:
            try:
                f.close()
            except Exception:
                pass

    first = response.data[0]
    img_b64 = getattr(first, "b64_json", None)
    img_url = getattr(first, "url", None)

    if img_b64:
        # 実体 MIME を見て拡張子を合わせる (他モデルとの互換のため)
        out_path = save_image_bytes(base64.b64decode(img_b64), out_path)
    elif img_url:
        with urllib.request.urlopen(img_url) as resp:  # noqa: S310 (信頼済 OpenAI URL)
            raw = resp.read()
        out_path = save_image_bytes(raw, out_path)
    else:
        print("[WARN] 画像データ (url/b64_json) が空でした。")
        finalize_run_logs(
            output_dir,
            status="failed",
            results=[{"file": str(out_path.name), "status": "failed"}],
            errors=[{"messages": ["画像データ (url/b64_json) が空"]}],
            extra={"quality": quality, "api_mode": api_mode},
        )
        return None

    print(f"[OK] 保存: {out_path}")
    finalize_run_logs(
        output_dir,
        status="ok",
        results=[{"file": str(out_path.name), "status": "ok"}],
        errors=[],
        extra={"quality": quality, "api_mode": api_mode},
    )
    return out_path


def assist_prompt_gpt(
    num: int,
    form: str = "corefolder",
    work_key: str = "#Works_NumberTales",
    user_scene: str = "",
    out_dir: str | None = None,
) -> str:
    """GPT-4o でプロンプトの改善提案を得る。

    Parameters
    ----------
    num:        キャラクター番号
    form:       形態
    work_key:   作品キー
    user_scene: 追加で描きたいシーンの説明 (任意)
    out_dir:    出力ベースディレクトリ (省略時は ``OUTPUT_BASE_DIR``)。
                配下に ``{ts}_openai_{form}_num{NNN}_prompt-assist/`` を作り、
                プロンプト・GPT応答・メタを保存する。

    Returns
    -------
    GPT-4o からの改善提案テキスト
    """
    try:
        from openai import OpenAI
    except ImportError:
        sys.exit("[ERROR] openai がインストールされていません。")

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        sys.exit("[ERROR] OPENAI_API_KEY が設定されていません。")

    gpt_model = os.environ.get("GPT_MODEL", "gpt-4o")

    num, form, work_key = resolve_target(num, form, work_key)  # バッジ → Num / 他作品は humanoid
    record = find_character(num, work_key)
    if record is None:
        sys.exit(f"[ERROR] キャラクター #{num} ({work_key}) が見つかりません。")

    # AI 学習/生成オプトアウト・ゲート（テキスト用途。権利軸=中止、充填軸=警告のうえ続行）
    proceed, ai_gate = apply_generation_gate(record, usage="text", num=num, printer=print)
    if not proceed:
        return ""

    base_prompt = build_dalle_prompt(record, form)
    char_name = record["data"].get("Name_JP") or record["data"].get("Name") or f"#{num}"
    references = collect_reference_images(record, form=form)

    output_dir = build_run_output_dir(
        provider="openai",
        num=num,
        form=form,
        base_dir=out_dir,
        suffix="prompt-assist",
        date_group=out_dir is None,
    )
    print(f"[INFO] prompt-assist 出力先: {output_dir}")

    log_paths = initialize_run_logs(
        output_dir,
        provider="openai",
        num=num,
        form=form,
        work_key=work_key,
        model=gpt_model,
        prompt_text=base_prompt,
        meta={
            "mode": "prompt-assist",
            "user_scene": user_scene,
            "character_name": char_name,
            "reference_urls": references["urls"][:3],
            "reference_local_paths": references["local_paths"][:3],
            "ai_training_gate": ai_gate,
        },
    )
    print(f"[INFO] ログ: {log_paths['meta']}")

    system_message = (
        "あなたは画像生成プロンプトの専門家です。"
        "ナンバーテールズシリーズのキャラクターデータを元に、"
        "DALL-E 3 向けに最適化された自然文プロンプトを提案してください。"
        "外見不変要素（耳・尻尾の本数・髪色・瞳色）は必ず維持してください。"
        "可能な限り添付された参照画像と作風を合わせてください。"
    )

    user_message = (
        f"キャラクター「{char_name}」の {form} 形態のプロンプトを改善してください。\n\n"
        "添付した創作DBの既存画像を優先参照し、画風と特徴の一貫性を高めてください。\n\n"
        f"[ベースプロンプト]\n{base_prompt}\n"
    )
    if user_scene:
        user_message += f"\n[描きたいシーン・追加要素]\n{user_scene}"

    user_content: list[dict[str, object]] = [{"type": "text", "text": user_message}]
    response_input_parts: list[dict[str, object]] = [{"type": "input_text", "text": user_message}]

    for url in [u for u in references["urls"] if reference_allowlist.allowed_url(u)][:3]:
        user_content.append({"type": "image_url", "image_url": {"url": url}})
        response_input_parts.append({"type": "input_image", "image_url": url})

    for local_path in references["local_paths"][:3]:
        data_url = _local_image_to_data_url(local_path)
        if data_url:
            user_content.append({"type": "image_url", "image_url": {"url": data_url}})
            response_input_parts.append({"type": "input_image", "image_url": data_url})

    print(
        f"[INFO] prompt-assist 参照画像投入: URL {min(len(references['urls']), 3)}件 / "
        f"ローカル {sum(1 for p in references['local_paths'][:3] if Path(p).exists())}件"
    )

    client = OpenAI(api_key=api_key)
    result = ""

    def _local_fallback_prompt() -> str:
        ref_urls = "\n".join(f"- {u}" for u in references["urls"][:3]) or "- (なし)"
        scene_block = user_scene.strip() or "既存デザインに寄せた自然な立ち姿"
        return (
            "[fallback] OpenAI応答が取得できなかったため、ローカル補助案を返します。\n\n"
            "このキャラクターを描いてください。\n\n"
            "[参照画像URL]\n"
            f"{ref_urls}\n\n"
            f"[形態]\n{form}\n\n"
            "[追加シーン]\n"
            f"{scene_block}\n\n"
            "[重要ルール]\n"
            "- 既存画像の顔立ち・髪型・配色を優先\n"
            "- 耳・尻尾本数・髪色・瞳色は不変\n"
            "- corefolder 指定時は装備要素を維持し、humanoid寄せを避ける\n\n"
            "[ベースプロンプト]\n"
            f"{base_prompt}"
        )

    try:
        resp = client.responses.create(
            model=gpt_model,
            instructions=system_message,
            input=[{"role": "user", "content": response_input_parts}],
            max_output_tokens=1024,
        )
        result = (getattr(resp, "output_text", None) or "").strip()
    except Exception as err:
        print(f"[WARN] responses API 失敗: {err} / chat.completions へフォールバック")

    if not result or result.strip().lower().startswith("i'm sorry"):
        response = client.chat.completions.create(
            model=gpt_model,
            messages=[
                {"role": "system", "content": system_message},
                {"role": "user", "content": user_content},
            ],
            max_completion_tokens=1024,
        )
        result = (response.choices[0].message.content or "").strip()

    if not result or result.strip().lower().startswith("i'm sorry"):
        result = _local_fallback_prompt()

    response_path = output_dir / "gpt_response.md"
    response_path.write_text(result, encoding="utf-8")
    print(f"[OK] GPT応答を保存: {response_path}")
    finalize_run_logs(
        output_dir,
        status="ok" if result else "failed",
        results=[{"file": response_path.name, "status": "ok" if result else "failed"}],
        errors=[],
    )

    return result


def main() -> None:
    parser = argparse.ArgumentParser(
        description="OpenAI (DALL-E 3 / GPT-4o) でナンバーテールズキャラクター画像を生成・プロンプト補助します。"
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
            "実際は配下に {YYYYMMDD_HHMMSS}_openai_{form}_num{NNN}/ を作って保存します。"
        ),
    )
    parser.add_argument(
        "--mode",
        choices=["dalle", "prompt-assist"],
        default="dalle",
        help="実行モード: dalle=画像生成, prompt-assist=プロンプト改善提案",
    )
    parser.add_argument(
        "--size",
        choices=["1024x1024", "1792x1024", "1024x1792"],
        default="1024x1024",
        help="DALL-E 3 画像サイズ",
    )
    parser.add_argument("--scene", default="", help="シーン/ポーズ説明。dalle モードでは生成プロンプト末尾に追加、prompt-assist モードでは改善提案の入力として使われる。")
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
            " dalle モード (gpt-image-1) では images.edit の先頭参照に差し込み、"
            " 出力サブフォルダ末尾に iterN ラベルを付与する。"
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

    if args.mode == "dalle":
        path = generate_image_dalle(
            num=args.num,
            form=args.form,
            work_key=args.work,
            out_dir=args.out,
            size=args.size,
            scene=args.scene,
            style=args.style,
            composition=args.composition,
            background=args.background,
            iterate_from=args.iterate_from,
            revisions=parse_revisions(args.revisions),
        )
        if path:
            print(f"\n[完了] 画像を生成しました: {path}")
    else:
        result = assist_prompt_gpt(
            num=args.num,
            form=args.form,
            work_key=args.work,
            user_scene=args.scene,
            out_dir=args.out,
        )
        print("\n[GPT-4o プロンプト改善提案]\n")
        print(result)


if __name__ == "__main__":
    main()
