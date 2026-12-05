"""
pipeline/stage_cli.py — マルチLLMパイプラインを「ステージ／API呼び出し単位」で
分割実行するための CLI エントリポイント
Copyright © RadianN_kswg — CC BY-NC 4.0

目的:
    image_pipeline.py の 5 ステージ (Stage1→5) は 1 プロセスで数分かかるため、
    1 コマンドの実行時間に上限のある実行環境 (例: Cowork サンドボックスの 45 秒)
    では完走できない。本モジュールは各ステージを独立した CLI サブコマンドに分け、
    ステージ間の受け渡しを run-dir 直下の ``pipeline_state.json`` で永続化することで、
    「呼び出し単位の小さな実行」を順に積み上げてフルパイプライン相当を実現する。

    各ステージは前段の状態を JSON から読み、自分の出力を JSON と画像に書き戻す。
    Claude (またはオーケストレータ) は stage1 → stage2 → stage3(×N) → stage4 →
    stage5 の順に本 CLI を呼び出す。

使用例:
    # Stage1: run-dir を新規作成し state とプロンプトを書き出す (run-dir パスを出力)
    python -m src.pipeline.stage_cli stage1 --num 57 --form corefolder \
        --scene "図書館で本を読むシーン"

    # Stage2: キャラクター DB データ取得
    python -m src.pipeline.stage_cli stage2 --run-dir output/20260619/..._num057

    # Stage3: ラフを 1 枚ずつ生成 (繰り返し呼ぶと state に追記される)
    python -m src.pipeline.stage_cli stage3 --run-dir <dir> --count 1

    # Stage4: ラフを違反修正 (--limit/--offset で 1 枚ずつ処理も可)
    python -m src.pipeline.stage_cli stage4 --run-dir <dir> --limit 1 --offset 0

    # Stage5: 合成完成画像（Canva 連携時は仕上げ。--skip-canva で省略）
    python -m src.pipeline.stage_cli stage5 --run-dir <dir>

    # 進捗確認
    python -m src.pipeline.stage_cli status --run-dir <dir>

注意:
    - i2i 改稿は stage1 の --iterate-from / --revisions を指定すると state に載り、
      stage3 で i2i モードになる。

合同 (複数キャラ 1 枚合成) の分割実行:
    state["mode"]=="combined" として、キャラごとの作業領域を 1 つの run-dir に持つ。
    stage3 / stage4 は --num で対象キャラを指定し、stage5 で全員を 1 枚に合成する。

    # Stage1: 合同モードで run-dir/state 作成 (--nums に 2 件以上)
    python -m src.pipeline.stage_cli stage1 --nums 24,42 --form corefolder \
        --scene "寝室でくつろぐシーン"
    # Stage2: 全キャラの DB データ取得 (--num で 1 体に限定も可)
    python -m src.pipeline.stage_cli stage2 --run-dir <dir>
    # Stage3: キャラごとにラフ生成 (--num 必須, --count で枚数)
    python -m src.pipeline.stage_cli stage3 --run-dir <dir> --num 24 --count 1
    python -m src.pipeline.stage_cli stage3 --run-dir <dir> --num 42 --count 1
    # Stage4: キャラごとに違反修正 + 合成用ベスト 1 枚を確定 (--num 必須)
    python -m src.pipeline.stage_cli stage4 --run-dir <dir> --num 24
    python -m src.pipeline.stage_cli stage4 --run-dir <dir> --num 42
    # Stage5: 全キャラのベストを Gemini マルチ参照で 1 枚に合成 (--count で枚数)
    python -m src.pipeline.stage_cli stage5 --run-dir <dir> --count 1
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from src.utils import build_run_output_dir, content_policy, find_character  # noqa: E402
from src.utils.dataset import apply_generation_gate, resolve_target  # noqa: E402
from src.pipeline.prompt_refiner import (  # noqa: E402
    refine_prompt_dual,
    generate_random_scene,
)
from src.pipeline.db_collector import collect_character_data  # noqa: E402
from src.pipeline.design_reference import (  # noqa: E402
    add_design_reference, ReferenceConfirmationRequired, ReferenceCancelled,
)
from src.pipeline.rough_generator import generate_rough_images  # noqa: E402
from src.pipeline.correction_generator import correct_rough_images, rough_order  # noqa: E402
from src.pipeline.final_generator import finish_canva, generate_final_images  # noqa: E402
from src.pipeline.image_pipeline import (  # noqa: E402
    _append_revision_instructions,
    _save_stage1,
    _build_multi_char_composition_prompt,
    _compose_multi_char,
    _joint_ref_labels,
    _resolve_cast,
    official_style_refs,
    _review_joint_finals,
    final_review,
    _fmt_num,
    _screen_content,
    _ROUGH_COUNT,
    _MULTI_ROUGH_PER_CHAR,
    _STAGE5_SYNTH_COUNT,
)

_STATE_NAME = "pipeline_state.json"


# ──────────────────────────────────────────
# state I/O
# ──────────────────────────────────────────

def _state_path(run_dir: Path) -> Path:
    return run_dir / _STATE_NAME


def _load_state(run_dir: Path) -> dict:
    p = _state_path(run_dir)
    if not p.exists():
        sys.exit(f"[ERROR] state が見つかりません: {p}\n  先に stage1 を実行してください。")
    state = json.loads(p.read_text(encoding="utf-8"))
    if _is_combined(state) and "char_keys" not in state:
        # 旧 run は作品と形態を全員で共用し、Num をキーに保存していた。
        state["char_keys"] = [str(num) for num in state["nums"]]
        for num, key in zip(state["nums"], state["char_keys"]):
            ch = state["chars"][key]
            ch.setdefault("num", num)
            ch["form"] = state.get("form", "corefolder")
            ch["work_key"] = state.get("work_key", "#Works_NumberTales")
            ch["directory"] = f"char_{_fmt_num(num)}"
    return state


def _save_state(run_dir: Path, state: dict) -> None:
    state["updated_at"] = datetime.now().isoformat(timespec="seconds")
    _state_path(run_dir).write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _mark_done(state: dict, stage: str) -> None:
    done = state.setdefault("stages_done", [])
    if stage not in done:
        done.append(stage)


def _as_paths(items: "list[str] | None") -> list[Path]:
    return [Path(p) for p in (items or [])]


def _as_strs(items: "list[Path] | None") -> list[str]:
    return [str(p) for p in (items or [])]


# ──────────────────────────────────────────
# combined (合同) helpers
# ──────────────────────────────────────────

def _is_combined(state: dict) -> bool:
    """state が合同 (複数キャラ 1 枚合成) モードかどうか。"""
    return state.get("mode") == "combined"


def _resolve_arg_num(args: argparse.Namespace, state: dict) -> None:
    """--badge を run 内のキャラクター指定へ変換する。"""
    if getattr(args, "num", None) is None:
        return
    num, _, work_key = resolve_target(args.num, state["form"], state["work_key"])
    if not _is_combined(state):
        args.num = num
        return
    for key, ch in state["chars"].items():
        if str(ch["num"]) == str(num) and ch["work_key"] == work_key:
            args.num = key
            return
    sys.exit(f"[ERROR] {args.num} ({work_key}) はこの合同 run の対象に含まれません。")


# ──────────────────────────────────────────
# Stage 1: プロンプト生成 + run-dir / state 作成
# ──────────────────────────────────────────

def _screen_stage1(records: list[dict], args: argparse.Namespace, scene: str,
                   revisions: "list[str] | None") -> "dict | None":
    """通しのパイプラインと同じ、生成前のガイドラインの判定。当たる・判定できなければ state を作らずに止める。"""
    from types import SimpleNamespace

    result = SimpleNamespace(status="ok", errors=[], content_screening=None)
    if _screen_content(result, records, args.permit, scene=scene, style=args.style,
                       composition=args.composition, background=args.background, revisions=revisions):
        sys.exit(f"[ERROR] Stage1: {' / '.join(result.errors)}")
    return result.content_screening


def _stage1_combined(args: argparse.Namespace) -> None:
    """合同 (複数キャラ 1 枚合成) の stage1。

    全キャラ分のプロンプトを生成し、run-dir/state を combined モードで作成する。
    state["chars"] にキャラごとの作業領域 (record/prompts/stage3/stage4/best)
    を確保する。以降 stage2-4 は --num でキャラを指定し、stage5 で全員を 1 枚に合成する。
    """
    nums = [value for part in args.nums.split(",") if (value := part.strip())]
    if len(nums) < 2:
        sys.exit("[ERROR] --nums は 2 件以上を指定してください (例: 24,42)。")
    cast = _resolve_cast(nums, args.form, args.work)
    first = cast[0]

    records: list[dict] = []
    for target in cast:
        rec = find_character(target.num, target.work_key)
        if rec is None:
            sys.exit(f"[ERROR] キャラクター #{target.num} ({target.work_key}) が見つかりません。")
        permitted, gate = apply_generation_gate(rec, usage="image", num=target.num, printer=print)
        if not permitted or gate["axis"] == "rights":
            sys.exit("[ERROR] AI 利用が許可されていないため中止しました。")
        records.append(rec)

    start = datetime.now()
    mixed = any(target.work_key != first.work_key for target in cast)
    run_dir = build_run_output_dir(
        provider="pipeline", num=first.num, form=first.form,
        base_dir=args.out, timestamp=start,
        nums=[target.key if mixed else target.num for target in cast],
    )

    scene = args.scene
    if not scene:
        scene = generate_random_scene(records[0], first.form) or ""
        if scene:
            print(f"[Stage1] シーン: {scene} (先頭キャラから自動生成)")

    revisions = None
    if args.revisions:
        revisions = [
            r for r in args.revisions.replace(";", "\n").splitlines() if r.strip()
        ]
    screening = _screen_stage1(records, args, scene, revisions)

    stage1_dir = run_dir / "stage1_prompt"
    chars: dict[str, dict] = {}
    for target, rec in zip(cast, records):
        prompts = refine_prompt_dual(
            rec, target.form, scene=scene, style=args.style,
            composition=args.composition, background=args.background, refine_gemini=False,
        )
        char_stage1_dir = stage1_dir / target.directory
        char_stage1_dir.mkdir(parents=True, exist_ok=True)
        _save_stage1(char_stage1_dir, prompts)
        chars[target.key] = {
            "num": target.num,
            "form": target.form,
            "work_key": target.work_key,
            "directory": target.directory,
            "record": rec,
            "prompts": prompts,
            "stage3": {"gemini": []},
            "stage4": {"corrected": [], "passed": [], "needs_regen": [],
                       "all": [], "_processed_rough": []},
            "best": [],
        }

    state = {
        "mode": "combined",
        "nums": [target.num for target in cast],
        "form": first.form,
        "work_key": first.work_key,
        "char_keys": [target.key for target in cast],
        "scene": scene,
        "style": args.style,
        "composition": args.composition,
        "background": args.background,
        "skip_canva": False,
        "correction_mode": args.correction_mode,
        "iterate_from": args.iterate_from,
        "revisions": revisions,
        "permits": args.permit,
        "content_screening": screening,
        "chars": chars,
        "stage5": {"synth": [], "canva": [], "all": []},
        "stages_done": [],
        "created_at": start.isoformat(timespec="seconds"),
    }
    _mark_done(state, "stage1")
    _save_state(run_dir, state)

    print(f"[Stage1] done (combined) - {len(nums)} キャラ分のプロンプト生成完了 / "
          f"シーン: {scene or '(自動生成失敗)'}")
    print(f"RUN_DIR={run_dir}")


def cmd_stage1(args: argparse.Namespace) -> None:
    if getattr(args, "nums", None):
        return _stage1_combined(args)
    if args.num is None:
        sys.exit("[ERROR] stage1 は --num (単体) か --nums (合同) のいずれかが必要です。")

    args.num, args.form, args.work = resolve_target(args.num, args.form, args.work)
    record = find_character(args.num, args.work)
    if record is None:
        sys.exit(f"[ERROR] キャラクター #{args.num} ({args.work}) が見つかりません。")
    permitted, gate = apply_generation_gate(record, usage="image", num=args.num, printer=print)
    if not permitted or gate["axis"] == "rights":
        sys.exit("[ERROR] AI 利用が許可されていないため中止しました。")

    start = datetime.now()
    run_dir = build_run_output_dir(
        provider="pipeline", num=args.num, form=args.form,
        base_dir=args.out, timestamp=start,
    )
    stage1_dir = run_dir / "stage1_prompt"
    stage1_dir.mkdir(parents=True, exist_ok=True)

    scene = args.scene
    if not scene:
        scene = generate_random_scene(record, args.form) or ""
        if scene:
            print(f"[Stage1] シーン: {scene} (自動生成)")

    revisions = None
    if args.revisions:
        revisions = [
            r for r in args.revisions.replace(";", "\n").splitlines() if r.strip()
        ]
    screening = _screen_stage1([record], args, scene, revisions)

    prompts = refine_prompt_dual(
        record, args.form,
        scene=scene, style=args.style,
        composition=args.composition, background=args.background, refine_gemini=False,
    )
    _save_stage1(stage1_dir, prompts)

    state = {
        "num": args.num,
        "form": args.form,
        "work_key": args.work,
        "scene": scene,
        "style": args.style,
        "composition": args.composition,
        "background": args.background,
        "skip_canva": False,
        "correction_mode": args.correction_mode,
        "iterate_from": args.iterate_from,
        "revisions": revisions,
        "permits": args.permit,
        "content_screening": screening,
        "prompts": prompts,
        "record": record,          # JSON シリアライズ可能 (DB 由来)
        "stage3": {},
        "stage4": {"corrected": [], "passed": [], "needs_regen": [], "all": []},
        "stage5": {"synth": [], "canva": [], "all": []},
        "stages_done": [],
        "created_at": start.isoformat(timespec="seconds"),
    }
    _mark_done(state, "stage1")
    _save_state(run_dir, state)

    print(f"[Stage1] done - OpenAI {len(prompts['openai'])}chars / "
          f"Gemini {len(prompts['gemini'])}chars")
    # オーケストレータが run-dir を拾えるよう最終行に明示出力
    print(f"RUN_DIR={run_dir}")


# ──────────────────────────────────────────
# Stage 2: キャラクター DB データ取得
# ──────────────────────────────────────────

def cmd_stage2(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir)
    state = _load_state(run_dir)
    _resolve_arg_num(args, state)
    decision = getattr(args, "reference_decision", None)
    confirm = None
    if decision:
        # 先に失敗を提示した対象にだけ回答を適用する。事前の一括承認は禁止。
        def confirm(warning: dict) -> bool:
            return decision == "continue"
        dirs = [run_dir / "stage2_db" / "design_reference"]
        if _is_combined(state):
            if not args.num:
                sys.exit("--reference-decision は --num で警告対象を指定してください。")
            directory = state["chars"][str(args.num)]["directory"]
            dirs = [run_dir / directory / "stage2_db" / "design_reference"]
        for directory in dirs:
            meta = directory / "run_meta.json"
            if not meta.exists() or json.loads(meta.read_text(encoding="utf-8")).get("status") != "awaiting_confirmation":
                sys.exit("回答対象の確認待ちがありません。先に stage2 を実行してください。")

    if _is_combined(state):
        keys = [str(args.num)] if getattr(args, "num", None) is not None else state["char_keys"]
        for key in keys:
            ch = state["chars"][key]
            cd = collect_character_data(ch["num"], ch["form"], run_dir / ch["directory"], ch["work_key"], confirm)
            if cd is None:
                sys.exit(f"[ERROR] Stage2: キャラクター #{key} のデータ取得に失敗。")
            ch["record"] = cd["record"]
            ch["references"] = cd["references"]
            ch["spec"] = cd["spec"]
            ch["prompts"] = add_design_reference(ch["prompts"], cd["spec"])
            print(f"  [Stage2] #{key} OK - 参照 "
                  f"{len(cd['references']['urls'])}URL / "
                  f"{len(cd['references']['local_paths'])}local / "
                  f"違反チェック {len(cd['spec']['violation_features'])}件")
        _mark_done(state, "stage2")
        _save_state(run_dir, state)
        return

    char_data = collect_character_data(
        state["num"], state["form"], run_dir, state["work_key"], confirm
    )
    if char_data is None:
        sys.exit(f"[ERROR] Stage2: キャラクター #{state['num']} のデータ取得に失敗。")

    state["record"] = char_data["record"]
    state["references"] = char_data["references"]
    state["spec"] = char_data["spec"]
    state["prompts"] = add_design_reference(state["prompts"], char_data["spec"])
    _mark_done(state, "stage2")
    _save_state(run_dir, state)

    print(f"[Stage2] done - 参照 {len(char_data['references']['urls'])}URL / "
          f"{len(char_data['references']['local_paths'])}local / "
          f"違反チェック {len(char_data['spec']['violation_features'])}件")


# ──────────────────────────────────────────
# Stage 3: ラフ生成 (呼び出し単位で追記)
# ──────────────────────────────────────────

def cmd_stage3(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir)
    state = _load_state(run_dir)
    _resolve_arg_num(args, state)
    # 既定枚数は通しパイプラインと同じ (単体 5 / 合同 3 枚×キャラ)。--count は明示指定時のみ上書き
    count = args.count or (_MULTI_ROUGH_PER_CHAR if _is_combined(state) else _ROUGH_COUNT)

    if _is_combined(state):
        key = getattr(args, "num", None)
        if key is None:
            sys.exit("[ERROR] Stage3(合同): --num でラフ生成するキャラを指定してください。")
        ch = state["chars"][str(key)]
        if not ch.get("spec", {}).get("design_reference"):
            sys.exit(f"[ERROR] Stage3(合同): #{key} は先に stage2 を実行してください (spec 未取得)。")

        from src.gemini.generate import generate_image
        rough_dir = run_dir / ch["directory"] / "stage3_rough"
        rough_dir.mkdir(parents=True, exist_ok=True)
        base_prompt = (ch["prompts"].get("base_gemini", "")
                       or ch["prompts"].get("gemini", ""))
        if state.get("iterate_from") and state.get("revisions"):
            from src.utils.dataset import _build_revision_block
            base_prompt = _build_revision_block(state["revisions"]) + "\n\n" + base_prompt
        try:
            paths = generate_image(
                num=ch["num"], form=ch["form"], work_key=ch["work_key"],
                out_dir=str(rough_dir), count=count,
                prompt_override=base_prompt,
                skip_ref_urls=True,
                iterate_from=state.get("iterate_from"),
            )
        except (SystemExit, Exception) as err:  # noqa: BLE001
            paths = []
            print(f"[WARN] Stage3(合同) #{key}: {type(err).__name__}: {err}")

        bucket = ch["stage3"].setdefault("gemini", [])
        for p in _as_strs(paths):
            if p not in bucket:
                bucket.append(p)
        _mark_done(state, "stage3")
        _save_state(run_dir, state)
        print(f"[Stage3] #{key} +{len(paths)}枚 / 累計 gemini {len(bucket)}枚")
        return

    if not state.get("spec", {}).get("design_reference"):
        sys.exit("[ERROR] Stage3: 先に stage2 を実行してください (spec 未取得)。")

    rough = generate_rough_images(
        state["record"], state["form"],
        prompts=state["prompts"],
        pipeline_dir=run_dir,
        count=count,
        work_key=state["work_key"],
        scene=state.get("scene", ""),
        background=state.get("background", ""),
        style=state.get("style", ""),
        iterate_from=state.get("iterate_from"),
        revisions=state.get("revisions"),
    )

    s3 = state.setdefault("stage3", {})
    for key, paths in rough.items():
        bucket = s3.setdefault(key, [])
        for p in _as_strs(paths):
            if p not in bucket:
                bucket.append(p)
    _mark_done(state, "stage3")
    _save_state(run_dir, state)

    total = len(s3.get("gemini", []))
    print(f"[Stage3] +{len(rough.get('gemini', []))}枚 / 累計 gemini {total}枚")


# ──────────────────────────────────────────
# Stage 4: 違反修正 (--limit/--offset で部分処理可)
# ──────────────────────────────────────────

def _record_stage4_batch(s4: dict, corrected: dict, selected: list[str]) -> None:
    unverified = _as_strs(corrected.get("unverified"))
    s4["unverified"] = [p for p in s4.get("unverified", []) if p not in selected] + unverified
    s4["needs_regen"] = [p for p in s4.get("needs_regen", []) if p not in selected] + _as_strs(corrected.get("needs_regen"))
    blocked = s4.setdefault("content_blocked", [])     # 修正後も禁止事項が残った画像（清書に使わない）
    blocked.extend(p for p in _as_strs(corrected.get("content_blocked")) if p not in blocked)
    for key in ("corrected", "passed"):
        bucket = s4.setdefault(key, [])
        for p in _as_strs(corrected.get(key)):
            if p not in bucket:
                bucket.append(p)
    findings = s4.setdefault("findings", {})
    findings.update(corrected.get("findings", {}))
    # 通しの実行と同じ並べ方（左右の反転が残るラフを後ろへ）。先頭が合同の清書の参照になる
    s4["all"] = sorted(dict.fromkeys([*s4["passed"], *s4["corrected"]]), key=rough_order(findings))
    inspected = s4.setdefault("inspected_passed", [])
    inspected.extend(p for p in _as_strs(corrected.get("inspected_passed")) if p not in inspected)
    processed = [p for p in s4.get("_processed_rough", []) if p not in selected]
    s4["_processed_rough"] = processed + [p for p in selected if p not in unverified and p not in s4["needs_regen"]]


def cmd_stage4(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir)
    state = _load_state(run_dir)
    _resolve_arg_num(args, state)

    if _is_combined(state):
        key = getattr(args, "num", None)
        if key is None:
            sys.exit("[ERROR] Stage4(合同): --num で違反修正するキャラを指定してください。")
        ch = state["chars"][str(key)]
        if "spec" not in ch:
            sys.exit(f"[ERROR] Stage4(合同): #{key} は先に stage2/stage3 を実行してください。")

        all_rough = ch["stage3"].get("gemini", [])
        if not all_rough:
            sys.exit(f"[ERROR] Stage4(合同): #{key} のラフがありません。先に stage3 を実行してください。")

        s4 = ch["stage4"]
        done_set = set(s4.get("_processed_rough", [])) - set(s4.get("needs_regen", []))
        pending = [p for p in all_rough if p not in done_set]
        sel = pending[args.offset:]
        if args.limit and args.limit > 0:
            sel = sel[: args.limit]

        if sel:
            corrected = correct_rough_images(
                ch["record"], ch["form"],
                scene=state.get("scene", ""),
                rough_results={"gemini": _as_paths(sel)},
                char_spec={**ch["spec"], "inspection_joint_rough": True},
                prompts=ch["prompts"],
                pipeline_dir=run_dir / ch["directory"],
                work_key=ch["work_key"],
                correction_mode=state.get("correction_mode", "t2i"),
            )
            _record_stage4_batch(s4, corrected, sel)
        else:
            print(f"[Stage4](合同) #{key}: 未処理のラフなし。ベスト選定のみ更新します。")

        best = [p for p in (s4.get("all") or []) if p not in s4.get("needs_regen", [])][:1]
        ch["best"] = best
        _mark_done(state, "stage4")
        _save_state(run_dir, state)
        best_name = Path(best[0]).name if best else "(none)"
        print(f"[Stage4] #{key} 処理 {len(sel)}枚 / corrected {len(s4['corrected'])} "
              f"passed {len(s4['passed'])} / ベスト → {best_name}")
        return

    if "spec" not in state:
        sys.exit("[ERROR] Stage4: 先に stage2 を実行してください (spec 未取得)。")

    all_rough = state.get("stage3", {}).get("gemini", [])
    if not all_rough:
        sys.exit("[ERROR] Stage4: ラフ画像がありません。先に stage3 を実行してください。")

    # 既に処理済みのラフを除外し、未処理分から limit/offset で選択
    done_set = set(state["stage4"].get("_processed_rough", [])) - set(state["stage4"].get("needs_regen", []))
    pending = [p for p in all_rough if p not in done_set]
    sel = pending[args.offset:]
    if args.limit and args.limit > 0:
        sel = sel[: args.limit]
    if not sel:
        print("[Stage4] 未処理のラフがありません。スキップします。")
        return

    rough_results = {"gemini": _as_paths(sel)}
    corrected = correct_rough_images(
        state["record"], state["form"],
        scene=state.get("scene", ""),
        rough_results=rough_results,
        char_spec=state["spec"],
        prompts=state["prompts"],
        pipeline_dir=run_dir,
        work_key=state["work_key"],
        correction_mode=state.get("correction_mode", "t2i"),
    )

    s4 = state["stage4"]
    _record_stage4_batch(s4, corrected, sel)
    _mark_done(state, "stage4")
    _save_state(run_dir, state)

    print(f"[Stage4] 処理 {len(sel)}枚 / 累計 corrected {len(s4['corrected'])} "
          f"passed {len(s4['passed'])} all {len(s4['all'])}")


# ──────────────────────────────────────────
# Stage 5: 合成完成画像と Canva 仕上げ
# ──────────────────────────────────────────

def cmd_stage5(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir)
    state = _load_state(run_dir)

    def save_review(paths, cast):
        from src.pipeline.tripo_review import check_first_final
        if getattr(args, "tripo_check", False):
            prompt = _append_revision_instructions(
                f"{state.get('scene', '')}\n{state.get('composition', '')}", state.get("revisions"))
            review = check_first_final(paths, run_dir, cast, prompt)
            state["stage5"].setdefault("tripo_reviews", []).append(review)

    skip_canva = state.get("skip_canva", False) if getattr(args, "with_canva", None) is None else not args.with_canva
    if _is_combined(state):
        keys = state["char_keys"]
        characters = [state["chars"][key] for key in keys]
        records = [ch["record"] for ch in characters]
        forms = [ch["form"] for ch in characters]
        primary_work = characters[0]["work_key"]
        bests: list[Path] = []
        missing: list[str] = []
        for key, ch in zip(keys, characters):
            b = ch.get("best") or []
            if b and b[0] not in ch.get("stage4", {}).get("needs_regen", []):
                bests.append(Path(b[0]))
            else:
                missing.append(key)
        if missing:
            sys.exit(
                f"[ERROR] Stage5(合同): {missing} のベスト未確定。"
                " 先に各キャラの stage3/stage4 を実行してください。"
            )

        from src.pipeline.design_reference import design_reference_block

        def joint_prompt(has_guide: bool) -> str:
            text = _build_multi_char_composition_prompt(
                records, forms, state.get("scene", ""),
                has_comp_rough=has_guide, shape_only=True,
            )
            for ch in characters:
                if ch.get("spec", {}).get("design_reference"):
                    text += "\n" + design_reference_block(ch["spec"]["design_reference"])
            return text

        findings = {path: issues for ch in characters
                    for path, issues in ch.get("stage4", {}).get("findings", {}).items()}
        composition_prompt = joint_prompt(False) + final_review.rough_findings(bests, findings)
        # 描き直しは修正する清書を参照1（構図ガイド）に、各キャラクターを参照2以降に添付する
        retry_prompt = joint_prompt(True) + final_review.rough_findings(bests, findings, start=2)
        synth_dir = run_dir / "stage5_final" / "synth"
        officials = [official_style_refs(ch.get("prompts", {})) for ch in characters]
        details = [ch.get("spec", {}).get("detail_reference_paths", []) for ch in characters]
        synth = _compose_multi_char(
            records[0], forms[0],
            char_renders=bests,
            composition_prompt=composition_prompt,
            synth_dir=synth_dir,
            work_key=primary_work,
            count=args.count or _STAGE5_SYNTH_COUNT,
            detail_refs=[p for group in details for p in group],
            ref_labels=_joint_ref_labels(records, bests, details, officials=officials, forms=forms),
            official_refs=[path for group in officials for path in group],
            shape_only=True,
            cast_records=records,
        )
        s5 = state.setdefault("stage5", {"synth": [], "canva": [], "all": []})
        cast = list(zip(records, forms))
        members = [final_review.Member(ch["record"], ch["form"], ch["spec"], ch.get("prompts", {}))
                   for ch in characters]
        renders = [next(iter(_as_paths(ch.get("stage4", {}).get("inspected_passed"))), None) for ch in characters]
        synth = _review_joint_finals(
            synth, members, renders, bests, run_dir, primary_work, retry_prompt, s5,
            scene=state.get("scene", ""),
        )
        finished = finish_canva(synth, cast, run_dir / "stage5_final", primary_work, skip_canva, s5)
        for key, paths in finished.items():
            bucket = s5.setdefault(key, [])
            for path in _as_strs(paths):
                if path not in bucket:
                    bucket.append(path)
        save_review(synth, cast)
        _mark_done(state, "stage5")
        _save_state(run_dir, state)
        print(f"[Stage5] +{len(synth)}枚 合成 / 累計 完成 {len(s5['all'])}枚 "
              f"(参照: {len(bests)} キャラ)")
        for p in s5["all"]:
            print(f"  FINAL={p}")
        return

    s4 = state.get("stage4", {})
    if not s4.get("all"):
        sys.exit("[ERROR] Stage5: 修正済み画像がありません。先に stage4 を実行してください。")


    corrected_results = {
        "corrected": _as_paths(s4.get("corrected")),
        "passed": _as_paths(s4.get("passed")),
        "all": _as_paths(s4.get("all")),
        "findings": s4.get("findings", {}),
        "needs_regen": _as_paths(s4.get("needs_regen")),
        "unverified": _as_paths(s4.get("unverified")),
        "inspected_passed": _as_paths(s4.get("inspected_passed")),
    }
    s5 = state.setdefault("stage5", {"synth": [], "canva": [], "all": []})
    final = generate_final_images(
        state["record"], state["form"],
        corrected_results=corrected_results,
        pipeline_dir=run_dir,
        work_key=state["work_key"],
        skip_canva=skip_canva,
        prompts=state.get("prompts"),
        count=args.count,
        char_spec=state.get("spec"),
        review_log=s5,
        scene=state.get("scene", ""),
    )

    # 呼び出し単位の追記 (1 枚ずつ複数回呼ぶ運用に対応)
    for key in ("synth", "canva"):
        bucket = s5.setdefault(key, [])
        for p in _as_strs(final.get(key)):
            if p not in bucket:
                bucket.append(p)
    # 実行ごとの採用画像を保持する（Canvaが途中で利用制限に達したときの原画も含む）。
    s5["all"] = list(dict.fromkeys([*s5.get("all", []), *_as_strs(final["all"])]))
    save_review(final["all"], [(state["record"], state["form"])])
    _mark_done(state, "stage5")
    _save_state(run_dir, state)

    print(f"[Stage5] +{len(final.get('synth') or [])}枚 / 累計 完成 {len(s5['all'])}枚")
    for p in s5["all"]:
        print(f"  FINAL={p}")


# ──────────────────────────────────────────
# status
# ──────────────────────────────────────────

def cmd_status(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir)
    state = _load_state(run_dir)
    done = state.get("stages_done", [])

    if _is_combined(state):
        print(f"run_dir : {run_dir}")
        print(f"mode    : combined / nums={state['char_keys']} / "
              f"scene={state.get('scene','')[:40]}")
        print(f"done    : {', '.join(done) or '(none)'}")
        for key in state["char_keys"]:
            ch = state["chars"][key]
            s4 = ch.get("stage4", {})
            print(f"  #{key} ({ch['form']}) : rough {len(ch.get('stage3',{}).get('gemini',[]))} / "
                  f"s4 corrected {len(s4.get('corrected',[]))} passed {len(s4.get('passed',[]))} "
                  f"/ best {len(ch.get('best',[]))}")
        print(f"stage5  : 合成 {len(state.get('stage5',{}).get('all',[]))}枚")
        return

    print(f"run_dir : {run_dir}")
    print(f"char    : #{_fmt_num(state['num'])} / {state['form']} / scene={state.get('scene','')[:40]}")
    print(f"done    : {', '.join(done) or '(none)'}")
    print(f"stage3  : gemini {len(state.get('stage3',{}).get('gemini',[]))}枚")
    s4 = state.get("stage4", {})
    print(f"stage4  : corrected {len(s4.get('corrected',[]))} / "
          f"passed {len(s4.get('passed',[]))} / all {len(s4.get('all',[]))}")
    print(f"stage5  : all {len(state.get('stage5',{}).get('all',[]))}枚")


# ──────────────────────────────────────────
# argparse
# ──────────────────────────────────────────

def _add_run_dir(p: argparse.ArgumentParser) -> None:
    p.add_argument("--run-dir", required=True, help="stage1 が作成した run-dir パス")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="マルチLLMパイプラインのステージ分割実行 CLI"
    )
    sub = parser.add_subparsers(dest="stage", required=True)

    p1 = sub.add_parser("stage1", help="プロンプト生成 + run-dir/state 作成")
    p1.add_argument("--badge", "--num", dest="num", default=None, help="キャラクターのバッジ/番号 (単体, DB の Num_Badge, 例: 57 / 2B)")
    p1.add_argument("--nums", default=None,
                    help="合同生成: バッジをカンマ区切り (例: 24,42 / NTS-78,SCG-NNE)。2件以上で合同モード")
    p1.add_argument("--form", choices=["corefolder", "humanoid"], default="corefolder")
    p1.add_argument("--work", default="#Works_NumberTales", help="作品キー")
    p1.add_argument("--out", default=None, help="出力ベースディレクトリ")
    p1.add_argument("--scene", default="", help="シーン (省略時は自動生成)")
    p1.add_argument("--style", default="", help="作風ヒント")
    p1.add_argument("--composition", default="", help="構図ヒント")
    p1.add_argument("--background", default="", help="背景ヒント")
    p1.add_argument("--correction-mode", choices=["t2i", "stage3"], default="t2i",
                    dest="correction_mode")
    p1.add_argument("--iterate-from", default=None, dest="iterate_from",
                    help="i2i 起点画像/run-dir")
    p1.add_argument("--revisions", default=None, help="i2i 修正指示 (';'/改行区切り)")
    p1.add_argument("--permit", action="append", default=[], metavar="項目",
                    help="原著作者の許可を得たガイドラインの要許可の項目（繰り返して指定。以降の stage にも効く）")
    p1.set_defaults(func=cmd_stage1)

    p2 = sub.add_parser("stage2", help="キャラクター DB データ取得")
    _add_run_dir(p2)
    p2.add_argument("--badge", "--num", dest="num", default=None,
                    help="合同時: 対象キャラを 1 体に限定 (省略時は全キャラ)")
    p2.set_defaults(func=cmd_stage2)
    p2.add_argument("--reference-decision", choices=["continue", "cancel"],
                    help="提示済みの画像観察失敗への利用者の回答。合同時は --num 必須")

    p3 = sub.add_parser("stage3", help="ラフ生成 (既定: 単体 5 枚 / 合同 3 枚, 追記式)")
    _add_run_dir(p3)
    p3.add_argument("--badge", "--num", dest="num", default=None,
                    help="合同時: ラフ生成するキャラのバッジ (合同では必須)")
    p3.add_argument("--count", type=int, default=None,
                    choices=range(1, 6), help="今回生成する枚数 (1-5, 既定: 単体 5 / 合同 3)")
    p3.set_defaults(func=cmd_stage3)

    p4 = sub.add_parser("stage4", help="違反修正 (部分処理可)")
    _add_run_dir(p4)
    p4.add_argument("--badge", "--num", dest="num", default=None,
                    help="合同時: 違反修正するキャラのバッジ (合同では必須)")
    p4.add_argument("--limit", type=int, default=0,
                    help="今回処理する枚数上限 (0=未処理全部)")
    p4.add_argument("--offset", type=int, default=0, help="未処理リストの開始位置")
    p4.set_defaults(func=cmd_stage4)

    p5 = sub.add_parser("stage5", help="合成完成画像 (既定 3 枚、Canva 連携時は仕上げ、追記式)")
    p5.add_argument("--tripo-check", action=argparse.BooleanOptionalAction, default=True, help="今回の完成画像の先頭1枚をTripoとOpenAIで構造検査（追加課金）")
    _add_run_dir(p5)
    p5.add_argument("--count", type=int, default=None,
                    help="合成枚数 (既定 3)。繰り返し呼ぶと追記")
    p5.add_argument("--skip-canva", dest="with_canva", action="store_false", default=None)
    p5.add_argument("--with-canva", action="store_true", default=None,
                    help="also run Canva finishing (only where api.canva.com reachable)")
    p5.set_defaults(func=cmd_stage5)

    ps = sub.add_parser("status", help="show progress")
    _add_run_dir(ps)
    ps.set_defaults(func=cmd_status)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    # 許可は stage1 で state に残し、以降の stage でもプロンプト・検査の制限に同じものを当てる
    permits = getattr(args, "permit", None)
    if getattr(args, "run_dir", None) and _state_path(Path(args.run_dir)).exists():
        permits = _load_state(Path(args.run_dir)).get("permits")
    try:
        with content_policy.permits_scope(permits):
            args.func(args)
    except (ReferenceConfirmationRequired, ReferenceCancelled) as exc:
        print(f"[確認待ち/中止] {exc}")
        sys.exit(2)


if __name__ == "__main__":
    main()
