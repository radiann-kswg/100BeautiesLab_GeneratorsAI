"""
scripts/route_compare.py — 3段と5段の対の比較を集計する（Issue #119）
Copyright © RadianN_kswg — CC BY-NC 4.0

同じ pack を 5段 と 3段 で 1 回ずつ生成した「組」の、採否と呼び出しの回数を集計し、採用基準に照らす。
課金のある API は呼ばない（実行フォルダーの pipeline_summary.json と、人が付けた採否の表を読むだけ）。

採否の表（CSV, UTF-8）:
    pair,five_run,three_run,five_adopted,three_adopted,five_api_usd,three_api_usd
    1,output/20261218/five,output/20261218/three,1,0,0.64,0.31

  five_run / three_run  実行フォルダー（pipeline_summary.json のある場所）。空でも採否は集計する
  *_adopted             手直しなしで 1 枚を採用したら 1、しなければ 0（User が判定する）
  *_api_usd             両サービスの画像・テキスト・Vision を含む各実行の費用。全組でそろえば最終判定に使う

採用基準（#119 で User が決めた値が既定）:
  - 手直しなし 1 枚採用率の差（3段 − 5段）の、Newcombe (1998) の方法 10 による片側 95% 下限が −δ より大きい
  - 1 組あたりの Gemini・OpenAI を通算した画像呼び出しが、3段で 5段より 30% 以上少ない
  - 採用 1 件あたりの費用が、3段で 5段より低い
  - 組数が --target（既定 30）に届くまでは中間の集計として出す（10・20 組で打ち切りを相談する）

使い方:
    python scripts/route_compare.py pairs.csv
    python scripts/route_compare.py pairs.csv --json
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

Z_ONE_SIDED_95 = 1.6448536269514722
DELTA = 0.20
TARGET_PAIRS = 30
INTERIM_PAIRS = (10, 20)
CALL_REDUCTION = 0.30
GEMINI_IMAGE_USD = 0.10   # 途中経過の概算にだけ使う目安


def _wilson(successes: int, n: int, z: float) -> tuple[float, float]:
    p = successes / n
    denominator = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denominator
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return centre - half, centre + half


def newcombe_paired_lower(both: int, three_only: int, five_only: int, neither: int,
                          z: float = Z_ONE_SIDED_95) -> float:
    """対の比率の差（3段 − 5段）の下限（Newcombe 1998, 方法 10。連続修正付きの φ）。"""
    n = both + three_only + five_only + neither
    if n == 0:
        raise ValueError("組がありません。")
    p3, p5 = (both + three_only) / n, (both + five_only) / n
    l3, _ = _wilson(both + three_only, n, z)
    _, u5 = _wilson(both + five_only, n, z)
    margins = (both + three_only) * (five_only + neither) * (both + five_only) * (three_only + neither)
    if margins == 0:
        phi = 0.0
    else:
        cross = both * neither - three_only * five_only
        corrected = cross - n / 2 if cross > n / 2 else (0 if cross >= 0 else cross)
        phi = corrected / math.sqrt(margins)
    spread = (p3 - l3) ** 2 - 2 * phi * (p3 - l3) * (u5 - p5) + (u5 - p5) ** 2
    return (p3 - p5) - math.sqrt(max(spread, 0.0))


@dataclass
class RunCalls:
    gemini_images: int = 0
    gemini_text: int = 0
    openai_calls: int = 0
    openai_images: int = 0
    image_counts_complete: bool = False
    api_usd: float | None = None
    openai_tokens: int = 0
    seconds: float = 0.0
    candidate_index: int | None = None    # 3段で選ばれた候補の順番（1 始まり）
    outcome: str = ""


def read_run(run_dir: str, api_usd: float | None = None) -> RunCalls | None:
    if not run_dir:
        return None
    path = Path(run_dir) / "pipeline_summary.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    gemini = (data.get("gemini_usage") or {}).get("totals") or {}
    openai = (data.get("openai_usage") or {}).get("totals") or {}
    calls = RunCalls(
        gemini_images=int(gemini.get("image_calls", 0)), gemini_text=int(gemini.get("text_calls", 0)),
        openai_calls=int(openai.get("calls", 0)),
        openai_images=int(openai.get("image_calls", 0)),
        image_counts_complete=all(type(totals.get("image_calls")) is int and totals["image_calls"] >= 0
                                  for totals in (gemini, openai))
        and (data.get("openai_usage") or {}).get("complete") is not False,   # SDK を包めなかった記録は数え漏れがある
        api_usd=api_usd,
        openai_tokens=int(openai.get("total_tokens", 0)
                          or openai.get("input_tokens", 0) + openai.get("output_tokens", 0)
                          or openai.get("prompt_tokens", 0) + openai.get("completion_tokens", 0)),
        seconds=float(data.get("elapsed_seconds") or 0.0),
    )
    three = data.get("three_stage") or {}
    if three:
        calls.outcome = three.get("outcome", "")
        names = [row.get("image") for row in three.get("candidates") or []]
        if three.get("selected") in names:
            index = names.index(three["selected"])
            calls.candidate_index = three["candidates"][index].get("attempt", index + 1)
    return calls


@dataclass
class Pair:
    pair: str
    five_adopted: bool
    three_adopted: bool
    five: RunCalls | None = None
    three: RunCalls | None = None


def _flag(value: str, column: str, pair: str) -> bool:
    value = (value or "").strip()
    if value not in ("0", "1"):
        raise ValueError(f"組 {pair} の {column} は 0 か 1 にしてください: {value!r}")
    return value == "1"


def _api_cost(value: str | None, column: str, pair: str) -> float | None:
    value = (value or "").strip()
    if not value:
        return None
    cost = float(value)
    if not math.isfinite(cost) or cost < 0:
        raise ValueError(f"組 {pair} の {column} は 0 以上の有限な金額にしてください: {value!r}")
    return cost


def read_pairs(path: Path) -> list[Pair]:
    pairs = []
    used_runs = set()
    used_pairs = set()
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            name = (row.get("pair") or "").strip() or str(len(pairs) + 1)
            if name in used_pairs:
                raise ValueError(f"組の識別子が重複しています: {name}")
            used_pairs.add(name)
            dirs = [(row.get(column) or "").strip() for column in ("five_run", "three_run")]
            for directory in filter(None, dirs):
                normalized = Path(directory).resolve()
                if normalized in used_runs:
                    raise ValueError(f"同じ実行は1回だけ集計できます: {directory}")
                used_runs.add(normalized)
            pairs.append(Pair(
                pair=name,
                five_adopted=_flag(row.get("five_adopted", ""), "five_adopted", name),
                three_adopted=_flag(row.get("three_adopted", ""), "three_adopted", name),
                five=read_run(dirs[0], _api_cost(row.get("five_api_usd"), "five_api_usd", name)),
                three=read_run(dirs[1], _api_cost(row.get("three_api_usd"), "three_api_usd", name)),
            ))
    return pairs


@dataclass
class Report:
    pairs: int
    table: dict[str, int]
    rate_five: float
    rate_three: float
    lower_bound: float
    delta: float
    noninferior: bool
    calls_five: float | None
    calls_three: float | None
    call_reduction: float | None
    cost_per_adopted_five: float | None
    cost_per_adopted_three: float | None
    stage: str
    passed: bool | None
    candidate_choice: dict[int, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def evaluate(pairs: list[Pair], *, delta: float = DELTA, target: int = TARGET_PAIRS,
             gemini_image_usd: float = GEMINI_IMAGE_USD, openai_call_usd: float = 0.0) -> Report:
    both = sum(p.five_adopted and p.three_adopted for p in pairs)
    three_only = sum(p.three_adopted and not p.five_adopted for p in pairs)
    five_only = sum(p.five_adopted and not p.three_adopted for p in pairs)
    neither = len(pairs) - both - three_only - five_only
    n = len(pairs)
    lower = newcombe_paired_lower(both, three_only, five_only, neither)
    notes = []

    def cost(run: RunCalls) -> float:
        return run.gemini_images * gemini_image_usd + run.openai_calls * openai_call_usd

    measured = [p for p in pairs if p.five and p.three and p.five.image_counts_complete and p.three.image_counts_complete]
    counts_complete = len(measured) == n
    if not counts_complete:
        notes.append(f"両経路の画像呼び出しを確認できたのは {len(measured)} / {n} 組。呼び出しと費用はその組だけで集計")
    total_five = sum(p.five.gemini_images + p.five.openai_images for p in measured)
    total_three = sum(p.three.gemini_images + p.three.openai_images for p in measured)
    calls_five = total_five / len(measured) if measured else None
    calls_three = total_three / len(measured) if measured else None
    # 平均どうしで割ると、ちょうど 30% 減が 0.2999… になって落ちる。整数の総計で比べる
    reduction = Fraction(total_five - total_three, total_five) if total_five else None
    adopted_five = sum(p.five_adopted for p in measured)
    adopted_three = sum(p.three_adopted for p in measured)
    costs_recorded = bool(measured) and all(p.five.api_usd is not None and p.three.api_usd is not None for p in measured)
    five_cost = sum(p.five.api_usd if costs_recorded else cost(p.five) for p in measured)
    three_cost = sum(p.three.api_usd if costs_recorded else cost(p.three) for p in measured)
    per_five = five_cost / adopted_five if adopted_five else None
    per_three = three_cost / adopted_three if adopted_three else None
    if not costs_recorded:
        notes.append("費用は参考の概算です。最終判定には両サービスの全費用を five_api_usd / three_api_usd に記入してください。")

    choice: dict[int, int] = {}
    for p in pairs:
        if p.three and p.three.candidate_index:
            choice[p.three.candidate_index] = choice.get(p.three.candidate_index, 0) + 1

    noninferior = lower > -delta
    stage = "final" if n >= target else "interim"
    passed = None
    if stage == "final" and counts_complete and costs_recorded:
        passed = bool(noninferior and reduction is not None and reduction >= Fraction(str(CALL_REDUCTION))
                      and per_five is not None and per_three is not None and per_three < per_five)
    elif stage == "interim" and n in INTERIM_PAIRS:
        notes.append(f"{n} 組の中間集計。打ち切るかどうかは User と相談する")
    return Report(
        pairs=n, table={"both": both, "three_only": three_only, "five_only": five_only, "neither": neither},
        rate_five=(both + five_only) / n, rate_three=(both + three_only) / n, lower_bound=lower, delta=delta,
        noninferior=noninferior, calls_five=calls_five, calls_three=calls_three, call_reduction=float(reduction) if reduction is not None else None,
        cost_per_adopted_five=per_five, cost_per_adopted_three=per_three, stage=stage, passed=passed,
        candidate_choice=dict(sorted(choice.items())), notes=notes,
    )


def _fmt(value: float | None, pattern: str) -> str:
    return "—" if value is None else pattern.format(value)


def render(report: Report) -> str:
    pending = "必要な呼び出し記録・費用がそろうまで保留" if report.stage == "final" else "中間（判定は目標の組数に届いてから）"
    verdict = {None: pending, True: "採用基準を満たす", False: "採用基準を満たさない"}
    lines = [
        f"# 3段と5段の比較（{report.pairs} 組・{'最終' if report.stage == 'final' else '中間'}）",
        "",
        f"- 手直しなし 1 枚採用率: 5段 {report.rate_five:.0%} / 3段 {report.rate_three:.0%}",
        f"- 組の内訳: 両方 {report.table['both']}・3段だけ {report.table['three_only']}・"
        f"5段だけ {report.table['five_only']}・どちらも不採用 {report.table['neither']}",
        f"- 差（3段 − 5段）の片側 95% 下限: {report.lower_bound:+.3f}（基準 > {-report.delta:+.2f}: "
        f"{'満たす' if report.noninferior else '満たさない'}）",
        f"- 1 組あたりの Gemini・OpenAI 画像呼び出しの合計: 5段 {_fmt(report.calls_five, '{:.2f}')} / "
        f"3段 {_fmt(report.calls_three, '{:.2f}')}（減り {_fmt(report.call_reduction, '{:.0%}')}、基準 {CALL_REDUCTION:.0%} 以上）",
        f"- 採用 1 件あたりの費用: 5段 {_fmt(report.cost_per_adopted_five, '${:.2f}')} / "
        f"3段 {_fmt(report.cost_per_adopted_three, '${:.2f}')}",
    ]
    if report.candidate_choice:
        lines.append("- 3段で選ばれた候補の順番: " + "、".join(f"{k} 枚目 {v} 組" for k, v in report.candidate_choice.items()))
    lines += [f"- 判定: {verdict[report.passed]}", *(f"- 注: {note}" for note in report.notes)]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="3段と5段の対の比較を集計する（課金なし, #119）")
    parser.add_argument("pairs", type=Path, help="採否の表（CSV）")
    parser.add_argument("--delta", type=float, default=DELTA, help="非劣性の許容幅（既定 0.20）")
    parser.add_argument("--target", type=int, default=TARGET_PAIRS, help="最終判定の組数（既定 30）")
    parser.add_argument("--gemini-image-usd", type=float, default=GEMINI_IMAGE_USD,
                        help="Gemini の画像 1 回の見込み費用（既定 0.10 ドル）")
    parser.add_argument("--openai-call-usd", type=float, default=0.0,
                        help="OpenAI 1 回の見込み費用（既定 0 = 費用に含めない）")
    parser.add_argument("--json", action="store_true", help="JSON で出す")
    args = parser.parse_args(argv)
    if args.target < 1 or not 0 <= args.delta <= 1:
        parser.error("--target は正の整数、--delta は 0〜1 にしてください")
    if not all(math.isfinite(cost) and cost >= 0 for cost in (args.gemini_image_usd, args.openai_call_usd)):
        parser.error("参考費用は 0 以上の有限な金額にしてください")
    try:
        report = evaluate(read_pairs(args.pairs), delta=args.delta, target=args.target,
                          gemini_image_usd=args.gemini_image_usd, openai_call_usd=args.openai_call_usd)
    except (OSError, ValueError) as err:
        print(f"[ERROR] {err}", file=sys.stderr)
        return 1
    print(json.dumps(report.__dict__, ensure_ascii=False, indent=2) if args.json else render(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
