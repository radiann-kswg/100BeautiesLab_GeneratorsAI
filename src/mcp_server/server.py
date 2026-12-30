#!/usr/bin/env python3
"""ナンバーテールズ画像生成パイプラインの MCP サーバ (FastMCP)。

`src.pipeline.image_pipeline` の各入口を MCP ツールとして公開する:

- numbertales_generate_character   : 単体キャラ生成 (run_image_pipeline)
- numbertales_generate_joint       : 合同生成      (run_combined_pipeline)
- numbertales_generate_from_natural: 自然文ディスパッチ (parse_generation_request)
- numbertales_iterate              : i2i 改稿       (run_image_pipeline + iterate_from)
- numbertales_job_status           : ジョブ進捗ポーリング
- numbertales_list_runs            : 直近ジョブ一覧

長時間処理のため生成系ツールは「ジョブ登録 → job_id 即返し」方式。
進捗・完成画像リンクは numbertales_job_status で取得する。

起動:
    # ローカル (stdio)
    python -m src.mcp_server.server
    # リモート (Cloud Run など、Streamable HTTP)
    MCP_TRANSPORT=streamable-http PORT=8080 python -m src.mcp_server.server
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import sys
import uuid
from contextlib import asynccontextmanager, redirect_stdout
from enum import Enum
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions
from mcp.server.fastmcp import FastMCP

from src.mcp_server import output_sink, state_store
from src.mcp_server.auth import SimpleOAuthProvider, register_consent_route
from src.mcp_server.jobs import MANAGER
from src.pipeline.prompt_pack import SCENE_TEXT_MAX
from src.utils.dataset import DESIGN_BRIEF_MAX_CHARS, design_brief_scope, resolve_badge, resolve_target

# ── サーバ設定 ──────────────────────────────────────────────────
SERVER_NAME = "numbertales_mcp"
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8080"))
# HTTP transport (GCE/Cloud Run) で OAuth を有効化する場合は公開 URL を設定する
# 例: https://mcp.numbertales-radiann.net
ISSUER_URL = os.getenv("MCP_ISSUER_URL", "").rstrip("/")
DEFAULT_WORK_KEY = "#Works_NumberTales"

# 認可は合言葉 (MCP_AUTH_PASSPHRASE) の確認画面を通す。未設定なら認可をすべて断る
# サインインの状態とジョブの記録は、HTTP で公開するときだけ GCS にも置く (インスタンスが入れ替わっても残すため)。
# 手元の stdio やテストでは置かない
_state = state_store.default_store() if ISSUER_URL else None
_oauth_provider = SimpleOAuthProvider(ISSUER_URL, store=_state) if ISSUER_URL else None
MANAGER.use_store(_state)
_auth_settings = (
    AuthSettings(
        issuer_url=ISSUER_URL,
        resource_server_url=None,
        client_registration_options=ClientRegistrationOptions(enabled=True),
    )
    if ISSUER_URL else None
)

@asynccontextmanager
async def _server_lifespan(server):
    # stdio の通信ストリーム確保後にパイプラインの print を stderr へ送る。
    # ジョブごとの redirect は競合するため、サーバーの全生存期間に適用する。
    with redirect_stdout(sys.stderr):
        yield {}


mcp = FastMCP(
    SERVER_NAME,
    host=HOST,
    port=PORT,
    auth_server_provider=_oauth_provider,
    auth=_auth_settings,
    lifespan=_server_lifespan,
)
if _oauth_provider:
    register_consent_route(mcp, _oauth_provider, "100BeautiesLab. GeneratorsAI")


# ── 列挙・共通モデル ────────────────────────────────────────────
class Form(str, Enum):
    """ナンバーテールズの形態。"""

    COREFOLDER = "corefolder"
    HUMANOID = "humanoid"


class CorrectionMode(str, Enum):
    """重度違反時の対処モード。"""

    T2I = "t2i"        # Stage 4 内で T2I フル再生成
    STAGE3 = "stage3"  # Stage 3 に差し戻してラフ再生成


class RoughProvider(str, Enum):
    """Stage 3 のラフ生成プロバイダ。"""

    AUTO = "auto"              # GENERATORS_IMAGE_PROVIDER に従う
    GEMINI = "gemini"          # Stage 3 は Gemini に送る
    SDXL_GUIDE = "sdxl-guide"  # SDXL のアタリを既定の送り先の構図参照に使う (GCE VM 課金)


class _Base(BaseModel):
    model_config = ConfigDict(
        str_strip_whitespace=True, validate_assignment=True, extra="forbid"
    )


# ── 入力モデル ──────────────────────────────────────────────────
class InputImage(_Base):
    """依頼者が渡す入力画像 1 枚。先に numbertales_create_upload_slot で上げ、その object_key を渡す。"""

    object_key: str = Field(..., description="numbertales_create_upload_slot が返した object_key（このサーバーの置き場の画像だけ）", min_length=1, max_length=1024)
    role: Literal["base", "markup", "composition", "reference"] = Field(
        ...,
        description=(
            "役割。base=加筆の起点（1 枚）/ markup=起点に赤で描き込んだ赤入れ（1 枚。起点が必要で、縦横比は起点と同じ）/ "
            "composition=構図参考（1 枚。ポーズ・配置・画角だけを借り、グレースケールにして渡す）/ "
            "reference=生成画像と関係のない参考（3 枚まで。note が必須）"
        ),
    )
    provenance: Literal["own_generated", "own_work", "own_photo"] = Field(
        ...,
        description=(
            "画像の出所。own_generated=このパイプラインの生成結果 / own_work=利用者自身の作品 / own_photo=利用者自身が撮った写真。"
            "チャットに貼られた画像や PC の画像は、上げる前に 1 枚ずつ利用者に確かめる。推測で付けない"
        ),
    )
    note: str = Field(default="", description="reference のとき必須: 何の参考にするか（例: '床のタイルの質感'）", max_length=200)


_IMAGES_DESCRIPTION = (
    "入力画像（任意）。役割ごとに渡すステージが決まっている: base はラフと合成（赤入れがあれば合成には渡さない）、markup はラフと検査（合同は合成）、"
    "composition はラフだけ、reference はラフと合成。合同生成では、全員を 1 枚にまとめる合成でだけ使う"
)
_DRY_RUN_DESCRIPTION = (
    "True で、生成せずに内容（プロンプトの土台・選べる状態と衣装・公式の参照画像・役割の付いた入力画像）を返す（課金なし）。"
    "本番の前に呼び、結果を利用者に示して承認を得る"
)


class _GenerateInput(_Base):
    tripo_check: bool = Field(default=True, description="先頭の完成画像1枚をTripoの4視点とOpenAIで構造検査（追加課金）")
    permits: list[str] = Field(
        default_factory=list, max_length=20,
        description="原著作者のガイドラインで「許可が必要」な項目のうち、原著作者の許可を得たもの（項目名。dry_run の "
                    "characters[].content_restrictions.restricted に一覧）。利用者が許可を得たと明言した項目だけを入れ、"
                    "推測で入れない。禁止（prohibited）の項目は外せない。許可を得た作品・キャラクターに限るときは "
                    "「対象:項目名」（対象は作品コード NTS か、作品コード-バッジ NTS-78）。作品をまたぐ合同で複数の作品が"
                    "要許可にしている項目は、対象を付けないとエラー",
    )


_PACK_TEXT_MAX = 4000


class GenerateCharacterInput(_GenerateInput):
    """単体キャラ生成の入力。"""

    model_config = ConfigDict(json_schema_extra={"oneOf": [
        {"required": ["num"], "properties": {"num": {"anyOf": [
            {"type": "integer"}, {"type": "string", "pattern": r"\S"},
        ]}}},
        {"required": ["pack"], "properties": {"pack": {"pattern": r"\S"}}},
    ]})

    pack: str = Field(
        default="", max_length=_PACK_TEXT_MAX,
        description=(
            "定額のチャットで確定した構図の prompt-pack（YAML の本文。schema: prompt-pack/v1）。渡すと num・form・scene・"
            "composition・style・background・rough_count を pack から埋める（同じ項目を別に渡すとエラー）。"
            "images とは併用できない。形式は docs/usage-prompt-pack.md。確定していない案は渡さない"
        ),
    )
    rough_count: Optional[int] = Field(
        default=None, ge=2, le=5,
        description="Stage 3 のラフの枚数（2〜5。省略時は既定の 5）。確定済みの構図から描くときに減らして節約する",
    )

    @model_validator(mode="before")
    @classmethod
    def _apply_pack(cls, data: Any) -> Any:
        """pack があれば、その中身で num などを埋める。pack と別の指定が重なったら止める。"""
        if not isinstance(data, dict):
            return data
        text = data.get("pack")
        if not isinstance(text, str) or not text.strip():
            return data
        if len(text) > _PACK_TEXT_MAX:
            raise ValueError(f"pack は {_PACK_TEXT_MAX} 文字までです。")
        if data.get("images"):
            raise ValueError("images は pack と一緒に指定できません。")
        from src.pipeline.prompt_pack import load_pack

        pack = load_pack(text, allow_path=False)
        filled = dict(data)
        for key, value in pack.generate_kwargs().items():
            if value in (None, ""):
                continue
            given = filled.get(key)
            if isinstance(given, str):
                given = given.strip()
            if given not in (None, ""):
                raise ValueError(f"{key} は pack に書いてあります。pack と一緒に渡さないでください。")
            filled[key] = value
        return filled

    num: Optional[Union[int, str]] = Field(
        default=None,
        description="キャラクターのバッジ (DB の Num_Badge, 例: '2B' / '67B')、番号 (正の整数。例: 57 / 333)、特殊ID ('2-alt' 等)、またはキャラ名 (例: 57 / '2B' / 'バイナ')。NumberTales 以外の作品は作品コード付きのバッジ (例: 'SAR-EZ1' / 'SCG-ENE'。work_key は不要)。必須。ただし pack を渡すときは省く",
    )

    @model_validator(mode="after")
    def _require_num(self) -> "GenerateCharacterInput":
        if self.num in (None, ""):
            raise ValueError("num（キャラクター）か pack のどちらかを指定してください。")
        return self

    @field_validator("num")
    @classmethod
    def _validate_num(cls, v: Optional[Union[int, str]]) -> Optional[Union[int, str]]:
        if v is None:
            return v
        v = resolve_badge(v)
        if isinstance(v, int) and v < 1:
            raise ValueError(f"整数 num は 1 以上で指定してください: {v}")
        return v
    form: Form = Field(default=Form.COREFOLDER, description="形態 (corefolder / humanoid)")
    scene: str = Field(default="", description="シーン・ポーズ説明。空ならランダム自動生成 (例: '図書館で本を読んでいるシーン')", max_length=SCENE_TEXT_MAX)
    style: str = Field(default="", description="作風ヒント (例: 'watercolor')", max_length=200)
    composition: str = Field(default="", description="構図ヒント (例: 'bust shot')", max_length=200)
    background: str = Field(default="", description="背景ヒント", max_length=200)
    costume: str = Field(default="", description="衣装の指定。DB にある衣装の名前 (例: 'miko') ならその衣装を、それ以外の文 (例: '黒いワンピース姿の差分') は衣装差分として描く。空ならデフォルト衣装", max_length=400)
    state: str = Field(default="", description="状態の指定。DB にある状態の名前 (例: afterChanged, beasted) ならその状態を、それ以外の文は体型と着用物だけを変える指定として描く。空なら既定の状態", max_length=400)
    field_overrides: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "RaceType 等の曖昧フィールド（複数候補から1つ選ぶ必要があるもの）の明示上書き指定。"
            "未指定フィールドは scene の文脈から LLM が自動判定する。"
            "例: {'RaceType': '最終的な設計目標'} / {'Height_cm': '190'}"
        ),
    )
    skip_canva: bool = Field(default=False, description="True で Stage 5 の Canva フィニッシングをスキップ")
    correction_mode: CorrectionMode = Field(default=CorrectionMode.T2I, description="重度違反時の対処モード")
    rough_provider: RoughProvider = Field(
        default=RoughProvider.AUTO,
        description=(
            "Stage 3 のラフ生成。'auto'(既定) は設定に従う。'gemini' は Gemini を明示的に選ぶ。"
            "'sdxl-guide' は SDXL でコアフォルダのアタリを作り、既定の送り先の構図参照に使う。"
            "GCE VM 起動を伴うため課金注意。単体キャラのみ対応。"
        ),
    )
    work_key: str = Field(default=DEFAULT_WORK_KEY, description="作品キー", max_length=100)
    design_brief: str = Field(
        default="", max_length=DESIGN_BRIEF_MAX_CHARS,
        description=(
            "作者指定の設計メモ（文そのもの）。DB に外見の記述や設定画がまだ無いキャラクターを、この実行のあいだだけ"
            "文章で指定する。プロンプト・Stage 2 の観察・Stage 4 の検査に同じ文面を渡し、DB には保存しない。"
            "原作者の説明だけを書き、推測で設定を足さない"
        ),
    )
    images: list[InputImage] = Field(default_factory=list, max_length=6, description=_IMAGES_DESCRIPTION)
    dry_run: bool = Field(default=False, description=_DRY_RUN_DESCRIPTION)


class GenerateJointInput(_GenerateInput):
    """合同生成（複数キャラを 1 枚に）の入力。"""

    nums: list[Union[int, str]] = Field(
        ..., description="キャラクターのバッジ/番号のリスト。作品をまたぐ場合は全員に作品コードを付ける (例: ['NTS-78', 'SCG-NNE'])",
        min_length=2, max_length=6,
    )
    forms: Optional[list[str]] = Field(
        default=None,
        description=(
            "キャラクターごとの形態リスト。nums と同じ長さで指定。"
            "例: ['corefolder', 'humanoid'] で nums[0] が corefolder、nums[1] が humanoid になる。"
            "省略時は form を全員に適用。"
        ),
    )
    form: Form = Field(default=Form.COREFOLDER, description="全員共通の形態 (forms 未指定時のフォールバック)")
    scene: str = Field(default="", description="共通シーン説明 (例: '自信に満ちた表情で並んでいるシーン')", max_length=600)
    style: str = Field(default="", description="作風ヒント", max_length=200)
    composition: str = Field(default="", description="構図ヒント", max_length=200)
    background: str = Field(default="", description="背景ヒント", max_length=200)
    costume: str = Field(default="", description="衣装の指定（全キャラ共通）。DB にある衣装の名前か、衣装差分の説明。空ならデフォルト衣装", max_length=400)
    states: list[str] = Field(default_factory=list, max_length=4,
                              description="キャラクターごとの状態（nums と同じ順。空文字は既定）。DB にある状態の名前か、体型と着用物だけを変える文")
    field_overrides: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "RaceType 等の曖昧フィールドの明示上書き指定（全キャラ共通の1値。costume と同じ扱い）。"
            "例: {'RaceType': '最終的な設計目標'}"
        ),
    )
    skip_canva: bool = Field(default=False, description="True で Stage 5 をスキップ")
    correction_mode: CorrectionMode = Field(default=CorrectionMode.T2I, description="重度違反時の対処モード")
    work_key: str = Field(
        default=DEFAULT_WORK_KEY,
        description="作品コードのないバッジを解決する既定の作品キー。先頭のバッジに作品コードがあれば、その作品を既定にする。",
        max_length=100,
    )
    images: list[InputImage] = Field(default_factory=list, max_length=6, description=_IMAGES_DESCRIPTION)
    dry_run: bool = Field(default=False, description=_DRY_RUN_DESCRIPTION)

    @field_validator("nums")
    @classmethod
    def _validate_nums(cls, v: list[Union[int, str]]) -> list[Union[int, str]]:
        # 文字列のバッジは作品が確定してから解決する。0 / 00 / 000 の表記も保つ。
        v = [n.strip() if isinstance(n, str) else n for n in v]
        v = [int(n) if isinstance(n, str) and n.isascii() and n.isdecimal() and not n.startswith("0") else n
             for n in v]
        for n in v:
            if isinstance(n, int) and n < 1:
                raise ValueError(f"整数キャラクター番号は 1 以上です: {n}")
        return v


class GenerateFromNaturalInput(_GenerateInput):
    """自然文リクエストからの生成入力。"""

    text: str = Field(..., description="自然文（例: 'コアフォルダ姿の25(フィズ)がチョコレートを咥えている絵'）", min_length=2, max_length=4000)
    prefer_gemini_parse: bool = Field(default=False, description="True で自然文パースを Gemini 優先にする")
    skip_canva: bool = Field(default=False, description="True で Stage 5 をスキップ")
    correction_mode: CorrectionMode = Field(default=CorrectionMode.T2I, description="重度違反時の対処モード")


class IterateInput(_GenerateInput):
    """i2i 改稿の入力（前回 run を起点に Stage 3〜5 を改稿モードで再実行）。"""

    num: Union[int, str] = Field(
        ...,
        description="キャラクター番号 (正の整数。例: 57 / 333)、特殊ID ('2-alt' 等)、またはキャラ名",
    )
    iterate_from: str = Field(default="", description="起点。前回の結果の run_id (実行フォルダー名。例: '20261120_150049_pipeline_corefolder_num57'。サーバーが止まったあとも GCS から戻せる)、画像のパス・run-dir、GCS URL のいずれか。images に役割 base の画像を渡すときは省ける", max_length=600)
    revisions: str = Field(default="", description="修正指示（';' または改行区切り。例: '尻尾は元のまま; 表情だけ笑顔にして'）。images に役割 markup の赤入れを渡すときは省ける", max_length=1000)
    form: Form = Field(default=Form.COREFOLDER, description="形態 (corefolder / humanoid)")
    costume: str = Field(default="", description="衣装の指定（起点の絵と同じ指定を渡す）。DB にある衣装の名前か、衣装差分の説明", max_length=400)
    state: str = Field(default="", description="状態の指定。DB にある状態の名前 (例: afterChanged, beasted) ならその状態を、それ以外の文は体型と着用物だけを変える指定として描く。空なら既定の状態", max_length=400)
    field_overrides: dict[str, str] = Field(
        default_factory=dict,
        description="RaceType 等の曖昧フィールドの明示上書き指定。例: {'RaceType': '最終的な設計目標'}",
    )
    skip_canva: bool = Field(default=False, description="True で Stage 5 をスキップ")
    correction_mode: CorrectionMode = Field(default=CorrectionMode.T2I, description="重度違反時の対処モード")
    work_key: str = Field(default=DEFAULT_WORK_KEY, description="作品キー", max_length=100)
    images: list[InputImage] = Field(default_factory=list, max_length=6, description=_IMAGES_DESCRIPTION)
    quick: bool = Field(
        default=False,
        description=(
            "True で軽い加筆。起点の絵を 1 回だけ編集し、完成画像 1 枚を返す。"
            "Stage 1 の LLM 加工・Stage 2 の観察・Stage 4 の検査・Canva を省く（権利のゲートは残る）"
        ),
    )
    dry_run: bool = Field(default=False, description=_DRY_RUN_DESCRIPTION)

    @field_validator("num")
    @classmethod
    def _validate_num(cls, v: Union[int, str]) -> Union[int, str]:
        if isinstance(v, int) and v < 1:
            raise ValueError(f"整数 num は 1 以上で指定してください: {v}")
        return v

    @model_validator(mode="after")
    def _needs_a_start_and_an_instruction(self) -> "IterateInput":
        roles = {image.role for image in self.images}
        if not self.iterate_from and "base" not in roles:
            raise ValueError("iterate_from か、images の役割 base の画像のどちらかを指定してください。")
        if not self.revisions and "markup" not in roles:
            raise ValueError("revisions か、images の役割 markup の赤入れのどちらかを指定してください。")
        return self


class JobStatusInput(_Base):
    """ジョブ進捗照会の入力。"""

    job_id: str = Field(..., description="生成ツールが返した job_id", min_length=1, max_length=64)


class ListRunsInput(_Base):
    """直近ジョブ一覧の入力。"""

    limit: int = Field(default=20, description="返す最大件数", ge=1, le=100)


class GetRunLogsInput(_Base):
    """ステージ別中間ログ照会の入力。"""

    job_id: str = Field(..., description="照会対象の job_id（numbertales_list_runs で確認）", min_length=1, max_length=64)
    stage: str = Field(
        default="all",
        description="表示するステージ (all | stage1 | stage2 | stage3 | stage4 | stage5)",
        pattern=r"^(all|stage[1-5])$",
    )
    include_prompts: bool = Field(default=True, description="True で Stage1 のプロンプトテキストを含める")
    include_image_urls: bool = Field(default=True, description="True で中間画像の URL を含める")


class ListGcsLogsInput(_Base):
    """GCS 上の生成ログ一覧の入力。"""

    limit: int = Field(default=300, description="返す最大件数", ge=1, le=2000)
    since_days: int = Field(
        default=49,
        description="この日数以内に作成されたログを対象（既定 49 日 = 7 週間）",
        ge=1, le=3650,
    )


class UploadSlotInput(_Base):
    """入力画像の受け取り口の入力。"""

    content_type: Literal["image/png", "image/jpeg", "image/webp"] = Field(..., description="上げる画像の形式")


class GetGcsImageInput(_Base):
    """GCS 画像バイト取得の入力。"""

    object_key: str = Field(
        ...,
        description="GCS オブジェクトキー（numbertales_list_gcs_logs の object_key）",
        min_length=1, max_length=1024,
    )


# ── 結果整形ヘルパ ──────────────────────────────────────────────
def _extract_output_paths(result_dict: dict[str, Any]) -> list[str]:
    """PipelineResult 由来の辞書から「最良の」画像パス群を取り出す。

    Stage5(完成) > Stage4(修正済みラフ) > Stage3(Gemini ラフ) の優先順。
    """
    s5 = result_dict.get("stage5_paths", {}) or {}
    s4 = result_dict.get("stage4_paths", {}) or {}
    s3 = result_dict.get("stage3_paths", {}) or {}
    for bucket, key in ((s5, "all"), (s4, "all"), (s3, "gemini")):
        paths = bucket.get(key) or []
        if paths:
            return list(paths)
    # それでも無ければ全ステージのパスをかき集める
    collected: list[str] = []
    for bucket in (s5, s4, s3):
        for vals in bucket.values():
            collected.extend(vals or [])
    return collected


def _result_to_dict(result: Any) -> dict[str, Any]:
    """PipelineResult / MultiCharPipelineResult を素の辞書へ。"""
    from dataclasses import asdict, is_dataclass

    if is_dataclass(result):
        return asdict(result)
    if isinstance(result, dict):
        return result
    return {"value": str(result)}


#: Stage 3 のラフと構図ラフは、ガイドラインの内容検査より前の画像。リンクを返さず、パスと枚数だけを返す。
_PRE_INSPECTION_NOTE = "内容検査前の中間画像のため、リンクを返しません（検査を通った画像は stage4 に載ります）"


def _released_finals(paths: list[str], rd: dict[str, Any]) -> tuple[list[str], dict[str, str]]:
    """完成画像のうち、内容判定が外へ出してよいもの（content_policy.releasable）だけを返す。判定の無い画像は出さない。"""
    from src.utils import content_policy

    run_dir = rd.get("pipeline_dir") or ""
    review = rd.get("content_review") or {}
    released, withheld = [], {}
    for path in paths:
        key = os.path.relpath(path, run_dir).replace(os.sep, "/") if run_dir else path
        judged = review.get(key) or review.get(path)
        if content_policy.releasable(judged):
            released.append(path)
        else:
            withheld[key] = (judged or {}).get("reason") or "内容判定の記録がありません"
    return released, withheld


def _run_and_publish(result: Any) -> dict[str, Any]:
    """パイプライン結果を要約し、出力画像をシンクへ公開した要約 dict を返す。

    - Stage5 完成画像: 内容判定が clear / no_policy のものだけを設定シンク（drive / gcs / local）へ公開
    - Stage4 中間画像: 内容検査を通ったもの（stage4 の all）だけを GCS へ（drive 設定でも Drive へは上げない）
    - Stage3 のラフ・構図ラフ: 内容検査前のため公開しない
    """
    rd = _result_to_dict(result)
    run_dir = rd.get("pipeline_dir", "")
    run_label = os.path.basename(run_dir.rstrip("/\\")) if run_dir else ""

    s5 = rd.get("stage5_paths") or {}
    s4 = rd.get("stage4_paths") or {}
    s3 = rd.get("stage3_paths") or {}

    # Stage5 完成画像 → 通常シンク（drive / gcs）。パイプラインが外した画像に加え、判定の無い画像もここで止める
    stage5_all, unjudged = _released_finals(list(s5.get("all") or []), rd)
    withheld = {**(rd.get("stage5_withheld") or {}), **unjudged}
    outputs = output_sink.publish(stage5_all, run_label=run_label)

    # Stage4 中間画像 → GCS のみ（チャット上での照会用 URL）
    stage3_all = list(s3.get("all") or s3.get("gemini") or [])
    stage3_comp_rough = list(s3.get("composition_rough") or [])
    stage4_all = list(dict.fromkeys(s4.get("all") or [
        path for key, paths in s4.items() if key.startswith("char_") for path in paths
    ]))
    inter_stage4 = output_sink.publish_intermediate(stage4_all, run_label=f"{run_label}_s4")

    image_count = len(stage5_all) or len(stage4_all) or len(stage3_all)

    # 出力先が手元でなければ、改稿の起点にできるよう、記録と完成画像を GCS にも置く。
    # 記録の完成画像一覧に判定の無い画像が残る実行は、その画像まで GCS に置かれるので保存しない
    # 3段で修正後も指摘が残った清書 (#119)。内容判定は通っているので、手で直せるよう実行ごと保存する
    manual_fix, manual_withheld = _released_finals(list(s5.get("manual_fix") or []), rd)
    withheld.update(manual_withheld)
    stored_run = (output_sink.store_run(run_dir)
                  if run_dir and (stage5_all or manual_fix) and not unjudged
                  and output_sink.current_sink() != "local" else None)

    return {
        "status": rd.get("status", "unknown"),
        "run_id": run_label,
        "stored_run": stored_run,
        "pipeline_dir": run_dir,
        "scene_used": rd.get("scene_used", ""),
        "errors": rd.get("errors", []),
        # 合同の完成画像で、識別要素が持ち主以外のキャラクターに描かれていた指摘 (実行フォルダー相対パスごと。無ければ空)
        "tripo_review": rd.get("tripo_review"),
        "stage5_checks": rd.get("stage5_checks") or {},
        "stage5_unverified": rd.get("stage5_unverified") or {},
        "stage5_inspection": rd.get("stage5_inspection") or {},
        "stage5_retries": rd.get("stage5_retries") or [],
        "stage5_canva_skipped": rd.get("stage5_canva_skipped") or [],
        "style_gate": rd.get("style_gate") or {},
        # 完成画像ごとのガイドラインの内容判定と、判定により出力しなかった画像 (実行フォルダー相対パス → 理由)
        "content_screening": rd.get("content_screening"),
        "content_review": rd.get("content_review") or {},
        "stage5_withheld": withheld,
        # この実行の Gemini 呼び出しの記録（回数・トークン・上限で外した画像。#112）。GCS を読まずに集計できるよう返す
        "gemini_usage": rd.get("gemini_usage"),
        "openai_usage": rd.get("openai_usage"),   # OpenAI の呼び出しの記録（3段と5段の費用の比較, #119）
        "route": rd.get("route", "five_stage"),
        "three_stage": rd.get("three_stage") or {},
        "manual_fix": manual_fix,
        "image_count": image_count,
        "outputs": outputs,
        "sink": output_sink.current_sink(),
        "stage_summary": {
            "stage1": rd.get("stage1_prompts", {}),
            "stage2": rd.get("stage2_summary", {}),
            "stage3": {
                "count": len(stage3_all),
                "paths": stage3_all,
                "intermediate": [],
                "note": _PRE_INSPECTION_NOTE,
                "composition_rough": {
                    "count": len(stage3_comp_rough),
                    "paths": stage3_comp_rough,
                    "intermediate": [],
                },
            },
            "stage4": {
                "count": len(stage4_all),
                "paths": stage4_all,
                "intermediate": inter_stage4,
                "unverified": s4.get("unverified") or [],
                "content_blocked": s4.get("content_blocked") or [],
            },
            "stage5": {
                "count": len(stage5_all),
                "paths": stage5_all,
            },
        },
    }


def _design_brief_scope(params: Any) -> contextlib.AbstractContextManager:
    """設計メモをこの呼び出しのあいだ有効にする。文そのものだけを使い、サーバーのファイルは読まない。"""
    brief = str(getattr(params, "design_brief", "") or "").strip()
    if not brief:
        return contextlib.nullcontext()
    try:
        num, _, work_key = resolve_target(params.num, params.form.value, params.work_key)
    except (ValueError, KeyError):
        return contextlib.nullcontext()   # 指定の誤りは、この後のパイプラインの検証が利用者へ返す
    return design_brief_scope({(work_key, num): brief})


def _images(params: Any) -> list[dict[str, Any]]:
    """入力モデルの images を、パイプラインへ渡す辞書のリストにする。"""
    return [image.model_dump() for image in params.images]


def _pack_run_options(pack: str | None) -> dict[str, Any]:
    """pack の run 節にある実行の設定（完成画像の枚数・観察キャッシュ・経路・候補の枚数, #119）。無ければ既定のまま。"""
    if not pack:
        return {}
    from src.pipeline.prompt_pack import load_pack

    return load_pack(pack, allow_path=False).run_options()


async def _dry_run(**options: Any) -> str:
    """生成せずに、実行される内容を JSON で返す（課金なし。検証に通らない入力は status=error）。"""
    from src.pipeline.image_pipeline import plan_pipeline

    try:
        plan = await asyncio.to_thread(lambda: plan_pipeline(**options))
    except ValueError as err:
        plan = {"status": "error", "message": str(err)}
    return json.dumps(plan, ensure_ascii=False, indent=2)


# ── ステージコールバックファクトリ ─────────────────────────────
def _make_stage_callback(job_id: str):
    """Stage3/4 完了時に GCS 中間アップロード + partial_result 更新を行うコールバックを生成する。

    コールバック署名: (stage_name: str, stage_paths: dict, pipeline_dir: str) → None

    MCP ツール側ではパイプラインを呼び出す前にこの関数でコールバックを生成し、
    run_image_pipeline / run_combined_pipeline の stage_callback 引数に渡す。
    呼び出されると即座に GCS へ中間画像をアップロードし、
    get_run_logs が running 状態でも部分的な URL を返せるよう job.partial_result を更新する。
    """
    def _cb(stage: str, paths: dict, pipeline_dir: str) -> None:
        run_label = os.path.basename(pipeline_dir.rstrip("/\\")) if pipeline_dir else ""
        all_paths = list(paths.get("all") or [])
        comp_paths = list(paths.get("composition_rough") or [])

        # 公開するのは内容検査を通った Stage 4 の画像だけ。Stage 3 のラフは検査前なのでリンクを作らない
        inspected = stage == "stage4"
        published_all = (output_sink.publish_intermediate(all_paths, run_label=f"{run_label}_{stage}")
                         if inspected else [])
        stage_data: dict = {
            "count": len(all_paths),
            "paths": all_paths,
            "intermediate": published_all,
        }
        if inspected:
            stage_data["unverified"] = paths.get("unverified") or []
            stage_data["content_blocked"] = paths.get("content_blocked") or []
        else:
            stage_data["note"] = _PRE_INSPECTION_NOTE
        if comp_paths:
            stage_data["composition_rough"] = {
                "count": len(comp_paths),
                "paths": comp_paths,
                "intermediate": [],
            }
        MANAGER.update_partial_result(job_id, stage, stage_data, pipeline_dir)

    return _cb


# ── ツール: 単体生成 ────────────────────────────────────────────
class ReferenceDecisionInput(_Base):
    job_id: str
    request_id: str
    proceed: StrictBool = Field(description="警告を表示して利用者が続行を選んだ場合のみ true。中止は false。推測禁止。")


@mcp.tool(name="numbertales_answer_reference_warning", annotations={
    "title": "画像観察失敗への回答", "readOnlyHint": False,
    "destructiveHint": False, "idempotentHint": False, "openWorldHint": True,
})
async def numbertales_answer_reference_warning(params: ReferenceDecisionInput) -> str:
    """job_status の警告を利用者へ示し、明示回答を得た後だけ呼ぶ。true は課金を伴う生成を再開する。"""
    try:
        MANAGER.answer_reference(params.job_id, params.request_id, params.proceed)
    except ValueError as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)
    return json.dumps({"job_id": params.job_id, "decision": "continue" if params.proceed else "cancel"})


@mcp.tool(
    name="numbertales_generate_character",
    annotations={
        "title": "ナンバーテールズ 単体キャラ生成",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": True,
    },
)
async def numbertales_generate_character(params: GenerateCharacterInput) -> str:
    """1 体のナンバーテールズを Stage 1〜5 のパイプラインで生成する（非同期ジョブ）。

    このツールはジョブを登録して即座に job_id を返す。生成は数分かかるため、
    完成画像のリンクは numbertales_job_status で取得すること。不変特徴
    （耳・尻尾本数・髪色・瞳色）はパイプライン側で検証・修正される。

    Args:
        params (GenerateCharacterInput):
            - num (int): キャラクター番号（正の整数。例: 57 / 333）
            - form (Form): 'corefolder' | 'humanoid'
            - scene (str): シーン説明（空ならランダム生成）
            - style/composition/background (str): 各種ヒント
            - skip_canva (bool): Stage 5 スキップ
            - correction_mode (CorrectionMode): 't2i' | 'stage3'
            - rough_provider (RoughProvider): 'auto'(既定) | 'gemini' | 'sdxl-guide'(既定の送り先にSDXLアタリを添付・GCE VM課金)
            - work_key (str): 作品キー
            - design_brief (str): 作者指定の設計メモ（この実行だけ。DB に保存しない）
            - pack (str): 確定済みの構図の prompt-pack（YAML）。num などを pack から埋める
            - rough_count (int): Stage 3 のラフの枚数（2〜5）

    Returns:
        str: JSON 文字列。スキーマ::
            {
              "job_id": str,        # numbertales_job_status に渡す ID
              "status": "pending",
              "kind": "generate_character",
              "message": str        # 次アクション案内
            }
    """
    p = params
    if p.dry_run:
        with _design_brief_scope(p):
            return await _dry_run(
                nums=[p.num], forms=[p.form.value], work_key=p.work_key, scene=p.scene, style=p.style,
                composition=p.composition, background=p.background, costume=p.costume, states=[p.state],
                field_overrides=p.field_overrides, images=_images(p), skip_canva=p.skip_canva, tripo_check=p.tripo_check,
                permits=list(p.permits), rough_count=p.rough_count, from_pack=bool(p.pack),
                rough_provider=p.rough_provider.value, **_pack_run_options(p.pack))
    _job_id = uuid.uuid4().hex[:12]

    def _job() -> dict[str, Any]:
        from src.pipeline.image_pipeline import run_image_pipeline
        from src.pipeline.prompt_pack import load_pack

        with _design_brief_scope(p):   # ジョブは別スレッドで動くので、そのスレッドの中で有効にする
            result = run_image_pipeline(
                num=p.num,
                form=p.form.value,
                work_key=p.work_key,
                scene=p.scene,
                style=p.style,
                composition=p.composition,
                background=p.background,
                costume=p.costume,
                state=p.state,
                field_overrides=p.field_overrides,
                skip_canva=p.skip_canva, tripo_check=p.tripo_check, permits=list(p.permits),
                correction_mode=p.correction_mode.value,
                rough_provider=p.rough_provider.value,
                stage_callback=_make_stage_callback(_job_id),
                reference_confirmation=lambda warning: MANAGER.confirm_reference(_job_id, warning),
                images=_images(p),
                rough_count=p.rough_count,
                prompt_pack=load_pack(p.pack, allow_path=False).meta() if p.pack else None,
                **_pack_run_options(p.pack),
            )
        return _run_and_publish(result)

    job = await asyncio.to_thread(
        MANAGER.submit, "generate_character", p.model_dump(mode="json"), _job, job_id=_job_id
    )
    return _submit_response(job)


# ── ツール: 合同生成 ────────────────────────────────────────────
@mcp.tool(
    name="numbertales_generate_joint",
    annotations={
        "title": "ナンバーテールズ 合同生成（複数キャラ 1 枚）",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": True,
    },
)
async def numbertales_generate_joint(params: GenerateJointInput) -> str:
    """百花繚乱研究所の複数キャラクターを 1 枚に合同生成する（非同期ジョブ）。

    Stage 3-4 をキャラ別に実行し、Stage 5 で全員を 1 枚に合成する。
    完成画像のリンクは numbertales_job_status で取得すること。

    Args:
        params (GenerateJointInput):
            - nums (list[int | str]): キャラクター番号のリスト（2-6 体）。異作品は ["NTS-78", "SCG-NNE"] のように指定。
              整数 (例: [25, 57]) または文字列 ID (例: ["2-alt", 25]) を混在可。
              **「2-alt」のような alt キャラは必ず文字列で渡すこと。整数 2 は別キャラ (ツグ) にマッチする。**
            - form (Form), scene/style/composition/background (str)
            - skip_canva (bool), correction_mode (CorrectionMode), work_key (str)

    Returns:
        str: JSON 文字列 {"job_id", "status": "pending", "kind", "message"}
    """
    p = params
    fallback_form = p.form.value
    if p.forms and "form" not in p.model_fields_set:
        # 部分的な forms を送った既存のクライアントは、先頭の指定を残りにも使う。
        fallback_form = p.forms[0].strip().lower() or fallback_form
    if p.dry_run:
        return await _dry_run(
            nums=list(p.nums), forms=p.forms, form=fallback_form,
            work_key=p.work_key, scene=p.scene, style=p.style, composition=p.composition,
            background=p.background, costume=p.costume, states=list(p.states),
            field_overrides=p.field_overrides, images=_images(p), skip_canva=p.skip_canva, tripo_check=p.tripo_check, permits=list(p.permits))
    _job_id = uuid.uuid4().hex[:12]

    def _job() -> dict[str, Any]:
        from src.pipeline.image_pipeline import run_combined_pipeline

        result = run_combined_pipeline(
            nums=list(p.nums),
            forms=p.forms,
            form=fallback_form,
            work_key=p.work_key,
            scene=p.scene,
            style=p.style,
            composition=p.composition,
            background=p.background,
            costume=p.costume,
            states=p.states,
            field_overrides=p.field_overrides,
            skip_canva=p.skip_canva, tripo_check=p.tripo_check, permits=list(p.permits),
            correction_mode=p.correction_mode.value,
            stage_callback=_make_stage_callback(_job_id),
            reference_confirmation=lambda warning: MANAGER.confirm_reference(_job_id, warning),
            images=_images(p),
        )
        return _run_and_publish(result)

    job = await asyncio.to_thread(
        MANAGER.submit, "generate_joint", p.model_dump(mode="json"), _job, job_id=_job_id
    )
    return _submit_response(job)


# ── ツール: 自然文ディスパッチ ──────────────────────────────────
@mcp.tool(
    name="numbertales_generate_from_natural",
    annotations={
        "title": "ナンバーテールズ 自然文から生成",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": True,
    },
)
async def numbertales_generate_from_natural(params: GenerateFromNaturalInput) -> str:
    """自然文リクエストを解析し、適切なキャラ・形態・シーンで生成する（非同期ジョブ）。

    入力文から (num, form, scene, …) を抽出し、1 体なら単体生成、
    複数体なら合同生成へディスパッチする。CLI の `--natural` と同等。

    Args:
        params (GenerateFromNaturalInput):
            - text (str): 自然文（日本語/英語）
            - prefer_gemini_parse (bool): パースを Gemini 優先に
            - skip_canva (bool), correction_mode (CorrectionMode)

    Returns:
        str: JSON 文字列。解析成功時 {"job_id", "status": "pending", "parsed": [...], "kind", "message"}。
             抽出 0 件なら {"status": "failed", "error": "..."}。
    """
    p = params
    _job_id = uuid.uuid4().hex[:12]

    def _job() -> dict[str, Any]:
        from src.pipeline.image_pipeline import (
            run_combined_pipeline,
            run_image_pipeline,
        )
        from src.pipeline.natural_parser import parse_generation_request
        from src.utils import gemini_usage, openai_usage

        # 自然文の解析もこのジョブの Gemini・OpenAI 呼び出しに数える（パイプラインは外側の記録をそのまま使う。#112）
        with gemini_usage.run_scope() as usage, openai_usage.run_scope() as oa_usage:
            result = _natural_job(parse_generation_request, run_image_pipeline, run_combined_pipeline)
            result["gemini_usage"] = usage.summary()
            result["openai_usage"] = oa_usage.summary()
            return result

    def _natural_job(parse_generation_request, run_image_pipeline, run_combined_pipeline) -> dict[str, Any]:
        char_params = parse_generation_request(p.text, prefer_gemini=p.prefer_gemini_parse)
        if not char_params:
            return {
                "status": "failed",
                "error": "自然文からキャラクターパラメータを抽出できませんでした。",
                "outputs": [],
            }

        cb = _make_stage_callback(_job_id)
        if len(char_params) == 1:
            cp = char_params[0]
            result = run_image_pipeline(
                num=cp["num"],
                form=cp.get("form", "corefolder"),
                work_key=cp.get("work_key", DEFAULT_WORK_KEY),
                scene=cp.get("scene", ""),
                style=cp.get("style", ""),
                composition=cp.get("composition", ""),
                background=cp.get("background", ""),
                skip_canva=p.skip_canva, tripo_check=p.tripo_check, permits=list(p.permits),
                correction_mode=p.correction_mode.value,
                stage_callback=cb,
                reference_confirmation=lambda warning: MANAGER.confirm_reference(_job_id, warning),
            )
        else:
            nat_forms = [cp.get("form", "corefolder") for cp in char_params]
            result = run_combined_pipeline(
                nums=[cp["num"] for cp in char_params],
                forms=nat_forms,
                form=nat_forms[0],
                work_key=char_params[0].get("work_key", DEFAULT_WORK_KEY),
                work_keys=[cp.get("work_key", DEFAULT_WORK_KEY) for cp in char_params],
                scene=char_params[0].get("scene", ""),
                style=char_params[0].get("style", ""),
                composition=char_params[0].get("composition", ""),
                background=char_params[0].get("background", ""),
                skip_canva=p.skip_canva, tripo_check=p.tripo_check, permits=list(p.permits),
                correction_mode=p.correction_mode.value,
                stage_callback=cb,
                reference_confirmation=lambda warning: MANAGER.confirm_reference(_job_id, warning),
            )
        summary = _run_and_publish(result)
        summary["parsed"] = char_params
        return summary

    job = await asyncio.to_thread(
        MANAGER.submit, "generate_from_natural", p.model_dump(mode="json"), _job, job_id=_job_id
    )
    return _submit_response(job)


# ── ツール: i2i 改稿 ────────────────────────────────────────────
@mcp.tool(
    name="numbertales_iterate",
    annotations={
        "title": "ナンバーテールズ i2i 改稿",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": True,
    },
)
async def numbertales_iterate(params: IterateInput) -> str:
    """前回生成画像を起点に、指示に沿って改稿する（i2i・非同期ジョブ）。

    iterate_from で指定した run を起点に Stage 3 を i2i モードで実行し、
    Stage 4/5 は通常通り回す。CLI の `--iterate-from` / `--revisions` と同等。

    Args:
        params (IterateInput):
            - num (int): キャラクター番号
            - iterate_from (str): 起点となる画像パス or run-dir
            - revisions (str): 修正指示（';'/改行区切り）
            - form (Form), skip_canva (bool), correction_mode, work_key

    Returns:
        str: JSON 文字列 {"job_id", "status": "pending", "kind", "message"}
    """
    p = params
    if p.dry_run:
        plan = json.loads(await _dry_run(
            nums=[p.num], forms=[p.form.value], work_key=p.work_key, costume=p.costume, states=[p.state],
            iterate_from=p.iterate_from or None, revisions=p.revisions, images=_images(p),
            quick=p.quick, field_overrides=p.field_overrides, skip_canva=p.skip_canva, tripo_check=p.tripo_check, permits=list(p.permits)))
        return json.dumps(plan, ensure_ascii=False, indent=2)
    _job_id = uuid.uuid4().hex[:12]

    def _job() -> dict[str, Any]:
        from src.pipeline.image_pipeline import run_image_pipeline, run_quick_edit

        if p.quick:
            return _run_and_publish(run_quick_edit(
                num=p.num, form=p.form.value, work_key=p.work_key, iterate_from=p.iterate_from or None,
                revisions=p.revisions, images=_images(p), costume=p.costume, state=p.state,
                field_overrides=p.field_overrides, tripo_check=p.tripo_check, permits=list(p.permits)))
        result = run_image_pipeline(
            num=p.num,
            form=p.form.value,
            work_key=p.work_key,
            skip_canva=p.skip_canva, tripo_check=p.tripo_check, permits=list(p.permits),
            correction_mode=p.correction_mode.value,
            iterate_from=p.iterate_from or None,
            revisions=p.revisions or None,
            costume=p.costume,
            state=p.state,
            field_overrides=p.field_overrides,
            stage_callback=_make_stage_callback(_job_id),
            reference_confirmation=lambda warning: MANAGER.confirm_reference(_job_id, warning),
            images=_images(p),
        )
        return _run_and_publish(result)

    job = await asyncio.to_thread(
        MANAGER.submit, "iterate", p.model_dump(mode="json"), _job, job_id=_job_id
    )
    return _submit_response(job)


# ── ツール: ジョブ進捗 ──────────────────────────────────────────
@mcp.tool(
    name="numbertales_job_status",
    annotations={
        "title": "ナンバーテールズ ジョブ進捗照会",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def numbertales_job_status(params: JobStatusInput) -> str:
    """生成ジョブの進捗・完成画像リンクを照会する（読み取り専用）。

    status=awaiting_confirmation なら confirmation の理由を利用者に表示し、
    続行/中止を質問する。回答後 numbertales_answer_reference_warning を呼ぶ。
    無回答を続行と解釈しない。ネイティブダイアログ非対応のクライアントでは会話で確認する。

    Args:
        params (JobStatusInput): job_id (str)

    Returns:
        str: JSON 文字列。スキーマ::
            {
              "job_id": str,
              "kind": str,
              "status": "pending"|"running"|"succeeded"|"failed"|"interrupted",
                        # interrupted: サーバーの入れ替わりでジョブが中断された可能性がある。note を利用者に伝え、
                        # 少し待って照会し直しても変わらなければ、numbertales_list_runs で結果を確かめるか登録し直す
              "created_at": str, "started_at": str, "finished_at": str,
              "result": {                # status == succeeded のとき
                 "status": str,
                 "pipeline_dir": str,
                 "scene_used": str,
                 "image_count": int,
                 "sink": "local"|"drive"|"gcs",
                 "outputs": [ {"name","local_path","url","sink","note"} ],
                 "errors": [str]
              } | null,
              "error": str               # status == failed のとき
            }
    """
    job = await asyncio.to_thread(MANAGER.get, params.job_id)
    if job is None:
        return json.dumps(
            {"error": f"job_id '{params.job_id}' が見つかりません。numbertales_list_runs で確認してください。"},
            ensure_ascii=False,
        )
    return json.dumps(job.snapshot(), ensure_ascii=False, indent=2)


# ── ツール: ジョブ一覧 ──────────────────────────────────────────
@mcp.tool(
    name="numbertales_list_runs",
    annotations={
        "title": "ナンバーテールズ 直近ジョブ一覧",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def numbertales_list_runs(params: ListRunsInput) -> str:
    """直近の生成ジョブを新しい順に一覧する（読み取り専用）。

    Args:
        params (ListRunsInput): limit (int, 1-100)

    Returns:
        str: JSON 文字列 {"count": int, "jobs": [ {job_id, kind, status, created_at, finished_at} ],
             "stored_runs": [ {run_id, status, nums, forms, scene_used, final_count} ]}
             stored_runs は GCS に残っている実行（新しい順に最大 20 件。サーバーが止まったあとも、run_id を
             numbertales_iterate の iterate_from に渡せる）。出力先が手元の設定では空。
    """
    jobs = MANAGER.list_recent(params.limit)
    rows = [
        {
            "job_id": j.job_id,
            "kind": j.kind,
            "status": j.status,
            "created_at": j.created_at,
            "finished_at": j.finished_at,
        }
        for j in jobs
    ]
    # GCS の一覧は 1 件ごとに記録を読むので、件数を抑える
    stored = (await asyncio.to_thread(output_sink.list_stored_runs, min(params.limit, 20))
              if output_sink.current_sink() != "local" else [])
    return json.dumps({"count": len(rows), "jobs": rows, "stored_runs": stored}, ensure_ascii=False, indent=2)


# ── ツール: ステージ別中間ログ照会 ────────────────────────────────
@mcp.tool(
    name="numbertales_get_run_logs",
    annotations={
        "title": "ナンバーテールズ ステージ別中間ログ照会",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def numbertales_get_run_logs(params: GetRunLogsInput) -> str:
    """完了ジョブの各ステージ中間ログ・プロンプト・中間画像 URL を照会する（読み取り専用）。

    Stage3/4 の中間画像は GCS に保存されており、返却される URL でチャット上から
    確認できる。i2i 改稿の ``iterate_from`` にそのまま渡すことも可能。

    Args:
        params (GetRunLogsInput):
            - job_id (str): 照会する job_id
            - stage (str): "all" | "stage1" ～ "stage5"
            - include_prompts (bool): Stage1 のプロンプトテキストを含めるか
            - include_image_urls (bool): 中間画像の URL を含めるか

    Returns:
        str: JSON 文字列。スキーマ::
            {
              "job_id": str,
              "kind": str,
              "status": str,
              "pipeline_dir": str,
              "scene_used": str,
              "stages": {
                "stage1": { "prompts": {...} } | null,
                "stage2": { "char_name": str, ... } | null,
                "stage3": { "count": int, "images": [], "note": str } | null,   # 内容検査前のためリンクなし
                "stage4": { "count": int, "images": [{name, url, ...}], "unverified": [path, ...],
                            "content_blocked": [path, ...] } | null,
                "stage5": { "count": int, "outputs": [{name, url, ...}], "content_review": {...},
                            "withheld": {path: reason} } | null,
              },
              "error": str
            }
    """
    job = await asyncio.to_thread(MANAGER.get, params.job_id)
    if job is None:
        return json.dumps(
            {"error": f"job_id '{params.job_id}' が見つかりません。numbertales_list_runs で確認してください。"},
            ensure_ascii=False,
        )

    base = {
        "job_id": job.job_id,
        "kind": job.kind,
        "status": job.status,
        "pipeline_dir": "",
        "scene_used": "",
        "stages": {},
        "error": job.error if job.status == "failed" else "",
    }

    # succeeded なら完全結果、running/failed でも partial_result があれば中間データを返す
    source = job.result
    if source is None:
        source = job.partial_result  # running 中は Stage3/4 完了分のみ入っている
    if source is None:
        return json.dumps(base, ensure_ascii=False, indent=2)

    base["pipeline_dir"] = source.get("pipeline_dir", "")
    base["scene_used"] = source.get("scene_used", "")
    ss = source.get("stage_summary") or {}
    result = source  # 以降の参照を統一
    want_all = params.stage == "all"

    def _want(s: str) -> bool:
        return want_all or params.stage == s

    stages: dict[str, Any] = {}

    if _want("stage1"):
        s1 = ss.get("stage1") or {}
        entry: dict[str, Any] = {"raw": s1}
        if not params.include_prompts:
            entry.pop("raw", None)
            entry["available_keys"] = list(s1.keys())
        stages["stage1"] = entry

    if _want("stage2"):
        stages["stage2"] = ss.get("stage2") or {}

    if _want("stage3"):
        s3 = ss.get("stage3") or {}
        entry = {"count": s3.get("count", 0)}
        if params.include_image_urls:
            entry["images"] = s3.get("intermediate") or []
            entry["note"] = _PRE_INSPECTION_NOTE
        stages["stage3"] = entry

    if _want("stage4"):
        s4 = ss.get("stage4") or {}
        entry = {"count": s4.get("count", 0), "unverified": s4.get("unverified") or [],
                 "content_blocked": s4.get("content_blocked") or []}
        if params.include_image_urls:
            entry["images"] = s4.get("intermediate") or []
        stages["stage4"] = entry

    if _want("stage5"):
        s5 = ss.get("stage5") or {}
        entry = {"count": s5.get("count", 0), "unverified": result.get("stage5_unverified") or {},
                 "checks": result.get("stage5_checks") or {}, "inspection": result.get("stage5_inspection") or {},
                 "retries": result.get("stage5_retries") or [], "style_gate": result.get("style_gate") or {},
                 "canva_skipped": result.get("stage5_canva_skipped") or [],
                 "content_review": result.get("content_review") or {},
                 "withheld": result.get("stage5_withheld") or {}}
        if result.get("tripo_review"):
            entry["tripo_review"] = result["tripo_review"]
        if params.include_image_urls:
            entry["outputs"] = result.get("outputs") or []
        stages["stage5"] = entry

    base["stages"] = stages
    return json.dumps(base, ensure_ascii=False, indent=2)


# ── ツール: GCS ログ一覧（永続・期間指定） ──────────────────────
@mcp.tool(
    name="numbertales_list_gcs_logs",
    annotations={
        "title": "ナンバーテールズ GCS ログ一覧",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def numbertales_list_gcs_logs(params: ListGcsLogsInput) -> str:
    """GCS に保存された生成ログ画像を新しい順に一覧する（読み取り専用）。

    ジョブのメモリ履歴（list_runs）と異なり GCS バケットを直接走査するため、
    サーバ再起動後や過去（既定 7 週間 = 49 日）のログも参照できる。
    中間画像（Stage3/4）と GCS 直保存の完成画像が対象で、各要素に署名 URL が付く。

    Args:
        params (ListGcsLogsInput):
            - limit (int): 返す最大件数（1-2000, 既定 300）
            - since_days (int): 対象期間（日, 既定 49 = 7 週間）

    Returns:
        str: JSON 文字列。スキーマ::
            {
              "bucket": str, "prefix": str, "since_days": int,
              "count": int,
              "objects": [ {"name","object_key","url","size","created","sink":"gcs"} ],
              "note": str
            }
    """
    data = output_sink.list_gcs_logs(limit=params.limit, since_days=params.since_days)
    return json.dumps(data, ensure_ascii=False, indent=2)


# ── ツール: 入力画像の受け取り口 ────────────────────────────────
@mcp.tool(
    name="numbertales_create_upload_slot",
    annotations={
        "title": "ナンバーテールズ 入力画像の受け取り口を作る",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": True,
    },
)
async def numbertales_create_upload_slot(params: UploadSlotInput) -> str:
    """入力画像 1 枚ぶんの署名付き PUT URL（15 分有効）と object_key を返す。1 枚 10MB まで、PNG・JPEG・WebP。

    返ってきた upload_command のとおりに画像を上げる。上げてよいのは、このパイプラインの生成結果と
    利用者自身の作品だけ。出所は 1 枚ずつ利用者に確かめる。画像は GCS の <接頭辞>/uploads/ に置かれる。

    Returns:
        str: JSON 文字列。{"status", "object_key", "upload_url", "method", "headers",
             "expires_in_seconds", "max_bytes", "upload_command", "message"}
    """
    slot = await asyncio.to_thread(output_sink.create_upload_slot, params.content_type)
    if slot["note"]:
        return json.dumps({"status": "error", "message": slot["note"]}, ensure_ascii=False, indent=2)
    slot.pop("note")
    headers = " ".join(f'-H "{name}: {value}"' for name, value in slot["headers"].items())
    return json.dumps({
        "status": "ok", **slot,
        "upload_command": f'curl -sS -X PUT {headers} --upload-file <画像ファイル> "<upload_url>"',
        "message": "upload_url へ headers を付けて PUT してください。受け付けるのは、このパイプラインの生成結果と"
                   "利用者自身の作品だけです。",
    }, ensure_ascii=False, indent=2)


# ── ツール: GCS 画像バイト取得（インライン表示用） ──────────────
@mcp.tool(
    name="numbertales_get_gcs_image",
    annotations={
        "title": "ナンバーテールズ GCS 画像バイト取得",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def numbertales_get_gcs_image(params: GetGcsImageInput) -> str:
    """GCS オブジェクトの画像バイトを base64 で返す（読み取り専用）。

    numbertales_list_gcs_logs が返す object_key を渡すと画像本体を base64 で取得できる。
    署名 URL に直接アクセスできない環境（アーティファクト等）でのインライン表示に使う。

    Args:
        params (GetGcsImageInput): object_key (str)

    Returns:
        str: JSON 文字列。スキーマ::
            {
              "object_key": str, "name": str, "mime_type": str,
              "content": str,   # base64
              "size": int,
              "note": str
            }
    """
    data = output_sink.fetch_gcs_image_b64(params.object_key)
    return json.dumps(data, ensure_ascii=False)


# ── ツール: Canva トークンリフレッシュ ─────────────────────────
@mcp.tool(
    name="numbertales_refresh_canva_token",
    annotations={
        "title": "Canva アクセストークンの読み直し",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
async def numbertales_refresh_canva_token() -> str:
    """Secret Manager の最新の CANVA_ACCESS_TOKEN を読み直す（Canva は呼ばず、更新もしない）。

    Stage 5 (Canva フィニッシング) が 401 で失敗する場合に呼び出す。
    トークンを更新するのは GitHub Actions の「Refresh Canva token」だけ（更新用トークンは 1 回しか使えず、
    ShapeChangerAI と共有しているため）。失効していたら、そのワークフローを手動で実行してから呼ぶ。

    Returns:
        str: JSON 文字列。スキーマ::
            {
              "status": "ok" | "error",
              "message": str
            }
    """
    from src.tools.refresh_canva_token import reload_token

    try:
        result = reload_token()
    except (EnvironmentError, RuntimeError) as e:
        result = {"status": "error", "message": str(e)}
    return json.dumps(result, ensure_ascii=False)


# ── 共通: 登録レスポンス ────────────────────────────────────────
def _submit_response(job: Any) -> str:
    return json.dumps(
        {
            "job_id": job.job_id,
            "status": job.status,
            "kind": job.kind,
            "message": f"生成ジョブを登録しました。numbertales_job_status に job_id='{job.job_id}' を渡して進捗を確認してください。",
        },
        ensure_ascii=False,
    )


# ── エントリポイント ────────────────────────────────────────────
def _normalize_transport(raw: Optional[str]) -> str:
    """環境変数の表記ゆれを SDK が受け付ける形に正規化する。"""
    t = (raw or "stdio").strip().lower().replace("_", "-")
    if t in ("http", "streamable", "streamable-http"):
        return "streamable-http"
    if t == "sse":
        return "sse"
    return "stdio"


def main() -> None:
    transport = _normalize_transport(os.getenv("MCP_TRANSPORT"))
    if transport != "stdio" and not ISSUER_URL and os.getenv("MCP_ALLOW_UNAUTHENTICATED") != "1":
        # MCP_ISSUER_URL が無いと OAuth が無効になり、認証なしで公開されてしまう
        raise SystemExit(
            "[ERROR] HTTP で動かすには MCP_ISSUER_URL (公開 URL) と MCP_AUTH_PASSPHRASE (合言葉) が必要です。"
            "手元の検証で認証なしにする場合だけ MCP_ALLOW_UNAUTHENTICATED=1 を指定してください。"
        )
    mcp.run(transport=transport)


if __name__ == "__main__":
    main()
