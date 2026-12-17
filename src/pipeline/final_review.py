"""Inspect Stage 5 originals and make at most one repair attempt per image."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from beauty_review import laterality
from beauty_review.final import FinalReview
from beauty_review.measure import joint_tail_counts, measure

from src.pipeline import correction_generator as correction
from src.utils import content_policy
from src.utils.dataset import extract_char_name, record_num


@dataclass
class Member:
    record: dict
    form: str
    spec: dict
    prompts: dict


#: 左右の部分修正で、指摘された部位のほかを変えないための指示（VisionReview の EDIT の後ろに足す）。2026-12-07 の
#: 16+61 の合同では、部分修正が 2 回とも 61 の番号を本人の左へ直せていたのに、フードが淡いピンクに変わる・16 の紋章が
#: 61 に写る・番号が紺地から白地に移るといった指摘が増えて、2 回とも採用されなかった
SIDE_EDIT_KEEP = (
    "- 番号・印は、部位の仕様にある下地（「紺色の部分」など）の上に描く。下地も片側だけなら番号と一緒に正しい側へ移し、"
    "元の側は反対側と同じ配色に戻す。",
    "- 指摘された部位のほかは、色・明るさ・線・塗り・模様を元画像のまま変えない。ほかの人物と背景も変えず、"
    "ほかの人物の番号・紋章を写さない。",
)


def side_edit_subjects(instructions: str, names: list[str]) -> list[str]:
    """部分修正の指示（``- 名前: 左右反転: …`` の並び）に挙がった人物の名前。見つからなければ全員。"""
    named = [name for name in names if f"- {name}: " in instructions or f"- {name}（" in instructions]
    return named or list(names)


def rough_findings(roughs: list[Path], findings: dict[str, list[str]], start: int = 1, prefix: str = "参照") -> str:
    lines = [f"- {prefix}{index}: {issue}" for index, path in enumerate(roughs, start)
             for issue in findings.get(str(path), [])]
    return "\n\n[参照ラフに残った指摘 — 清書で直す部位]\n" + "\n".join(lines) if lines else ""


def _category(field: str, issue: str) -> str:
    issue = issue.strip()
    if issue.startswith(correction._SIDE_PREFIXES):
        return "左右反転"
    # 禁止事項は項目（指摘の文面）ごとに数える。1 つのカテゴリにまとめると、禁止事項 A が B に入れ替わり形の指摘が
    # 減ったやり直しが FinalReview.improves を通る（SC #62 の監査、GA #88）
    if content_policy.is_violation(issue):
        return issue
    for label in ("番号", "配色", "蛇足", "重複", "体数", "取り違え"):
        if issue.startswith(label):
            return label
    return field


def _inspect(image, members, renders, scene, markup):
    report = FinalReview()
    found = {}
    names = [extract_char_name(member.record, fallback=f"#{record_num(member.record)}") for member in members]
    joint = len(members) > 1
    measured = measure(image, correction._vision, joint=joint)
    if len(members) == 1:
        measured = correction.place_own_numbers(image, measured, members[0].record, members[0].form)
    for index, (name, member) in enumerate(zip(names, members), 1):
        label = f"{name}（{index}体目）" if names.count(name) > 1 else name
        official = correction.inspection_references(member.prompts)
        spec = {
            **member.spec,
            "form": member.form,
            "inspection_reference_paths": official[1:],
            "inspection_final": True,
            "inspection_subject": label if joint else None,
            "content_policy_line": content_policy.inspection_line(content_policy.restriction_for(member.record)),
        }
        analysis = correction._analyze_rough_with_openai(
            image, spec, ref_image_path=official[0] if official else None,
            markup_path=markup if not joint else None, scene=scene,
        )
        found[label] = analysis
        if analysis.get("skipped"):
            report.complete = False
            continue
        if not joint:
            analysis["violations"] = [*(analysis.get("violations") or []),
                                      *correction.counted_number_issues(measured, member.record, member.form)]
        for field in ("violations", "missing", "composition_issues"):
            for issue in analysis.get(field, []):
                report.add(label, _category(field, issue), issue)
        if analysis.get("overall_ok") is False and not correction.inspection_findings(analysis):
            report.complete = False

    mixing = {}
    if joint:
        official = [next(iter(correction.inspection_references(member.prompts)), None) for member in members]
        mixing = correction.check_joint_identity_mixing(
            image, [(m.record, m.form) for m in members], renders=renders, official_basis=official,
        )
    for issue in mixing.get("mixed", []):
        report.add("", _category("取り違え", issue), issue)

    unverified = [f"{name}: {item.get('reason') or '検査が未完了'}" for name, item in found.items() if item.get("skipped")]
    if mixing.get("skipped"):
        unverified.append("合同清書の取り違え検査が未完了" + (f"（{mixing['error']}）" if mixing.get("error") else ""))
    if mixing.get("unchecked_colours"):
        unverified.append("単体レンダーとの配色比較が未確認: " + "、".join(mixing["unchecked_colours"]))
    if measured.get("error"):
        unverified.append("数え上げが未確認: " + measured["error"])
    if measured.get("number_place_error"):
        unverified.append("数えた番号が本人のものか未確認: " + measured["number_place_error"])
    if not joint:
        unclear = correction.unclear_own_numbers(measured, members[0].record, members[0].form)
        if unclear:
            unverified.append("数えた番号が本人のものか見分けられない: " + "、".join(unclear))
    if unverified:
        report.complete = False
    elif not report.complete:
        unverified.append("検査結果が未完了")
    if joint:
        counts = joint_tail_counts(measured)
    elif "tail_tips" in measured:
        visible = len(measured["tail_tips"])
        locations = "、".join(str(tip.get("position") or "不明") for tip in measured["tail_tips"] if isinstance(tip, dict))
        counts = [f"見える尾の先端 {visible} 本" + (f"（{locations}）" if locations else "")]
    else:
        counts = []
    return report, {"members": found, "mixing": mixing, "measurements": measured,
                    "tail_counts": counts, "unverified": unverified}


def run_key(path: Path, run_dir: Path) -> str:
    """Name an image the way the run log does: relative to the run directory when inside it."""
    path = Path(path)
    return path.relative_to(run_dir).as_posix() if path.is_relative_to(run_dir) else str(path)


def review_images(
    images: list[Path],
    members: list[Member],
    run_dir: Path,
    log: dict,
    redraw: Callable[[Path, str, str], list[Path]],
    *,
    renders: list[Path | None] | None = None,
    scene: str = "",
    markup: Path | None = None,
    inspected: dict[str, tuple[FinalReview, dict]] | None = None,
    max_attempts: int | None = None,
) -> list[Path]:
    """清書を検査し、指摘があれば 1 枚につき描き直しと部分修正を 1 回ずつまで試す。

    ``inspected`` は {run_key: (検査結果, 検査の記録)}。3 段の経路 (#119) は候補を選ぶために検査済みなので、
    同じ画像をもう一度検査しない。``max_attempts`` は 1 枚あたりの修正の回数の上限（省略で上限なし）。
    3 段は 1 回だけにする（指摘が残れば manual_fix へ退避する）。
    """
    def key(path):
        return run_key(path, run_dir)

    selected = []
    restrictions = [content_policy.restriction_for(member.record) for member in members]
    constraints = list(dict.fromkeys(filter(None, map(content_policy.inspection_line, restrictions))))
    # 全体の描き直しが 1 回採用されなかったら、同じ実行の残りの清書は描き直さない（指摘は stage5_checks に残る）。
    # 描き直しは同じ参照からの引き直しで、採用には指摘が減り、どの区分も増えないことが要る。2026-12-02〜03 の
    # 本番 8 実行では 18 回すべて不採用で、333 では Gemini が 3 回と所要時間が 177 秒から 645 秒に増えただけだった。
    # 合同は構図ごとにこの関数へ入り直すので、打ち切りは呼び出しをまたいで共有するログから引き継ぐ
    redraw_rejected = any(entry["method"] == "redraw" and not entry["accepted"] and "skipped" not in entry
                          for entry in log.get("stage5_retries", []))
    for original in images:
        report, inspection = (inspected or {}).get(key(original)) or _inspect(original, members, renders, scene, markup)
        kept = original
        attempts = 0
        log.setdefault("stage5_inspection", {})[key(original)] = inspection
        # 左右の反転だけなら部分修正。ほかの指摘もあれば描き直し、残った左右の反転を採用中の清書から部分修正する。
        # 描き直しだけで終えると、ほかの指摘と一緒に出た左右の反転が残り続けた（2026-12-02 の 25 の番号）
        other = [reason for reason in report.reasons if reason not in report.side_reasons]
        methods = ["redraw", "side_edit"] if other else ["side_edit"]
        # 尾の本数の指摘は結果に残すが、それだけでは描き直さない。2026-12-03 の 58 の本番実行では、検査・目隠しの
        # 数え上げ・Tripo の 3 つが 9 本（設定は 8 本）で一致したが、描き直しても 9 本のままで不採用になった
        subjects = tuple(inspection["members"])
        redraw_worthy = any(not correction.tail_count_issue(reason, subjects) for reason in other)
        for method in methods if report.complete and report.reasons else []:
            if method == "side_edit" and not (report.complete and report.side_reasons):
                continue
            issues = report.side_reasons if method == "side_edit" else report.reasons
            entry = {"from": key(kept), "method": method, "reason": issues, "accepted": False, "kept": key(kept)}
            log.setdefault("stage5_retries", []).append(entry)
            if method == "redraw" and not redraw_worthy:
                entry["skipped"] = "尾の本数の指摘だけのため、描き直しを省略"
                continue
            if method == "redraw" and redraw_rejected:
                entry["skipped"] = "この実行で先の描き直しが採用されなかったため、描き直しを省略"
                continue
            if max_attempts is not None and attempts >= max_attempts:
                entry["skipped"] = f"修正は {max_attempts} 回までのため省略"
                continue
            attempts += 1
            rules = laterality.EDIT if method == "side_edit" else (
                "指摘された問題を直し、作画指定を守って清書し直してください。"
                "元画像の構図と、指摘されていないキャラクターの特徴を維持してください。"
            )
            prompt = "\n".join([rules, *(f"- {issue}" for issue in issues),
                                 *(SIDE_EDIT_KEEP if method == "side_edit" else ()), *constraints])
            try:
                candidates = redraw(kept, method, prompt)
                if candidates:
                    candidate = candidates[0]
                    entry["to"] = key(candidate)
                    updated, updated_inspection = _inspect(candidate, members, renders, scene, markup)
                    log["stage5_inspection"][key(candidate)] = updated_inspection
                    accepted = updated.improves(report)
                    if method == "side_edit":
                        comparison = (correction.check_side_edit(kept, candidate, report.side_reasons)
                                      if accepted and not updated.side_reasons else {"accepted": False})
                        entry["side_edit_check"] = comparison
                        accepted = comparison["accepted"]
                    if accepted:
                        kept, report, inspection = candidate, updated, updated_inspection
                        entry["accepted"], entry["kept"] = True, key(candidate)
                else:
                    entry["error"] = "修正候補の画像が返りませんでした"
            except (Exception, SystemExit) as err:
                entry["error"] = str(err)
            redraw_rejected |= method == "redraw" and not entry["accepted"]
        if report.reasons:
            log.setdefault("stage5_checks", {})[key(kept)] = report.reasons
        if inspection["unverified"]:
            log.setdefault("stage5_unverified", {})[key(kept)] = " / ".join(inspection["unverified"])
        # 品質の指摘や未確認は結果に残して出すが、禁止事項が残る・内容を検査できなかった清書は外へ出さない
        judged = content_policy.verdict(list(inspection["members"].values()), restrictions)
        log.setdefault("stage5_content", {})[key(kept)] = judged
        if content_policy.releasable(judged):
            selected.append(kept)
        else:
            log.setdefault("stage5_withheld", {})[key(kept)] = judged["reason"]
            print(f"[WARN] Stage5 {kept.name}: 内容判定 {judged['status']} のため出力しません ({judged['reason']})")
    return selected
