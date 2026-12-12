"""
pipeline/prompt_refiner.py — Stage 1: コマンド解析 + デュアル LLM プロンプト加工
Copyright © RadianN_kswg — CC BY-NC 4.0

OpenAI (GPT-4o) と Gemini (Flash) の両方でキャラデータベースに基づきプロンプトを加工する。
各モデルの強みを活かし、Stage 3 の各プロバイダに最適化されたプロンプトを生成する:
  - OpenAI 加工結果 → Stage 3/4 Adobe + 修正指示用
  - 通常の画像パイプラインは公式指定を保つ加工前の本文を使い、Gemini のテキスト加工を省く

シーン未指定時はキャラクターの特徴に合ったランダムシーンを自動生成する。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from src.utils import (  # noqa: E402
    build_dalle_prompt,
    build_gemini_prompt,
    describe_ambiguous_field_resolutions,
    extract_char_name,
)
from src.utils.dataset import generation_ai_hints, preserved_traits, work_title  # noqa: E402

_RANDOM_SCENE_SYSTEM = (
    "あなたはナンバーテールズシリーズのクリエイティブディレクターです。"
    "キャラクターのデータを基に、そのキャラクターが映えるシーン・ポーズを1つ提案してください。"
    "- 30文字以内で「〜しているシーン」「〜のポーズ」のような日本語表現で返すこと"
    "- キャラクターの形態・特徴と自然に合うシーンを選ぶこと"
    "- 単純な「立っている」は避け、行動・感情・状況が伝わる表現にする"
    "- シーン説明のみ返すこと。JSON・説明文・前置きは不要"
)


def generate_random_scene(record: dict, form: str) -> str:
    """シーン未指定時にキャラクターに合ったシーン説明をランダム生成する。

    OpenAI（GPT_MODEL）を先に使い、断られたか失敗したときだけ Gemini のテキストモデルで作る。
    Gemini の呼び出しを画像生成に回すため（2026-12-03）。
    """
    hints = generation_ai_hints(record)
    common = hints.get("common") or {}
    form_data = (hints.get("forms") or {}).get(form) or {}
    identity = ", ".join((common.get("identity_tags") or [])[:5])
    form_desc = str(form_data.get("natural_language_description", ""))[:80]
    char_name = extract_char_name(record)
    system = _RANDOM_SCENE_SYSTEM.replace("ナンバーテールズ", work_title(record))
    user_msg = (
        f"キャラクター: {char_name} / 形態: {form}\n"
        f"特徴: {identity}\n"
        f"形態概要: {form_desc}\n"
        "このキャラクターに合ったシーンを1つ提案してください:"
    )
    for name, ask in (("OpenAI", _random_scene_openai), ("Gemini", _random_scene_gemini)):
        try:
            text = ask(system, user_msg)
        except Exception as err:
            print(f"[WARN] ランダムシーン生成に失敗（{name}）: {err}")
            continue
        scene = (text or "").strip().splitlines()[0].strip() if (text or "").strip() else ""
        if scene:
            print(f"[Stage1] ランダムシーン自動生成（{name}）: {scene}")
            return scene
    return ""


def _random_scene_openai(system: str, user_msg: str) -> str:
    if not os.environ.get("OPENAI_API_KEY"):
        return ""
    from openai import OpenAI

    response = OpenAI(api_key=os.environ["OPENAI_API_KEY"]).chat.completions.create(
        model=os.environ.get("GPT_MODEL", "gpt-4o"),
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user_msg}],
        max_completion_tokens=200,
    )
    return response.choices[0].message.content or ""


def _random_scene_gemini(system: str, user_msg: str) -> str:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        return ""
    from google.genai import types as genai_types
    from src.utils.gemini_text import text_client

    response = text_client(api_key, "random_scene").models.generate_content(
        model=os.environ.get("GEMINI_TEXT_MODEL", "gemini-2.5-flash-lite"),
        contents=user_msg,
        config=genai_types.GenerateContentConfig(system_instruction=system, max_output_tokens=80),
    )
    return response.text or ""


def _system_instruction(char_name: str, form: str, series: str = "NumberTales",
                        traits: str = "ear type, tail count, hair color, eye color") -> str:
    return (
        f"You are an expert image generation prompt engineer for the {series} series character "
        f"'{char_name}' in {form} form. "
        "Optimize the given base prompt for high-quality character image generation. "
        f"CRITICAL: preserve all immutable traits — {traits}. "
        "CRITICAL: reproduce every HEX color code and its body-part assignment from the "
        "color palette section verbatim. These are the author's measured colors — never "
        "drop, reword, or substitute them with color names. "
        "CRITICAL: preserve the official number glyph shape, placement and AppearanceDetail "
        "requirements; the ban on reference-sheet captions does not ban character markings. "
        "Return ONLY the refined English prompt. No explanations, no markdown, prompt text only."
    )


def _user_message(
    base_prompt: str,
    scene: str,
    style: str,
    composition: str,
    background: str,
    costume: str = "",
) -> str:
    lines = ["Refine this image generation prompt for maximum quality:\n", base_prompt]
    extras: list[str] = []
    if costume:
        extras.append(
            f"Costume variation: {costume} "
            "(override the default outfit while keeping all immutable traits)"
        )
    if scene:
        extras.append(f"Scene/pose: {scene}")
    if style:
        extras.append(f"Art style: {style}")
    if composition:
        extras.append(f"Composition: {composition}")
    if background:
        extras.append(f"Background: {background}")
    if extras:
        lines.append("\nAdditional requirements to incorporate:\n" + "\n".join(extras))
    lines.append("\nReturn only the refined prompt:")
    return "\n".join(lines)


def refine_with_openai(
    record: dict,
    form: str,
    scene: str = "",
    style: str = "",
    composition: str = "",
    background: str = "",
    costume: str = "",
    field_overrides: dict[str, str] | None = None,
) -> str:
    """GPT-4o でプロンプトを加工して返す。失敗時はベースプロンプト (DALL-E 形式) を返す。"""
    try:
        from openai import OpenAI
    except ImportError:
        print("[WARN] openai パッケージが見つかりません。OpenAI プロンプト加工をスキップします。")
        return ""

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        print("[WARN] OPENAI_API_KEY が未設定です。OpenAI プロンプト加工をスキップします。")
        return ""

    gpt_model = os.environ.get("GPT_MODEL", "gpt-4o")
    char_name = extract_char_name(record)
    base_prompt = build_dalle_prompt(
        record, form, scene=scene, style=style,
        composition=composition, background=background,
        field_overrides=field_overrides,
    )

    client = OpenAI(api_key=api_key)
    try:
        response = client.chat.completions.create(
            model=gpt_model,
            messages=[
                {"role": "system", "content": _system_instruction(
                    char_name, form, work_title(record, "en"), preserved_traits(record, "en"))},
                {"role": "user", "content": _user_message(
                    base_prompt, scene, style, composition, background, costume)},
            ],
            max_completion_tokens=600,
        )
        result = (response.choices[0].message.content or "").strip()
        return result if result else base_prompt
    except Exception as err:
        print(f"[WARN] OpenAI プロンプト加工に失敗: {err}")
        return base_prompt


def refine_with_gemini(
    record: dict,
    form: str,
    scene: str = "",
    style: str = "",
    composition: str = "",
    background: str = "",
    costume: str = "",
    field_overrides: dict[str, str] | None = None,
) -> str:
    """Gemini テキストモデルでプロンプトを加工して返す。失敗時はベースプロンプト (Gemini 形式) を返す。"""
    prompt, _ = _refine_gemini(
        record, form, scene, style, composition, background, costume, field_overrides,
    )
    return prompt


def _refine_gemini(
    record: dict, form: str, scene: str, style: str, composition: str,
    background: str, costume: str, field_overrides: dict[str, str] | None,
    base_prompt: str | None = None,
) -> tuple[str, str]:
    try:
        from google.genai import types as genai_types
        from src.utils.gemini_text import text_client
    except ImportError:
        print("[WARN] google-genai パッケージが見つかりません。Gemini プロンプト加工をスキップします。")
        return "", "fallback_missing_sdk"

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("[WARN] GEMINI_API_KEY が未設定です。Gemini プロンプト加工をスキップします。")
        return "", "fallback_missing_key"

    text_model = os.environ.get("GEMINI_TEXT_MODEL", "gemini-2.5-flash-lite")
    char_name = extract_char_name(record)
    if base_prompt is None:
        base_prompt = build_gemini_prompt(
            record, form, scene=scene, style=style, composition=composition,
            background=background, field_overrides=field_overrides,
        )["prompt"]
    try:
        client = text_client(api_key, "prompt_refine")
        response = client.models.generate_content(
            model=text_model,
            contents=_user_message(base_prompt, scene, style, composition, background, costume),
            config=genai_types.GenerateContentConfig(
                system_instruction=_system_instruction(
                    char_name, form, work_title(record, "en"), preserved_traits(record, "en")),
                # 長い公式仕様を英訳する枠を確保する。2.5 Flash の思考も同じ枠を消費する。
                max_output_tokens=2048,
                thinking_config=(genai_types.ThinkingConfig(thinking_budget=0)
                                 if text_model in ("gemini-2.5-flash", "gemini-2.5-flash-lite") else None),
            ),
        )
        if response.candidates and response.candidates[0].finish_reason != genai_types.FinishReason.STOP:
            print(f"[WARN] Gemini プロンプト加工が未完了: {response.candidates[0].finish_reason}")
            return base_prompt, "fallback_incomplete"
        result = (response.text or "").strip()
        return (result, "refined") if result else (base_prompt, "fallback_empty")
    except Exception as err:
        print(f"[WARN] Gemini プロンプト加工に失敗: {err}")
        return base_prompt, "fallback_error"


def refine_prompt_dual(
    record: dict,
    form: str,
    scene: str = "",
    style: str = "",
    composition: str = "",
    background: str = "",
    costume: str = "",
    field_overrides: dict[str, str] | None = None,
    *,
    refine_gemini: bool = True,
) -> dict[str, str | list]:
    """公式指定を含む土台と、各サービス向けのプロンプトを返す。

    Parameters
    ----------
    costume: 衣装差分の説明（例: '黒いワンピース姿の差分'）。
             空の場合はデフォルト衣装でプロンプトを生成する。
    field_overrides: RaceType 等の曖昧フィールド（複数候補から1つ選ぶ必要があるもの）の
             明示上書き指定（例: {"RaceType": "最終的な設計目標"}）。未指定フィールドは
             シーン文脈をもとに LLM が自動判定する。

    refine_gemini: Gemini テキスト加工を記録する。描画に土台を直接使うパイプラインは省略できる。

    Returns
    -------
    {
        "openai":      str — Adobe Firefly 用 (OpenAI 加工)
        "gemini":      str — Gemini Imagen 用 (Gemini 加工)
        "base_dalle":  str — DALL-E ベースプロンプト (加工前)
        "base_gemini": str — Gemini ベースプロンプト (加工前)
        "ref_urls":    list[str] — DB 参照画像 URL
        "ref_locals":  list[str] — DB 参照画像ローカルパス
        "costume":     str — 指定衣装差分（デバッグ確認用）
        "field_overrides":  dict[str, str] — 指定された曖昧フィールド上書き（デバッグ確認用）
        "field_resolutions": dict[str, dict] — 曖昧フィールドの解決結果 (value/source/reasoning)
    }
    """
    if costume:
        print(f"[Stage1] 衣装差分指定: {costume}")

    base_dalle = build_dalle_prompt(
        record, form, scene=scene, style=style,
        composition=composition, background=background,
        field_overrides=field_overrides,
    )
    base_gemini_data = build_gemini_prompt(
        record, form, scene=scene, style=style,
        composition=composition, background=background,
        field_overrides=field_overrides,
    )
    base_gemini = base_gemini_data["prompt"]

    print(f"[Stage1] OpenAI ({os.environ.get('GPT_MODEL', 'gpt-4o')}) でプロンプトを加工中...")
    openai_prompt = refine_with_openai(
        record, form, scene=scene, style=style,
        composition=composition, background=background,
        costume=costume, field_overrides=field_overrides,
    )

    gemini_prompt, gemini_refinement = base_gemini, "skipped_base_prompt"
    if refine_gemini:
        print("[Stage1] Gemini でプロンプトを加工中...")
        gemini_prompt, gemini_refinement = _refine_gemini(
            record, form, scene=scene, style=style,
            composition=composition, background=background,
            costume=costume, field_overrides=field_overrides,
            base_prompt=base_gemini,
        )

    field_resolutions = describe_ambiguous_field_resolutions(
        record, form, scene=scene, field_overrides=field_overrides
    )

    return {
        "openai": openai_prompt or base_dalle,
        "gemini": gemini_prompt or base_gemini,
        "gemini_refinement": gemini_refinement,
        "base_dalle": base_dalle,
        "base_gemini": base_gemini,
        "ref_urls": base_gemini_data.get("reference_image_urls") or [],
        "ref_locals": base_gemini_data.get("reference_local_paths") or [],
        "costume": costume,
        "field_overrides": field_overrides or {},
        "field_resolutions": field_resolutions,
    }
