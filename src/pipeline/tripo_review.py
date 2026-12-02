"""Compare the first finished illustration with four synthesized views, on request."""
from __future__ import annotations

import asyncio
import base64
import json
import os
from pathlib import Path
from collections.abc import Sequence

from src.pipeline.correction_generator import _ask_openai_json
from src.utils.dataset import (
    _extract_tails_unit_texts, build_appearance_detail_block, extract_char_name,
    generation_ai_hints, record_num,
)
from src.utils.image_io import load_reference_bytes

VIEWS = ("front", "left", "back", "right")
ASPECTS = ("laterality", "pose", "tail_count", "tail_shape")
DESCRIPTION = "既定で残高10クレジット以上のとき、完成画像の先頭1枚をTripoに送り4視点を1組生成し、OpenAIで原画と照合（両方に利用料）。"


class Incomplete(ValueError):
    """4視点を照合に使えない理由。利用者向けの文面で、鍵や署名付きURLを含めない。"""


def image_data_url(path: Path) -> str:
    loaded = load_reference_bytes(path)
    if not loaded:
        raise ValueError("検査画像を読み取れません")
    raw, mime = loaded
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


async def _multiview(image: Path, report: dict) -> dict[str, str]:
    from tripo3d import TaskStatus, TripoClient

    async with TripoClient() as client:
        try:
            wallet = await client.get_balance()
        except Exception as err:
            report.update(skipped=True, reason=f"Tripo の残高を確認できません ({type(err).__name__})")
            return {}
        if wallet.balance < 10:
            report["skipped"] = True
            report["reason"] = "Tripo の利用可能残高が4視点1組に必要な10クレジット未満"
            return {}
        task_id = await client.generate_multiview_image(str(image.resolve()))
        report["task_id"] = task_id
        task = await client.wait_for_task(task_id, timeout=180)
        if task.status != TaskStatus.SUCCESS:
            # expired は生成物の期限切れ（最大7日）。failed などもタスクIDの状態だけを残す
            raise Incomplete(f"Tripoの4視点生成が {getattr(task.status, 'value', task.status)} で終了")
        urls = {view: getattr(task.output, f"{view}_view_url", None) for view in VIEWS}
        missing = [view for view, url in urls.items() if not (isinstance(url, str) and url.startswith("https://"))]
        if len(missing) == len(VIEWS):
            raise Incomplete("Tripoの4視点生成は成功扱いだが出力が空（生成物の期限切れを含む）")
        if missing:
            # 欠けた視点を確認済みにしないため、残りの視点だけで照合しない
            raise Incomplete(f"Tripoの4視点のうち {', '.join(missing)} が欠落")
        return urls


def inspect_views(original: str, views: dict[str, str], cast: list[tuple[dict, str]], scene: str) -> dict:
    specs = {}
    for i, (record, form) in enumerate(cast, 1):
        hints = generation_ai_hints(record)
        specs[str(i)] = {
            "id": record_num(record), "name": extract_char_name(record), "form": form,
            "traits": (hints.get("common") or {}).get("immutable_traits"),
            "form_tags": ((hints.get("forms") or {}).get(form) or {}).get("ai_tags"),
            "appearance": build_appearance_detail_block(record, form),
            "tails": _extract_tails_unit_texts(record)[0],
        }
    system = (
        "完成した原画を検査する。後続のTripoの視点は同じ原画から推定した補助画像。"
        "原画で判読できる特徴だけを公式仕様・依頼と照合する。画面の左右と人物自身の左右を区別。"
        "隠れ、根元の重なり、仕様不足、人物の取り違え、補助画像だけで見えた部位はunverified。"
        "原画に見える尾の先端の数と、尾の付け根・分岐の構造は別々に判定する。"
        "各人物について laterality（左右）、pose（姿勢）、tail_count（本数）、tail_shape（形状・分岐）を報告。"
        'JSON形式は {"1":{"laterality":{"status":"consistent|mismatch|unverified","evidence":"日本語の根拠"},'
        '"pose":{...},"tail_count":{...},"tail_shape":{...}}}。人物キーは提示した順番。全項目必須。'
    )
    content = [{"type": "text", "text": f"依頼: {scene}\n公式仕様: {json.dumps(specs, ensure_ascii=False)}"}]
    images = {"原画": original, **{view: views[view] for view in VIEWS}}
    for label, url in images.items():
        content.extend([{"type": "text", "text": label}, {"type": "image_url", "image_url": {"url": url}}])
    reply = _ask_openai_json(system, content, max_tokens=1000 * len(cast))
    return _review_result(reply, specs)


def _review_result(reply: dict, specs: dict) -> dict:
    if not specs or not isinstance(reply, dict) or reply.keys() != specs.keys():
        raise ValueError("検査結果の人物が揃っていません")
    findings = []
    states = set()
    for key, spec in specs.items():
        checks = reply[key]
        if not isinstance(checks, dict) or checks.keys() != set(ASPECTS):
            raise ValueError("構造検査の項目が揃っていません")
        normalized = {}
        for aspect, check in checks.items():
            if (not isinstance(check, dict) or check.get("status") not in ("consistent", "mismatch", "unverified")
                    or not isinstance(check.get("evidence"), str) or not check["evidence"].strip()):
                raise ValueError("構造検査の判定または根拠がありません")
            status = check["status"]
            if aspect in ("tail_count", "tail_shape"):
                # Real 57 replay: the model claimed that occluded tail roots were visible.
                normalized[aspect] = {"status": "unverified", "model_status": status,
                                      "model_observation": check["evidence"],
                                      "reason": "生成視点が補った尾と原画に見える尾の区別には原画の目視確認が必要"}
            else:
                normalized[aspect] = {"status": status, "evidence": check["evidence"]}
            states.add(normalized[aspect]["status"])
        findings.append({"id": spec["id"], "name": spec["name"], "checks": normalized})
    # Tail observations always require an independent check of the original.
    assessment = "mismatch" if "mismatch" in states else "unverified"
    return {"status": "reviewed", "assessment": assessment, "characters": findings}


def check_first_final(paths: Sequence[Path | str], run_dir: Path, cast: list[tuple[dict, str]], scene: str) -> dict:
    report = {"status": "unverified", "inspector_model": os.environ.get("GPT_MODEL", "gpt-4o")}
    if not paths:
        return {**report, "reason": "完成画像がありません"}
    image = Path(paths[0])
    report["image"] = os.path.relpath(image, run_dir).replace(os.sep, "/")
    for key in ("TRIPO_API_KEY", "OPENAI_API_KEY"):
        if not os.environ.get(key):
            return {**report, "skipped": True, "reason": f"{key} が未設定"}
    step = "原画の読込"
    try:
        original = image_data_url(image)
        step = "Tripoの4視点生成"
        views = asyncio.run(_multiview(image, report))
        if not views:
            return report
        step = "原画と4視点の照合"
        report.update(inspect_views(original, views, cast, scene))
    except Incomplete as exc:
        report["reason"] = str(exc)
    except Exception as exc:
        # SDK errors can contain temporary signed URLs. Store only the stage, exception type and Tripo's numeric code.
        code = getattr(exc, "code", None)
        detail = type(exc).__name__ + (f", code {code}" if isinstance(code, int) else "")
        hint = "（4視点のURL失効を含む）" if step == "原画と4視点の照合" else ""
        report["reason"] = f"{step}が未完了{hint} ({detail})"
    return report
