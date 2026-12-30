"""3段の生成経路（Issue #119）: 準備 → 清書の候補 → 検査・選択・修正1回。

5段（Stage 1〜5）と比べるための経路。既定は5段のままで、prompt-pack の ``run.route: three_stage`` を
指定したときだけ通る。受け付けるのは pack から実行する単体・人型・完成画像 1 枚だけで、外れた指定は
5段へ自動で振り替えずに止める（比較の組が崩れないように）。

  準備:   DB から決まるプロンプト（OpenAI のプロンプト加工を省く）と、公式画の観察（キャッシュを使う）
  候補:   画像の送り先の設定に従って清書を candidate_count 枚（2〜3）。ラフと Stage 4 の修正を経ない
  選択:   候補を清書と同じ検査 (final_review._inspect) にかけ、出せる・検査済み・重い指摘が少ない・
          指摘が少ない、の順で 1 枚を選ぶ
  修正:   選んだ 1 枚に指摘があれば 1 回だけ直す（部分修正か描き直し）。指摘が残れば manual_fix/ に
          退避して Canva に回さない。禁止事項が残れば出さない
"""

from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path
from typing import Any, Callable

from src.pipeline import final_review
from src.utils import content_policy
from src.utils.dataset import record_num

FIVE_STAGE = "five_stage"
THREE_STAGE = "three_stage"
ROUTES = (FIVE_STAGE, THREE_STAGE)

CANDIDATE_COUNT_MIN = 2
CANDIDATE_COUNT_MAX = 3
CANDIDATE_COUNT_DEFAULT = 3

#: 選択で重く見る指摘の区分（final_review._category）。人物の数や取り違えは 1 回の修正で直りにくい
HEAVY_CATEGORIES = ("体数", "重複", "取り違え", "蛇足")

CLEAN_COPY_HEADER = (
    "[3段生成 — 清書を直接描く]\n"
    "- ラフではなく完成画像（清書）として描く。線を整え、塗りまで仕上げる\n"
    "- 作風・線画・塗り・配色は、添付の DB 公式参照画像（作者の設定画・公式イラスト）に合わせる\n"
    "- 形態・番号・固有アクセサリなど、キャラクターを見分ける要素を最優先で守る\n"
    "- 補助線・説明文・枠を描かない\n\n"
)

_REDRAW_LABEL = "修正前の清書。構図とポーズだけを借り、指摘された問題を直す。線・塗り・配色は公式参照に合わせる。"


def candidate_count_or_default(count: int | None) -> int:
    if count is None:
        return CANDIDATE_COUNT_DEFAULT
    if isinstance(count, bool) or not isinstance(count, int) \
            or not CANDIDATE_COUNT_MIN <= count <= CANDIDATE_COUNT_MAX:
        raise ValueError(f"3段の候補の枚数 (candidate_count) は {CANDIDATE_COUNT_MIN}〜{CANDIDATE_COUNT_MAX} "
                         f"の整数にしてください: {count!r}")
    return count


def check_acceptance(*, route: str, form: str, from_pack: bool, iterate_from: str | None = None,
                     images: Any = None, revisions: Any = None, costume: str = "",
                     final_count: int | None = None, candidate_count: int | None = None) -> int | None:
    """経路の指定を検証する。3段なら候補の枚数を、5段なら None を返す。受け付けない指定は ValueError。"""
    if route not in ROUTES:
        raise ValueError(f"生成の経路 (route) は {' か '.join(ROUTES)} にしてください: {route!r}")
    if route == FIVE_STAGE:
        if candidate_count is not None:
            raise ValueError("候補の枚数 (candidate_count) は route: three_stage のときだけ使えます。")
        return None
    problems = []
    if not from_pack:
        problems.append("prompt-pack からの実行ではない")
    if form != "humanoid":
        problems.append(f"形態が人型 (humanoid) ではない（{form}）")
    if iterate_from or images:
        problems.append("起点の絵か入力画像がある")
    if revisions:
        problems.append("修正指示がある")
    if costume:
        problems.append("自由な衣装の指定がある")
    if final_count not in (None, 1):
        problems.append(f"完成画像が 1 枚ではない（final_count: {final_count}）")
    if problems:
        raise ValueError("3段の経路では受け付けない指定です: " + "、".join(problems)
                         + "。5段で実行するときは pack の run.route を five_stage にするか省いてください。")
    return candidate_count_or_default(candidate_count)


def plan(candidates: int) -> dict:
    """dry-run 用: 3段の段取りと、呼び出しの回数の目安。"""
    from src.gemini.generate import image_backend

    backend = image_backend()
    return {
        "route": THREE_STAGE,
        "image_backend": backend,
        "candidate_count": candidates,
        "final_count": 1,
        "steps": [
            "準備: DB から決まるプロンプト（OpenAI のプロンプト加工なし）と、公式画の観察（キャッシュを使う）",
            f"候補: {backend} で清書を {candidates} 枚",
            "選択: 候補ごとに清書と同じ検査をして 1 枚を選ぶ",
            "修正: 指摘があれば 1 回だけ直し、残れば manual_fix/ に退避（Canva に回さない）",
        ],
        "expected_calls": {
            f"{backend}_images": {"min": candidates, "max": candidates + 1},
            "openai_observation": "公式画の観察 0〜1 回（キャッシュに命中すれば 0）",
            "openai_inspection": f"候補 {candidates} 枚と修正後 1 枚の検査（1 枚につき観察・数え上げ・本人の検査）",
        },
    }


def deterministic_prompts(record: dict, form: str, *, scene: str, style: str, composition: str,
                          background: str, field_overrides: dict[str, str] | None) -> dict:
    """5段の refine_prompt_dual と同じ形の dict を、OpenAI のプロンプト加工なしで作る。

    5段も Gemini には加工前の土台 (base_gemini) を渡している（refine_gemini=False）。3段は、OpenAI 用の加工
    （ラフの OpenAI 生成にだけ使う）を省く。曖昧フィールドの解決は5段と同じにして、比べる条件をそろえる。
    """
    from src.utils.dataset import build_gemini_prompt, describe_ambiguous_field_resolutions

    data = build_gemini_prompt(record, form, scene=scene, style=style, composition=composition,
                               background=background, field_overrides=field_overrides)
    return {
        "openai": "", "gemini": data["prompt"], "gemini_refinement": "skipped_three_stage",
        "base_dalle": "", "base_gemini": data["prompt"],
        "ref_urls": data.get("reference_image_urls") or [],
        "ref_locals": data.get("reference_local_paths") or [],
        "costume": "", "field_overrides": field_overrides or {},
        "field_resolutions": describe_ambiguous_field_resolutions(
            record, form, scene=scene, field_overrides=field_overrides),
    }


def _generate(record: dict, form: str, work_key: str, out_dir: Path, prompt: str, **extra: Any) -> list[Path]:
    from src.gemini.generate import generate_image

    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        return generate_image(num=record_num(record), form=form, work_key=work_key, out_dir=str(out_dir),
                              count=1, prompt_override=prompt, **extra)
    except SystemExit as err:
        print(f"[WARN] 3段: {err}")
    except Exception as err:  # noqa: BLE001 — 1 枚の失敗で候補全体を止めない
        print(f"[WARN] 3段: {type(err).__name__}: {err}")
    return []


def generate_candidates(record: dict, form: str, work_key: str, out_dir: Path, prompt: str, count: int,
                        generate: Callable[..., list[Path]] = _generate) -> list[tuple[int, Path]]:
    """候補を1枚ずつ生成し、成功した画像に試行順を添える。"""
    sleep = float(os.environ.get("GEMINI_IMAGE_SLEEP", "6"))
    paths: list[tuple[int, Path]] = []
    for attempt in range(1, count + 1):
        if attempt > 1:
            time.sleep(sleep)
        print(f"[3段-候補] ({attempt}/{count}) 清書を生成中...")
        # 生成器は秒単位で出力名を付けるので、同じ秒の候補も試行番号で分ける。
        candidates = generate(record, form, work_key, out_dir / f"{attempt:02d}", CLEAN_COPY_HEADER + prompt)
        paths.extend((attempt, path) for path in candidates)
    return paths


def heavy_count(report: final_review.FinalReview) -> int:
    return sum(n for (_, category), n in report.counts.items()
               if category in HEAVY_CATEGORIES or content_policy.is_violation(category))


def rank(report: final_review.FinalReview, judged: dict) -> tuple[int, int, int, int]:
    """小さいほど良い: 出せない → 検査が未完了 → 重い指摘の数 → 指摘の数。"""
    return (0 if content_policy.releasable(judged) else 1, 0 if report.complete else 1,
            heavy_count(report), len(report.reasons))


def _selection_reason(row: dict, rows: list[dict]) -> str:
    report = row["report"]
    others = len(rows) - 1
    parts = ["内容判定で出せる" if content_policy.releasable(row["judged"]) else "出せる候補が無い",
             "検査済み" if report.complete else "検査は未完了",
             f"重い指摘 {heavy_count(report)} 件", f"指摘 {len(report.reasons)} 件"]
    return "、".join(parts) + (f"（ほかの候補 {others} 枚より上位、同順なら先に生成した方）" if others else "")


def _cache_hit(pipeline_dir: Path) -> bool | None:
    meta = pipeline_dir / "stage2_db" / "design_reference" / "run_meta.json"
    try:
        saved = json.loads(meta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return (saved.get("observation_cache") or {}).get("hit")


def run(record: dict, form: str, *, char_spec: dict, prompts: dict, pipeline_dir: Path, work_key: str,
        scene: str, skip_canva: bool, candidates: int, log: dict,
        generate: Callable[..., list[Path]] = _generate,
        inspect: Callable[..., tuple] = final_review._inspect) -> dict:
    """候補の生成から仕上げまで。結果は {"candidates", "all", "canva", "manual_fix", "outcome"}。

    記録は ``log`` に final_review と同じ項目（stage5_*）と ``three_stage`` を書く。
    """
    from src.pipeline.final_generator import finish_canva

    started = time.monotonic()
    timings: dict[str, float] = {}
    stage_dir = pipeline_dir / "stage5_final"
    member = final_review.Member(record, form, char_spec, prompts)
    record_log: dict[str, Any] = {"route": THREE_STAGE, "candidate_count": candidates,
                                  "observation_cache_hit": _cache_hit(pipeline_dir)}
    log["three_stage"] = record_log

    def key(path: Path) -> str:
        return final_review.run_key(path, pipeline_dir)

    paths = generate_candidates(record, form, work_key, stage_dir / "candidates", prompts["base_gemini"],
                                candidates, generate)
    timings["candidates"] = round(time.monotonic() - started, 1)
    if not paths:
        record_log.update(outcome="failed", seconds=timings)
        return {"candidates": [], "all": [], "canva": [], "manual_fix": [], "outcome": "failed"}

    restrictions = [content_policy.restriction_for(record)]
    rows = []
    for attempt, path in paths:
        report, inspection = inspect(path, [member], None, scene, None)
        judged = content_policy.verdict(list(inspection["members"].values()), restrictions)
        rows.append({"attempt": attempt, "path": path, "report": report, "inspection": inspection, "judged": judged})
    for row in rows:
        log.setdefault("stage5_inspection", {})[key(row["path"])] = row["inspection"]
    chosen = min(rows, key=lambda row: (rank(row["report"], row["judged"]), row["attempt"]))
    record_log["candidates"] = [{
        "image": key(row["path"]), "attempt": row["attempt"], "rank": list(rank(row["report"], row["judged"])),
        "reasons": row["report"].reasons, "complete": row["report"].complete,
        "content": row["judged"]["status"],
    } for row in rows]
    record_log["selected"] = key(chosen["path"])
    record_log["selection_reason"] = _selection_reason(chosen, rows)
    timings["inspection"] = round(time.monotonic() - started - timings["candidates"], 1)

    def redraw(original: Path, method: str, instructions: str) -> list[Path]:
        retry_dir = stage_dir / "retry"
        if method == "side_edit":
            return generate(record, form, work_key, retry_dir, instructions, iterate_from=str(original))
        return generate(record, form, work_key, retry_dir,
                        f"{instructions}\n\n{CLEAN_COPY_HEADER}{prompts['base_gemini']}",
                        extra_ref_locals=[str(original)], ref_label_overrides={str(original): _REDRAW_LABEL})

    released = final_review.review_images(
        [chosen["path"]], [member], pipeline_dir, log, redraw, scene=scene,
        inspected={key(chosen["path"]): (chosen["report"], chosen["inspection"])}, max_attempts=1,
    )
    fixes = [entry for entry in log.get("stage5_retries", []) if entry["from"] == key(chosen["path"])]
    record_log["fix"] = next((entry for entry in fixes if "skipped" not in entry), None)
    kept_key = next((entry["kept"] for entry in reversed(fixes) if entry.get("accepted")), key(chosen["path"]))
    kept = pipeline_dir / kept_key if not Path(kept_key).is_absolute() else Path(kept_key)
    timings["fix"] = round(time.monotonic() - started - timings["candidates"] - timings["inspection"], 1)

    result = {"candidates": [path for _, path in paths], "all": [], "canva": [], "manual_fix": []}
    if not released:
        outcome = "withheld"
    elif log.get("stage5_checks", {}).get(kept_key) or log.get("stage5_unverified", {}).get(kept_key):
        # 1 回直しても指摘が残った清書は、手で直す前提で退避する（自動の仕上げ・外部保存に回さない）
        target = pipeline_dir / "manual_fix" / kept.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(kept, target)
        log["stage5_content"][key(target)] = {**log["stage5_content"][kept_key], "source": kept_key}
        result["manual_fix"] = [target]
        outcome = "manual_fix"
    else:
        finished = finish_canva(released, [(record, form)], stage_dir, work_key, skip_canva, log)
        result.update(all=finished["all"], canva=finished["canva"])
        outcome = "adopted"
    timings["total"] = round(time.monotonic() - started, 1)
    record_log.update(outcome=outcome, kept=kept_key, seconds=timings)
    result["outcome"] = outcome
    print(f"[3段] 候補 {len(paths)} 枚 → {record_log['selected']} を選択 / 結果: {outcome}")
    return result
