"""参照画像つきの画像生成を OpenAI (images.edit) で行う。``src.gemini.generate.generate_image`` の送り先の片方。

参照の集め方・上限・役割ラベルは Gemini と共通で、ここは送る形への変換と呼び出しだけを持つ。
"""
from __future__ import annotations

import base64
import os
import time
from io import BytesIO
from types import SimpleNamespace
from typing import Any

DEFAULT_MODEL = "gpt-image-2.6-sunburst"
MAX_IMAGES = 16  # images.edit の入力画像の上限

#: GPT Image はラフのポーズや表情を描き変え、強調線を足すことがある（2026-12-30 の描き比べ）。
KEEP_DRAWING = (
    "[描き足しの禁止]\n"
    "指示や下絵に無い効果線・強調線・記号・漫符・小物を描き足さない。\n"
)
KEEP_POSE = (
    "[ポーズの維持]\n"
    "添付のラフ・レンダー・起点画像のポーズ、手の位置、持ち物の扱い、顔と体の向き、表情を変えない。"
    "別のポーズや表情を考え直さない。指示が変更を求めるところだけは指示に従う。\n"
)


class PartTypes:
    """``_build_reference_parts`` に渡す、google-genai の types の代わり。"""

    class Part:
        @staticmethod
        def from_text(*, text: str) -> SimpleNamespace:
            return SimpleNamespace(text=text, data=None)

        @staticmethod
        def from_bytes(*, data: bytes, mime_type: str) -> SimpleNamespace:
            return SimpleNamespace(text=None, data=data, mime_type=mime_type)


def model_name() -> str:
    return os.environ.get("OPENAI_REFERENCE_MODEL", "").strip() or DEFAULT_MODEL


def quality() -> str:
    return os.environ.get("OPENAI_REFERENCE_QUALITY", "").strip() or "medium"


def build_request(prompt: str, parts: list[Any], *, has_guide: bool) -> tuple[str, list[BytesIO], list[str]]:
    """ラベルと画像の並びを、(番号と役割を足した指示, 画像ファイル, 添付の一覧) にする。"""
    images: list[BytesIO] = []
    roles: list[str] = []
    label, dropped = "", 0
    for part in parts:
        if part.text:
            label = part.text.strip("[]").split("｜", 1)[-1]
            continue
        if len(images) >= MAX_IMAGES:
            dropped += 1
        else:
            buffer = BytesIO(part.data)
            buffer.name = f"ref{len(images) + 1}.{part.mime_type.split('/')[-1]}"
            images.append(buffer)
            roles.append(f"Image {len(images)}（参照{len(images)}）: {label}")
        label = ""
    if dropped:
        print(f"[WARN] 参照画像が上限 {MAX_IMAGES} 枚を超えたので、後ろの {dropped} 枚は添付しません。")
    blocks = [prompt, KEEP_DRAWING]
    if has_guide:
        blocks.append(KEEP_POSE)
    if roles:
        blocks.insert(0, "[Input images, in the order attached]\n" + "\n".join(roles))
    return "\n\n".join(blocks), images, roles


class ImageClient:
    def __init__(self, *, api_key: str, images: list[BytesIO], timeout: float):
        from openai import OpenAI

        # SDK の自動再試行は切る（時間切れの再送で二重に課金しないため）。429 だけここで待って再試行する
        self.client = OpenAI(api_key=api_key, timeout=timeout, max_retries=0)
        self.images = images

    def generate(self, model: str, prompt: str, *, max_retries: int = 0,
                 base_delay: float = 30.0) -> tuple[bytes | None, Exception | None]:
        options = {"model": model, "prompt": prompt, "size": "1024x1024", "quality": quality(), "n": 1}
        for attempt in range(max_retries + 1):
            try:
                if self.images:
                    for image in self.images:
                        image.seek(0)
                    response = self.client.images.edit(image=self.images, **options)
                else:
                    response = self.client.images.generate(**options)
                encoded = response.data[0].b64_json
                return (base64.b64decode(encoded) if encoded else None), None
            except Exception as err:  # noqa: BLE001 — 呼び出し元が失敗として記録する
                # 残高切れ (insufficient_quota) も 429 だが、待っても戻らない
                limited = "429" in str(err) and "insufficient_quota" not in str(err)
                if not limited or attempt >= max_retries:
                    return None, err
                delay = base_delay * 2 ** attempt
                print(f"[WARN] OpenAI 429。{delay:.0f}秒後に再試行します ({attempt + 1}/{max_retries})...")
                time.sleep(delay)
        return None, None
