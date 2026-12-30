"""
pipeline/final_generator.py — Stage 5: マルチ参照合成 + Canva 仕上げ (3 枚固定)
Copyright © RadianN_kswg — CC BY-NC 4.0

Stage 4 修正済みのラフ全枚（最大 5 枚）を Gemini にマルチ参照として渡し、
全案を俯瞰した 3 枚の合成完成画像を生成する。その後 Canva で作風調整する。

  Stage 5a (合成): Gemini に全ラフを同時参照させ 3 枚の統合案を生成
                   → stage5_final/synth/ に保存
  Stage 5b (Canva): 合成画像を Canva でデザイン化・書き出し (3 枚固定)
                   → stage5_final/ に保存
  --skip-canva 指定時は Stage 5b をスキップし合成画像をそのまま最終出力とする
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from src.utils import reference_allowlist  # noqa: E402
from src.utils.dataset import extract_char_name, is_detail_reference, record_badge, record_num, work_title  # noqa: E402
from src.utils.paths import format_num  # noqa: E402
from src.pipeline import correction_generator, final_review  # noqa: E402

_FINAL_IMAGE_COUNT = 3  # 完成画像枚数 (固定)


# ──────────────────────────────────────────
# Stage 5a: Gemini マルチ参照合成
# ──────────────────────────────────────────

_GUIDE_LABEL = "構図・ポーズ・採用要素だけを借りる。線・塗り・配色は写さず、公式参照に合わせる。"
_COLOUR_LABEL = "作風が公式に近いと判定したラフ案。構図・ポーズ・採用要素と描き込み（装飾・模様・部位ごとの配色の位置）を借りる。線の太さと強弱・影と塗りは公式参照に合わせる。"
_BORDERLINE_NOTE = "作風は公式と差があるため、線と塗りは公式参照を優先する。"


def official_style_refs(prompts: dict, limit: int = 2) -> list[str]:
    """清書の作風・配色の基準にする公式の全体図（部位図を除く、先頭から ``limit`` 枚）。"""
    paths = [str(ref) for ref in prompts.get("ref_locals") or [] if Path(ref).is_file() and not is_detail_reference(str(ref)) and reference_allowlist.allowed(ref)]
    return list(dict.fromkeys(paths))[:limit]


def _style_vision(prompt: str, images: list) -> dict:
    return correction_generator._vision(prompt, images)


def style_gate(candidates: list[Path], officials: list[str]) -> dict[str, dict]:
    """候補（Stage 4 の並び）をまとめて 1 回で作風を採点し、{パス: 採点} を返す（VisionReview の beauty_review.style）。

    清書はラフの線と塗りを写す（2026-12-02）。一律に白黒にした版（1cda306）では描き込みも消えたため、公式から離れたラフだけを
    白黒にする。``colour`` が False のラフは白黒で渡す。採点できなければ色付き（削減前と同じ）。点で並べ替えはしない。
    """
    from beauty_review.style import borderline, keeps_colour, style_match

    paths = [Path(path) for path in candidates]
    rows = style_match(paths, [Path(path) for path in officials], _style_vision) if paths else []
    return {str(path): {**row, "colour": keeps_colour(row), "borderline": borderline(row)} for path, row in zip(paths, rows)}
#: 白黒のラフは公式参照の後ろに付き、色付きのラフと並びが変わるので「参照N」の番号では指せない。残存指摘とラベルをこの名前で対応付ける
GUIDE_TAG = "ラフ案"


def _build_synthesis_prompt(base_prompt: str, rough_count: int) -> str:
    """全ラフを俯瞰して完成画像を合成するための指示ヘッダーを base_prompt に付加する。"""
    header = (
        f"[Stage5 合成指示 — 添付 {rough_count} 枚のラフを俯瞰して統合]\n"
        "- 添付した全ラフ案を参照し、各案の優れた点を組み合わせた完成画像を 1 枚生成する\n"
        "- 形態・番号・固有アクセサリなど全案に共通する識別要素を最優先で維持する\n"
        "- 構図・ポーズ・表情は全案の中で最もキャラクターらしいバリエーションを採用する\n"
        "- 色付きのラフ案は作風が公式に近いと判定済み。構図・ポーズ・採用要素と描き込み（装飾・模様・部位ごとの配色の位置）を借りる\n"
        "- 白黒のラフ案（公式参照の後ろに添付）は構図・ポーズ・採用要素だけを借り、線・塗り・配色は写さないこと\n"
        "- 作風・線画・塗りのスタイルと配色は、DB 公式参照画像（作者の設定画・公式イラスト）に合わせること\n"
        "- ラフ段階の粗さ・補助線・説明文は除去し、公式番号の字形・模様を保持して完成させる\n\n"
    )
    return header + base_prompt


def _synthesize_with_gemini(
    record: dict,
    form: str,
    rough_paths: list[Path],
    base_prompt: str,
    synth_dir: Path,
    work_key: str,
    count: int = _FINAL_IMAGE_COUNT,
    inputs: list[dict] | None = None,
    *,
    edit_from: Path | None = None,
    guide_tags: dict[str, str] | None = None,
    style: dict[str, dict] | None = None,
) -> list[Path]:
    """Stage 4 全ラフをマルチ参照として Gemini で合成完成画像を生成する。

    style は style_gate の採点。``colour`` が False のラフだけを白黒にして公式参照の後ろへ回す（無いラフは色付き）。

    guide_tags は {元のパス: ラベルの名前}。残存指摘（final_review.rough_findings の prefix）と同じ名前を付ける。

    rough_paths の全ファイルを extra_ref_locals として渡し、
    「全案俯瞰」の合成プロンプトで count 枚を順次生成する。
    inputs は依頼者が渡した入力画像。合成に渡す役割（赤入れの無いときの加筆の起点・参考画像）だけを、ラベルを付けて添付する。
    """
    from src.gemini.generate import generate_image
    from src.pipeline import input_images

    synth_dir.mkdir(parents=True, exist_ok=True)
    # 2026-08-29: ラフは先頭 2 枚に制限する。全ラフ (最大 5 枚) を渡すと ref_limit=5 の
    # 参照枠を生成物が食い尽くし、DB 原典参照が 1 枚も添付されず最終画が原典を一度も
    # 見ないまま完成する (作風が原典から乖離する直接原因だった)。
    extra_locals = [str(p) for p in rough_paths if p.exists()][:2]
    synth_prompt = base_prompt if edit_from else _build_synthesis_prompt(base_prompt, len(extra_locals))
    base, leading, trailing = input_images.split(inputs, 5)
    front = [*([base] if base else []), *leading]    # 赤入れがあれば、起点も赤入れも渡さない（input_images の冒頭）
    input_block = input_images.prompt_block(inputs, 5, synthesis=True)
    if input_block:
        synth_prompt = input_block + "\n\n" + synth_prompt
    guides: list[str] = []
    guide_labels: dict[str, str] = {}
    if not edit_from:
        # 作風が公式から離れたラフは色を抜いて公式参照の後ろへ回す。清書はラフの線と塗りを写す（2026-12-02 の GPT 比較）
        rows = {path: (style or {}).get(path, {"colour": True}) for path in extra_locals}
        gray = [path for path in extra_locals if not rows[path]["colour"]]
        guides = input_images.grayscale_copies(gray, synth_dir / "rough_guides")
        guide_labels = {guide: f"{(guide_tags or {}).get(source, GUIDE_TAG)}（白黒）: {_GUIDE_LABEL}"
                        for source, guide in zip(gray, guides)}
        extra_locals = [path for path in extra_locals if rows[path]["colour"]]
        guide_labels.update({path: f"{(guide_tags or {}).get(path, GUIDE_TAG)}: {_COLOUR_LABEL}"
                             + (_BORDERLINE_NOTE if rows[path].get("borderline") else "") for path in extra_locals})
    if front:                             # 加筆の起点・赤入れはラフ案の前に添付する
        extra_locals = [str(image["path"]) for image in front] + extra_locals
    inter_sleep = float(os.environ.get("GEMINI_IMAGE_SLEEP", "6"))

    results: list[Path] = []
    for i in range(count):
        if i > 0:
            print(f"[Stage5-Synth] レートリミット対策: {inter_sleep:.0f}秒待機 ({i + 1}/{count})...")
            time.sleep(inter_sleep)
        print(f"[Stage5-Synth] ({i + 1}/{count}) ラフ {len(guides) + len(extra_locals)} 枚から合成中...")
        try:
            paths = generate_image(
                num=record_num(record),
                form=form,
                work_key=work_key,
                out_dir=str(synth_dir),
                count=1,
                prompt_override=synth_prompt,
                **({"iterate_from": str(edit_from)} if edit_from else {}),
                extra_ref_locals=extra_locals or None,
                trailing_ref_locals=[*guides, *(str(image["path"]) for image in trailing)] or None,
                ref_label_overrides={**guide_labels, **input_images.labels([*front, *trailing])} or None,
            )
            results.extend(paths)
        except SystemExit as err:
            print(f"[WARN] Stage5-Synth ({i + 1}): {err}")
        except Exception as err:
            print(f"[WARN] Stage5-Synth ({i + 1}): {type(err).__name__}: {err}")

    return results


# ──────────────────────────────────────────
# Stage 5b: Canva 書き出し
# ──────────────────────────────────────────

def _export_canva(
    cast: list[tuple[dict, str]],
    source_image: Path,
    stage_dir: Path,
    work_key: str,
    index: int,
    failures: list[str] | None = None,
) -> list[Path]:
    """Canva Connect API で画像をデザイン化して書き出す。書き出せなかった理由は ``failures`` に足す。"""
    from src.canva.generate import CanvaLimitError, export_via_canva

    record, form = cast[0]
    num = record_num(record)
    labels = []
    for member, member_form in cast:
        badge = format_num(record_num(member))
        if len(cast) > 1:
            badge = record_badge(member) or badge
        name = extract_char_name(member, fallback=f"#{badge}")
        labels.append(f"#{badge} {name} {member_form}")
    print(f"[Stage5-Canva] ({index}) デザイン化・書き出し中 (入力: {source_image.name})...")
    try:
        return export_via_canva(
            num=num,
            form=form,
            work_key=work_key,
            out_dir=str(stage_dir),
            from_image=str(source_image),
            raise_on_limit=True,
            failures=failures,
            title=f"{work_title(record, 'en')} {' + '.join(labels)} [pipeline-v{index}]",
        )
    except CanvaLimitError:
        raise
    except SystemExit as err:
        print(f"[WARN] Stage5 Canva ({index}): {err}")
        if failures is not None:
            failures.append("Canva の書き出しを始められませんでした（入力画像か設定の不足）")
        return []
    except Exception as err:
        print(f"[WARN] Stage5 Canva ({index}) 書き出しに失敗: {type(err).__name__}: {err}")
        if failures is not None:
            failures.append(f"Canva の書き出しに失敗しました（{type(err).__name__}）")
        return []


# ──────────────────────────────────────────
# メイン関数
# ──────────────────────────────────────────

def generate_final_images(
    record: dict,
    form: str,
    corrected_results: dict[str, list[Path]],
    pipeline_dir: Path,
    work_key: str = "#Works_NumberTales",
    skip_canva: bool = False,
    prompts: dict | None = None,
    count: int | None = None,
    inputs: list[dict] | None = None,
    *,
    char_spec: dict | None = None,
    review_log: dict | None = None,
    scene: str = "",
) -> dict[str, list[Path]]:
    """Stage 4 修正済み画像を全枚俯瞰して合成し、Canva で仕上げた完成画像を生成する。

    Parameters
    ----------
    record:            キャラクターレコード
    form:              形態
    corrected_results: Stage 4 の結果 (correct_rough_images の返却値)
    pipeline_dir:      パイプライン出力ルートディレクトリ
    work_key:          作品キー
    skip_canva:        True なら Canva をスキップし合成画像をそのまま最終出力とする
    prompts:           Stage 1 プロンプト dict (base_gemini キーを合成プロンプトに使用)
    count:             合成枚数 (None なら既定 _FINAL_IMAGE_COUNT)。
                       時間制約環境で 1 枚ずつ呼び出す分割運用のために外部指定可能。
    inputs:            依頼者が渡した入力画像 (src/pipeline/input_images.py)。合成に渡す役割だけを使う。

    Returns
    -------
    {
        "synth": list[Path]  — Gemini 合成完成画像 (stage5_final/synth/)
        "canva": list[Path]  — Canva 書き出し画像 (stage5_final/)
        "all":   list[Path]  — 最終出力 (canva があれば canva, なければ synth)
    }
    """
    n_final = count if (count and count > 0) else _FINAL_IMAGE_COUNT

    stage_dir = pipeline_dir / "stage5_final"
    stage_dir.mkdir(parents=True, exist_ok=True)

    # Stage 4 全出力を収集。
    # passed（違反なし素案）を先頭に置き、清書の形と構図の参照として優先する（作風は公式参照から取る）。
    # corrected（i2i 修正済み）は後続に置き、識別要素の補完として使う。
    all_stage4: list[Path] = []
    for p in (corrected_results.get("passed") or []):
        if p.exists() and p not in all_stage4:
            all_stage4.append(p)
    for p in (corrected_results.get("corrected") or []):
        if p.exists() and p not in all_stage4:
            all_stage4.append(p)

    excluded = set(corrected_results.get("needs_regen", ())) | set(corrected_results.get("unverified", ()))
    findings = corrected_results.get("findings", {})
    all_stage4 = sorted((p for p in all_stage4 if p not in excluded), key=correction_generator.rough_order(findings))

    if not all_stage4:
        print("[WARN] Stage5: 入力画像が見つかりません。Stage 5 をスキップします。")
        return {"synth": [], "canva": [], "all": []}

    # 赤入れがあるときは、合成に赤入れを渡さないので、直した点はラフ案だけが引き継ぐ。赤入れ付きの検査に
    # 通ったラフ案があれば、それだけを合成に使う（未検査・未通過の修正や再生成で、赤入れの要件が抜けないように）
    from src.pipeline import input_images
    if any(image["kind"] == "markup" for image in input_images.for_stage(inputs, 4)):
        checked = [p for p in (corrected_results.get("inspected_passed") or []) if p.exists()]
        if checked:
            all_stage4 = checked
        else:
            print("[WARN] Stage5: 赤入れ付きの検査に通ったラフ案がありません。赤入れの指示が反映されていない可能性があります。")

    print(
        f"[Stage5] 仕上げ対象: Stage4 全 {len(all_stage4)} 枚を俯瞰して"
        f" {n_final} 枚合成"
    )

    # Stage 5a: Gemini マルチ参照合成
    base_prompt = (prompts or {}).get("base_gemini", "")
    base_prompt += final_review.rough_findings(all_stage4[:2], corrected_results.get("findings", {}), prefix=GUIDE_TAG)
    guide_tags = {str(path): f"{GUIDE_TAG}{index}" for index, path in enumerate(all_stage4[:2], 1)}
    synth_dir = stage_dir / "synth"
    style = style_gate(all_stage4, official_style_refs(prompts or {}))
    synth_dir.mkdir(parents=True, exist_ok=True)
    (synth_dir / "style_gate.json").write_text(json.dumps(style, ensure_ascii=False, indent=2), encoding="utf-8")
    if review_log is not None:      # GCS に上がる pipeline_summary.json に残す（style_gate.json は Cloud Run の中にしか残らない）
        review_log["style_gate"] = style
    synth_images = _synthesize_with_gemini(
        record, form,
        rough_paths=all_stage4,
        base_prompt=base_prompt,
        synth_dir=synth_dir,
        work_key=work_key,
        count=n_final,
        inputs=inputs,
        guide_tags=guide_tags,
        style=style,
    )

    if not synth_images:
        print(
            "[WARN] Stage5-Synth 失敗。Stage 4 先頭"
            f" {n_final} 枚をフォールバックとして使用します。"
        )
        synth_images = all_stage4[:n_final]

    print(f"[Stage5-Synth] done - {len(synth_images)} 枚合成完了")

    if char_spec is not None and review_log is not None:
        member = final_review.Member(record, form, char_spec, prompts or {})
        markup = next((Path(item["path"]) for item in input_images.for_stage(inputs, 4)
                       if item["kind"] == "markup"), None)

        def redraw(original: Path, method: str, instructions: str) -> list[Path]:
            guides = [] if method == "side_edit" else [original, *all_stage4[:1]]
            retry_prompt = f"{instructions}\n\n{base_prompt}"
            if method == "side_edit":
                retry_prompt = instructions
            return _synthesize_with_gemini(
                record, form, guides, retry_prompt, stage_dir / "retry",
                work_key, count=1, inputs=inputs if method == "redraw" else None,
                edit_from=original if method == "side_edit" else None,
                guide_tags={**guide_tags, str(original): "修正前の清書"}, style=style,
            )

        synth_images = final_review.review_images(
            synth_images, [member], pipeline_dir, review_log, redraw, scene=scene, markup=markup,
        )

    return finish_canva(synth_images, [(record, form)], stage_dir, work_key, skip_canva, review_log)


def finish_canva(synth_images: list[Path], cast: list[tuple[dict, str]], stage_dir: Path,
                 work_key: str, skip_canva: bool, log: dict | None = None) -> dict[str, list[Path]]:
    """Keep each original when Canva cannot export it, including after a quota error.

    依頼された Canva の仕上げを省いた理由を ``log["stage5_canva_skipped"]`` に残す（``skip_canva`` で
    依頼者が省いたときは残さない）。2026-12-03 の 58 の本番実行で、仕上げを依頼したのに書き出しが 0 枚になり、
    理由が標準出力にしか出ず、実行記録から原因を追えなかった。
    """
    from src.canva.generate import CanvaLimitError

    exported: list[Path] = []
    selected: list[Path] = []
    if skip_canva or not synth_images:
        return {"synth": synth_images, "canva": [], "all": synth_images}
    notes: list[str] = [] if log is None else log.setdefault("stage5_canva_skipped", [])
    from src.canva import token_store
    if not token_store.access_token():
        notes.append(f"CANVA_ACCESS_TOKEN が未設定のため、清書 {len(synth_images)} 枚は Canva で仕上げていません")
        return {"synth": synth_images, "canva": [], "all": synth_images}
    for i, src in enumerate(synth_images, 1):
        failures: list[str] = []
        try:
            paths = _export_canva(cast, src, stage_dir, work_key, i, failures)
        except CanvaLimitError as err:
            print(f"[INFO] {err}。残りの清書は元画像を使います。")
            notes.append(f"{i} 枚目: {err}。この清書から後ろの {len(synth_images) - i + 1} 枚は元画像のまま")
            selected.extend(synth_images[i - 1:])
            break
        if not paths:
            notes.append(f"{i} 枚目: {'、'.join(dict.fromkeys(failures)) or 'Canva から画像が返りませんでした'}。元画像のまま")
        _inherit_content_verdict(src, paths, stage_dir.parent, log)
        exported.extend(paths)
        selected.extend(paths or [src])
    return {"synth": synth_images, "canva": exported, "all": selected}


def _inherit_content_verdict(source: Path, exports: list[Path], run_dir: Path, log: dict | None) -> None:
    """Give each Canva export the content verdict of the synthesized image it was made from.

    MCP のリンクと GCS の保存は ``stage5_content`` に判定がある画像だけを渡す。Canva の書き出しは
    判定済みの清書を仕上げただけなので、元の清書の判定を写し、``source`` に元の清書を残す。
    元の清書に判定が無ければ書き出しにも付けず、外へ出さないままにする。
    """
    if log is None or not exports:
        return
    verdicts = log.get("stage5_content", {})
    judged = verdicts.get(final_review.run_key(source, run_dir))
    if judged is None:
        return
    for path in exports:
        verdicts[final_review.run_key(path, run_dir)] = {**judged, "source": final_review.run_key(source, run_dir)}
