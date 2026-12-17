"""prompt-pack: 定額のチャット（Gemini アプリ等）で確定した構図を、パイプラインへ渡す受け渡し形式 (Issue #112)。

チャットで決まるのは場面・構図・作風の言い回しまで。キャラクターの見た目はパイプラインが創作 DB から組み立てるので、
pack には DB の特徴（耳・尻尾・髪色など）を書かない。チャットで作った画像もパイプラインには入れない。

形式 (YAML, ``_ideas/approved/YYYYMMDD_<slug>.yaml``)::

    schema: prompt-pack/v1
    approved_by: radiann          # 確定した人（必須）
    tested_in: gemini-app         # 試した場所（任意）
    target:
      num: 25                     # 1 体だけ（v1 は単体生成のみ）
      form: humanoid              # corefolder / humanoid
    scene: "図書館で本を読んでいる"   # 必須
    composition: "斜め前から、上半身"
    style: ""
    background: ""
    prompt_additions: |           # チャットで効いた言い回し（任意）
      午後のやわらかい自然光
    avoid: ["文字", "背景の人物"]   # 描かないもの（任意）
    run:
      rough_count: 3              # ラフの枚数（2〜5。省略時はパイプラインの既定 5）
      final_count: 1              # 完成画像の枚数（1〜3。省略時は既定 3。3段との比較では 1 にそろえる, #119）
      observation_cache: true     # 公式画の観察を実行をまたいで使い回す（省略時は使わない, #119）
      route: five_stage           # 生成の経路（five_stage か three_stage。省略時は five_stage, #119）
      candidate_count: 3          # 3段の清書の候補の枚数（2〜3。three_stage のときだけ。省略時は 3）
    notes: "Gemini 試行 2026-12-12 の 1 枚目"

読み込みは :func:`load_pack`（ファイルのパスか YAML の文字列）。:meth:`PromptPack.generate_kwargs` が
``run_image_pipeline`` の引数に写す。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCHEMA = "prompt-pack/v1"
ROUGH_COUNT_MIN = 2     # Stage 5 の合成はラフを 2 枚まで添付する (final_generator)。それより減らすと合成の材料が足りない
ROUGH_COUNT_MAX = 5     # パイプラインの既定 (_ROUGH_COUNT)。pack で増やすことはしない
FINAL_COUNT_MIN = 1
FINAL_COUNT_MAX = 3     # 完成画像の既定 (final_generator._FINAL_IMAGE_COUNT)。pack で増やすことはしない
_FORMS = ("corefolder", "humanoid")
_TEXT_LIMITS = {"scene": 600, "composition": 200, "style": 200, "background": 200, "prompt_additions": 600}
_KNOWN_KEYS = {"schema", "approved_by", "tested_in", "target", "scene", "composition", "style", "background",
               "prompt_additions", "avoid", "run", "notes", "sc"}
_TARGET_KEYS = {"num", "form"}
_RUN_KEYS = {"rough_count", "final_count", "observation_cache", "route", "candidate_count"}
SCENE_TEXT_MAX = 600    # 補足と描かないものを足した場面の文の上限。MCP の scene と同じ（CLI と MCP で同じ pack を使えるように）


@dataclass(frozen=True)
class PromptPack:
    """読み込んで検証した prompt-pack。"""

    num: int | str
    form: str
    scene: str
    approved_by: str
    composition: str = ""
    style: str = ""
    background: str = ""
    prompt_additions: str = ""
    avoid: tuple[str, ...] = ()
    rough_count: int | None = None
    final_count: int | None = None
    observation_cache: bool = False
    route: str = "five_stage"
    candidate_count: int | None = None
    tested_in: str = ""
    notes: str = ""
    source: str = ""
    raw: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)

    def scene_text(self) -> str:
        """パイプラインへ渡す場面の文。チャットで効いた言い回しと、描かないものを後ろに足す。"""
        parts = [self.scene]
        if self.prompt_additions:
            parts.append(f"補足: {self.prompt_additions}")
        if self.avoid:
            parts.append("描かないもの: " + "、".join(self.avoid))
        return "; ".join(parts)

    def generate_kwargs(self) -> dict[str, Any]:
        """``run_image_pipeline`` に渡す引数。"""
        return {
            "num": self.num, "form": self.form, "scene": self.scene_text(),
            "composition": self.composition, "style": self.style, "background": self.background,
            "rough_count": self.rough_count,
        }

    def run_options(self) -> dict[str, Any]:
        """``run_image_pipeline`` に渡す実行の設定（場面などの入力と分けて、MCP の入力欄に混ぜない）。"""
        return {"final_count": self.final_count, "observation_cache": self.observation_cache,
                "route": self.route, "candidate_count": self.candidate_count}

    def meta(self) -> dict[str, Any]:
        """実行記録に残す pack の要約。"""
        return {"schema": SCHEMA, "source": self.source, "approved_by": self.approved_by,
                "tested_in": self.tested_in, "notes": self.notes, "rough_count": self.rough_count,
                "final_count": self.final_count, "observation_cache": self.observation_cache,
                "route": self.route, "candidate_count": self.candidate_count}


def _text(data: dict, key: str) -> str:
    value = data.get(key, "")
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"prompt-pack の {key} は文字列で書いてください。")
    value = value.strip()
    limit = _TEXT_LIMITS.get(key)
    if limit and len(value) > limit:
        raise ValueError(f"prompt-pack の {key} が長すぎます（{len(value)} 文字。上限 {limit}）。")
    return value


def parse_pack(data: Any, *, source: str = "") -> PromptPack:
    """YAML を読んだ辞書を検証して :class:`PromptPack` にする。合わないところは ValueError。"""
    if not isinstance(data, dict):
        raise ValueError("prompt-pack は YAML の対応表（key: value）で書いてください。")
    if data.get("schema") != SCHEMA:
        raise ValueError(f"prompt-pack の schema は {SCHEMA!r} にしてください（今は {data.get('schema')!r}）。")
    _reject_unknown(data, _KNOWN_KEYS, "最上位")
    approved_by = _text(data, "approved_by")
    if not approved_by:
        raise ValueError("prompt-pack の approved_by（確定した人）が空です。確定していない案は渡さないでください。")

    target = data.get("target")
    if not isinstance(target, dict):
        raise ValueError("prompt-pack の target に num と form を書いてください。")
    if "nums" in target:
        raise ValueError("prompt-pack v1 は単体生成だけです。target.nums ではなく target.num に 1 体を書いてください。")
    _reject_unknown(target, _TARGET_KEYS, "target")
    num = target.get("num")
    if isinstance(num, bool) or not isinstance(num, (int, str)) or (isinstance(num, str) and not num.strip()):
        raise ValueError("prompt-pack の target.num（バッジか番号）が空です。")
    if isinstance(num, int) and num < 1:
        raise ValueError(f"prompt-pack の target.num は 1 以上にしてください: {num}")
    form = target.get("form", "corefolder")
    if form not in _FORMS:
        raise ValueError(f"prompt-pack の target.form は {' / '.join(_FORMS)} のどれかにしてください: {form!r}")

    scene = _text(data, "scene")
    if not scene:
        raise ValueError("prompt-pack の scene（場面）が空です。")

    avoid = data.get("avoid") or []
    if isinstance(avoid, str):
        avoid = [avoid]
    if not isinstance(avoid, list) or not all(isinstance(item, str) for item in avoid):
        raise ValueError("prompt-pack の avoid は文字列のリストで書いてください。")

    run = data.get("run")
    if run is None:
        run = {}
    if not isinstance(run, dict):
        raise ValueError("prompt-pack の run は対応表で書いてください。")
    _reject_unknown(run, _RUN_KEYS, "run")
    rough_count = run.get("rough_count")
    if rough_count is not None:
        if isinstance(rough_count, bool) or not isinstance(rough_count, int) \
                or not ROUGH_COUNT_MIN <= rough_count <= ROUGH_COUNT_MAX:
            raise ValueError(
                f"prompt-pack の run.rough_count は {ROUGH_COUNT_MIN}〜{ROUGH_COUNT_MAX} の整数にしてください: {rough_count!r}")
    final_count = run.get("final_count")
    if final_count is not None:
        if isinstance(final_count, bool) or not isinstance(final_count, int) \
                or not FINAL_COUNT_MIN <= final_count <= FINAL_COUNT_MAX:
            raise ValueError(
                f"prompt-pack の run.final_count は {FINAL_COUNT_MIN}〜{FINAL_COUNT_MAX} の整数にしてください: {final_count!r}")
    observation_cache = run.get("observation_cache", False)
    if not isinstance(observation_cache, bool):
        raise ValueError(f"prompt-pack の run.observation_cache は true か false にしてください: {observation_cache!r}")
    route = run.get("route", "five_stage")
    candidate_count = run.get("candidate_count")
    if route != "five_stage" or candidate_count is not None:
        from src.pipeline.three_stage import check_acceptance

        try:    # 3段が受け付けない pack（コアフォルダ・完成画像 2 枚以上など）は読み込みで止める
            check_acceptance(route=route, form=form, from_pack=True, final_count=final_count,
                             candidate_count=candidate_count)
        except ValueError as err:
            raise ValueError(f"prompt-pack の run: {err}") from err

    pack = PromptPack(
        num=num.strip() if isinstance(num, str) else num, form=form, scene=scene, approved_by=approved_by,
        composition=_text(data, "composition"), style=_text(data, "style"), background=_text(data, "background"),
        prompt_additions=_text(data, "prompt_additions"),
        avoid=tuple(item.strip() for item in avoid if item.strip()), rough_count=rough_count,
        final_count=final_count, observation_cache=observation_cache, route=route,
        candidate_count=candidate_count, tested_in=_text(data, "tested_in"), notes=_text(data, "notes"), source=source, raw=dict(data),
    )
    if len(pack.scene_text()) > SCENE_TEXT_MAX:
        raise ValueError(
            f"prompt-pack の scene・prompt_additions・avoid を合わせた場面の文が長すぎます"
            f"（{len(pack.scene_text())} 文字。上限 {SCENE_TEXT_MAX}）。")
    return pack


def _reject_unknown(section: dict, allowed: set[str], name: str) -> None:
    """書き間違えた項目が黙って既定値に置き換わらないように止める（例: run.rough_counts でラフが 5 枚になる）。"""
    unknown = sorted(str(key) for key in set(section) - allowed)
    if unknown:
        raise ValueError(f"prompt-pack の {name} に知らない項目があります: {', '.join(unknown)}")


def load_pack(path_or_text: str, *, allow_path: bool = True) -> PromptPack:
    """prompt-pack を読む。.yaml / .yml のパスならそのファイルを、そうでなければ YAML の文字列として読む。

    allow_path=False ではファイルを読まず、本文だけを受け付ける（MCP のように利用者がサーバーのパスを渡せる入口）。
    """
    import yaml

    text, source = path_or_text, "inline"
    candidate = path_or_text.strip()
    if allow_path and candidate and "\n" not in candidate and len(candidate) < 1024:
        path = Path(candidate)
        if path.suffix.lower() in (".yaml", ".yml"):
            if not path.is_file():
                raise ValueError(f"prompt-pack のファイルが見つかりません: {candidate}")
            text, source = path.read_text(encoding="utf-8"), path.as_posix()
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as err:
        raise ValueError(f"prompt-pack の YAML を読めません: {err}") from err
    return parse_pack(data, source=source)
