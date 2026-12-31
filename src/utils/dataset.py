"""
utils/dataset.py — manifest.jsonl からキャラクターデータを読み込むユーティリティ
Copyright © RadianN_kswg — CC BY-NC 4.0
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import importlib
import os
import re
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit


IMAGE_TEXT_POLICY = (
    "[画像内テキスト規則]\n"
    "設定資料の説明文・ラベル・サイン・透かしを転写しないこと。"
    "ただし公式の番号・紋章・衣装上の文字は識別要素として、指定部位に原典の字形で再現すること。\n"
    "Do not copy captions, labels, signatures or watermarks from reference sheets. "
    "Preserve official number markings, emblems and costume lettering in their original "
    "glyph shapes and specified locations; do not replace them with a generic font.\n"
)


def is_detail_reference(path: str) -> bool:
    """部位拡大図。上流では numberMark 等の category が null のためパスで識別する。"""
    return "/attr/" in str(path).replace("\\", "/").lower()


# 尾の部位図（attr/tailsUnit）は、キャラクターを背面から見た向きで描いてある（User 2026-12-07）。
# 背面から見た図では画面の右が本人の右（LATERALITY_RULE の「背面から見た図では逆」と同じ決まり）。333 の三つ編みの
# 尾が不自然になることがあり、向きを書けば改善するかを本番で確かめる（User の見立て）。
TAILS_UNIT_VIEW_NOTE = "尾の部位図は、キャラクターを背面から見た向きの図（画面の右が本人の右）。"


#: ラフや起点画像を添付する生成で、尾の形の基準を公式の部位図にする指示（2026-12-30 の 333 の描き比べの所見）。
TAILS_PRIORITY = (
    "[尾の形の基準]\n"
    "尾の形・本数・束ね方・各節の大きさと向きは、公式の尾の部位図と属性の記載を正とする。"
    "ラフ・レンダー・起点画像の尾の形がこれと違うときは写さず、部位図に合わせて描き直す。"
    "短くまとまった尾を、細長い三つ編みや髪の房のようにほどいて伸ばさない。\n"
)


def is_tails_unit_reference(path: str) -> bool:
    """尾の部位図（attr/tailsUnit）。"""
    return "/attr/tailsunit/" in str(path).replace("\\", "/").lower()


def detail_view_note(path: str) -> str:
    """部位図の添付ラベルに足す、図の向きの断り書き。尾の部位図だけが背面から見た図。"""
    return TAILS_UNIT_VIEW_NOTE if is_tails_unit_reference(path) else ""


_PIPELINE_FORMS = ("corefolder", "humanoid")
# 形態名以外の Formation は作品内の状態。既定で描くのは、豹変系女子の beforeChange (豹変前) と
# 獣爾騎兵の normal (獣化前)。
# shortcut: 既定の状態は作品ごとの語を並べただけ。他作品が状態別の外見を持ったらここへ足す。
_DEFAULT_STATES = ("beforeChange", "normal")


def appearance_details_for_form(record: dict, form: str) -> list[dict]:
    entries = ((record.get("db_record") or {}).get("AppearanceDetail")
               or (record.get("data") or {}).get("AppearanceDetail") or [])
    return [e for e in entries if isinstance(e, dict)
            and (e.get("Formation") in (None, form) or e.get("Formation") not in _PIPELINE_FORMS)]


# 指定が無いときに描く衣装。別衣装の項目が混ざると、2 着分の特徴が 1 枚に出る。
_DEFAULT_COSTUME = "usual"
# 権利上 AI に渡さない衣装と、その衣装を描いた画像。上流で指定できるようになるまで
# 下流で外す (CreationsDB #62)。NumberTales 61 のアイドル衣装はデザインが第三者のもの。
_AI_EXCLUDED_COSTUMES = frozenset({("#Works_NumberTales", "idol")})
_AI_EXCLUDED_IMAGE_STEMS = frozenset({
    "chr-dsgn-alt_wipNTS-61-idol", "emstk_corefolderNTS-61-idol1", "emstk_corefolderNTS-61-idol2",
})


def _bare_image_path(text: str) -> str:
    """画像の参照からクエリとフラグメントを外し、区切りを ``/`` にそろえる（GeneratorsAI #77 のレビュー）。

    公開 URL は ``?v=1`` や ``#top`` が付いても索引のファイル名と照合できるようにする。ローカルのパスは
    ファイル名に ``#`` を含みうるので、``#`` を外すのは URL のときだけにする（``?`` は従来どおり外す）。
    """
    norm = text.replace("\\", "/")
    if "://" in norm:
        parts = urlsplit(norm)
        return f"{parts.scheme}://{parts.netloc}{parts.path}"
    return norm.split("?", 1)[0]


# 他の作家に依頼した絵の置き場。原典の db_type.json は ``commissioned_PNGPath`` を ``AI_Optout: true`` と
# 宣言しており、CreationsAI は配布データから外している。画像フォルダーを総当たりする
# _collect_forced_local_images はその宣言を通らないので、置き場のフォルダー名でも外す（第三者の著作物を AI に渡さない）。
_AI_EXCLUDED_IMAGE_DIRS = frozenset({"commissioned"})


def is_ai_excluded_image(path: Any) -> bool:
    """AI に渡さない画像か。パス・URL・拡張子なしの DB 記載名のどれでも受ける。"""
    if not isinstance(path, str):
        return False
    bare = Path(_bare_image_path(path))
    return bare.stem in _AI_EXCLUDED_IMAGE_STEMS or any(part in _AI_EXCLUDED_IMAGE_DIRS for part in bare.parts[:-1])


# AI で生成した画像 (CreationsDB の ``isAIGeneration`` / ``Images_AIGeneration``) は公式のデザインではないので、
# 参照画像にも観察にも使わない。判定は上流が行い、CreationsAI が画像の項目と image-index.json に
# ``ai_generation: true`` を付ける。ここでは印を読むだけで、DB の宣言を読み直さない。
_AI_GENERATION_KEY = "ai_generation"
# 画像の項目だけに印があった画像の相対パス。_strip_ai_excluded が項目を外すときにレコードへ残し、
# ローカルの再走査や部位図（AppearanceDetail[].img_PNGName）から同じ画像が戻るのを防ぐ（GeneratorsAI #77 のレビュー）。
_AI_GENERATED_RELS_KEY = "_ai_generated_images"


def is_ai_generated_image(entry: Any) -> bool:
    """上流が AI 生成の印を付けた画像か。画像の項目 (dict) とパスのどちらでも受ける。"""
    if isinstance(entry, dict):
        if entry.get(_AI_GENERATION_KEY) is True:
            return True
        entry = entry.get("path")
    return isinstance(entry, str) and bool(entry) and _image_meta(entry).get(_AI_GENERATION_KEY) is True


def _usable_reference(path: Any) -> bool:
    """参照画像に使ってよいか（権利上 AI に渡さない画像と、AI 生成の印がある画像を除く）。"""
    return not is_ai_excluded_image(path) and not is_ai_generated_image(path)


def _flagged_by_record(record: dict[str, Any], path: Any) -> bool:
    """レコードが覚えている AI 生成画像（項目だけに印があったもの）を指すか。パス・URL のどちらでも受ける。"""
    rels = record.get(_AI_GENERATED_RELS_KEY) or ()
    if not rels or not isinstance(path, str):
        return False
    norm = _bare_image_path(path)
    return any(norm == rel or norm.endswith("/" + rel) for rel in rels)


def _entry_texts(entry: dict) -> set[str]:
    return {value.strip() for attr in entry.get("Attrs") or [] if isinstance(attr, dict)
            for value in (attr.get("value_EN"), attr.get("value_JP"))
            if isinstance(value, str) and value.strip()}


def drop_costumes(record: dict[str, Any], dropped: Callable[[str], bool]) -> dict[str, Any]:
    """``dropped(衣装の値)`` が真になる衣装の記述を落としたレコードを返す（元のレコードは変えない）。

    AppearanceDetail の項目に加え、AIHints に写されたその項目の文面も落とす。AIHints は項目の
    文面をそのまま、または ", " でつないで持つので、落とす項目だけが持つ文面で照合する。
    """
    sources = [record[key] for key in ("data", "db_record") if isinstance(record.get(key), dict)]
    entries = [e for src in sources for e in src.get("AppearanceDetail") or [] if isinstance(e, dict)]

    def gone(entry: dict) -> bool:
        return bool(entry.get("Costume")) and dropped(str(entry["Costume"]))

    if not any(gone(e) for e in entries):
        return record
    kept = set().union(*(_entry_texts(e) for e in entries if not gone(e)))
    texts = sorted(set().union(*(_entry_texts(e) for e in entries if gone(e))) - kept, key=len, reverse=True)
    alternatives = "|".join(re.escape(text) for text in texts)
    listed = re.compile(rf"(?:^|[,:] )(?:{alternatives})(?:$|, |\))") if texts else None

    def scrub(node: Any) -> Any:
        if isinstance(node, dict):
            # つないだ文（prompt_export 等）は部分的に削ると残骸が出るので空にする。
            # generation_ai_hints() が ai_tags から組み直す。
            return {key: "" if isinstance(value, str) and any(text in value for text in texts) else scrub(value)
                    for key, value in node.items()}
        if isinstance(node, list):
            return [scrub(item) for item in node
                    if not (listed and isinstance(item, str) and listed.search(item))]
        return node

    result = dict(record)
    for key in ("data", "db_record"):
        src = record.get(key)
        if isinstance(src, dict):
            src = dict(src)
            if isinstance(src.get("AppearanceDetail"), list):
                src["AppearanceDetail"] = [e for e in src["AppearanceDetail"]
                                           if not (isinstance(e, dict) and gone(e))]
            if src.get("AIHints"):
                src["AIHints"] = scrub(src["AIHints"])
            result[key] = src
    if result.get("ai_hints"):
        result["ai_hints"] = scrub(result["ai_hints"])
    return result


def _image_rel(value: Any) -> str:
    """画像の参照（相対パス・ローカルパス・公開 URL）を ``data/...`` からの相対パスにそろえる。そろわなければ空。"""
    if not isinstance(value, str) or not value:
        return ""
    norm = _bare_image_path(value)
    return "data/" + norm.split("/data/", 1)[1] if "/data/" in norm else (norm if norm.startswith("data/") else "")


def _flagged_image_rels(node: Any) -> set[str]:
    """画像の項目に AI 生成の印があるものの相対パス。"""
    if isinstance(node, dict):
        if node.get(_AI_GENERATION_KEY) is True:
            return {_image_rel(node.get("path"))} - {""}
        return set().union(*(_flagged_image_rels(value) for value in node.values()))
    if isinstance(node, list):
        return set().union(*(_flagged_image_rels(item) for item in node))
    return set()


def _drop_excluded_images(node: Any, flagged: frozenset[str] = frozenset()) -> Any:
    def keep(value: Any) -> bool:
        path = value.get("path") if isinstance(value, dict) else value
        if is_ai_excluded_image(path) or (isinstance(value, dict) and value.get(_AI_GENERATION_KEY) is True):
            return False
        return not (flagged and _image_rel(path) in flagged)

    if isinstance(node, dict):
        return {key: _drop_excluded_images(value, flagged) for key, value in node.items()
                if not isinstance(value, str) or keep(value)}
    if isinstance(node, list):
        return [_drop_excluded_images(item, flagged) for item in node if keep(item)]
    return node


def _strip_ai_excluded(record: dict[str, Any], raw_line: str = "") -> dict[str, Any]:
    """権利上 AI に渡さない衣装の記述と画像を、読み込んだレコードから外す。"""
    work_key = record.get("work_key")
    record = drop_costumes(record, lambda costume: (work_key, costume) in _AI_EXCLUDED_COSTUMES)
    if f'"{_AI_GENERATION_KEY}"' in raw_line or any(stem in raw_line for stem in _AI_EXCLUDED_IMAGE_STEMS):
        # 画像の項目だけに印があっても、同じ画像を指す ai_hints の参照 URL を残さない（GeneratorsAI #77 のレビュー）
        flagged = frozenset(_flagged_image_rels([record.get("images"), record.get("preferred_reference_images")]))
        record = dict(record)
        for key in ("images", "preferred_reference_images", "ai_hints"):
            if record.get(key):
                record[key] = _drop_excluded_images(record[key], flagged)
        if flagged:
            record[_AI_GENERATED_RELS_KEY] = sorted(flagged)
    return record


def _vocab_tail(token: Any) -> str:
    """'#BodyPart_Arm' → 'Arm'。語彙トークンの接頭辞を落として画像モデル向けの平文にする。"""
    return str(token).split("_", 1)[-1].lstrip("#") if token else ""


def _format_appearance_detail_entry(entry: dict, drawn: tuple[str, ...] = ()) -> str:
    """``drawn`` は名前で選んだ状態。空なら既定の状態（``_DEFAULT_STATES``）を描く。"""
    side = _vocab_tail(entry.get("Laterality"))
    head = " / ".join(filter(None, (
        ", ".join(_vocab_tail(b) for b in entry.get("BodyPart") or []),
        # 「Left」だけだと画面の左と読まれる。本人の左右だと明示する（LATERALITY_RULE）
        f"character's {side}" if side else "",
        _vocab_tail(entry.get("DesignElement")),
    )))
    values: list[str] = []
    for attr in entry.get("Attrs") or []:
        if not isinstance(attr, dict):
            continue
        value = attr.get("value_EN") or attr.get("value_JP") or next(
            (_vocab_tail(v) for k, v in attr.items() if k.startswith("vdict_")), "")
        if not value and attr.get("value_Num") is not None:  # 尾・翼の本数 (#DesignAttr_Count)
            value = f"{_vocab_tail(attr.get('AttrLabel')).lower()}: {attr['value_Num']}"
        about = attr.get("about_EN") or attr.get("about_JP")
        if value and about:  # 辞書コードに添えた個体差 (垂れ耳・フードで隠れる等)
            value = f"{value} ({about})"
        if value:
            values.append(str(value))
    note = entry.get("Note_EN") or entry.get("Note_JP")
    img = entry.get("img_PNGName")
    state = entry.get("Formation")
    if state not in (None, *_PIPELINE_FORMS, *(drawn or _DEFAULT_STATES)):
        # 設定画には別状態も描かれている。捨てると観察・検査が通常の姿の特徴と取り違える。
        rule = "今回の絵には描かない" if drawn else "シーンがこの状態を指定した場合だけ描く"
        head = f"[別状態 {state} だけの特徴。{rule}] {head}"
    return (f"- {head}: " + "; ".join(values)
            + (f" ({note})" if note else "")
            + (f" [部位図: {img}]" if img else ""))


#: 部位の左右（character's Left など）の読み方。ShapeChangerAI の prompt_builder と同じ文面。書いていなかったため、
#: 「Left」を画面の左と読んだラフと清書で、25 の番号が 3 回とも本人の右胸に描かれた（2026-12-02 の合同）
LATERALITY_RULE = (
    "左右はすべてキャラクター本人の左右。正面や斜め前から見た図では、本人の右側（右腕・右耳など）は画面の左側に、"
    "本人の左側は画面の右側に来る。背面から見た図では逆になる。片側だけの特徴（腕章・番号・髪の結び目・片耳の模様など）は、"
    "参照画像と同じ側の体に描く。鏡写しにしない。\n"
    "Left and right always mean the character's own left and right. In front and three-quarter front views the"
    " character's right side appears on the LEFT of the image and the left side on the right; in back views it is"
    " the other way round. Put one-sided features on the same side of the body as in the references; never mirror them.\n"
)


def build_appearance_detail_block(record: dict, form: str) -> str:
    """対象形態の AppearanceDetail を平文で渡す。生 JSON は語彙トークン・null が
    プロンプトを数千字薄めるため、部位/左右/要素/属性値/注記/部位図名だけに圧縮する。"""
    entries = appearance_details_for_form(record, form)
    if not entries:
        return design_brief_block(record) + _state_block(record, form)
    selected = (record.get("_selection") or {}).get("state")
    drawn = (selected,) if selected else ()
    canon = ("AIHints を正典とし、以下は対象形態の部位・左右・形状・配色・番号の補助仕様。"
             if record.get("ai_hints") or _is_numbertales(record) else
             "AIHints を持たない作品のため、以下の部位・左右・形状・配色の仕様を外見の正典とする。")
    return (
        design_brief_block(record)
        + "[DB部位別仕様]\n"
        + canon +
        "部位図はその部位だけの拡大資料であり、全身や構図の見本ではない。"
        "部位図が付いた部位は、部位図の形と配色を写す。説明文の「〜 motif」は意匠の由来を述べたもので、"
        "その物の絵（アイコン・小物・記号）を描き足す指示ではない。\n"
        "「サソリ型」「猫型(アクセサリー)」などの尾タイプ名は分類ラベルであり、"
        "生物の実物や毒針・外骨格そのものを描き足す指示ではない。"
        "尾の形・節・分岐は部位図と属性値を優先する。\n"
        "Parts with a part diagram copy the diagram's shape and colours; a \"... motif\" in the text names"
        " what the design was inspired by, not an icon or object to draw on it.\n"
        "Tail type names such as \"Scorpion-type\" or \"Cat-type (accessory)\" are taxonomy labels, not"
        " instructions to draw a literal animal body, stinger, or exoskeleton. For tail morphology,"
        " prioritize the part diagrams and the listed attributes (shape, segment count, and branching).\n"
        + LATERALITY_RULE
        + "\n".join(_format_appearance_detail_entry(e, drawn) for e in entries) + "\n\n"
        + _state_block(record, form)
    )


def _collect_appearance_detail_images(record: dict, form: str, base: str) -> list[str]:
    """DB が宣言する実名を索引の実パスへ照合する。番号からファイル名は組み立てない。"""
    names = {e["img_PNGName"] for e in appearance_details_for_form(record, form)
             if isinstance(e.get("img_PNGName"), str) and e["img_PNGName"]}
    work = _extract_work_dir_from_key(record.get("work_key") or "#Works_NumberTales")
    db = Path(record.get("db_source") or "").stem.lower()
    paths: list[str] = []
    for filename, entries in _image_index_meta(_image_index_path()).items():
        if filename not in names and Path(filename).stem not in names:
            continue
        for rel, _ in entries:
            if not rel.startswith(f"data/{work}/Images/"):
                continue
            if db and f"/{db}/" not in rel.lower():
                continue
            path = Path(base) / rel
            if path.resolve().is_relative_to(Path(base).resolve()) and path.is_file():
                _append_unique(paths, str(path))
    return paths


def _append_unique(values: list[str], value: Any) -> None:
    if not isinstance(value, str):
        return
    text = value.strip()
    if text and text not in values:
        values.append(text)


def generation_ai_hints(record: dict[str, Any]) -> dict[str, Any]:
    """構造再同期済み ai_tags を優先し、原文を変更せず生成用の文面を返す。"""
    hints = record.get("ai_hints") or {}
    common = dict(hints.get("common") or {})
    for key, value in common.items():
        if isinstance(value, str) and value.lstrip().lower().startswith("todo:"):
            common[key] = ""
        elif isinstance(value, list):
            common[key] = [item for item in value if not isinstance(item, str)
                           or not item.lstrip().lower().startswith("todo:")]
    forms = {}
    for form, source in (hints.get("forms") or {}).items():
        if not source.get("ai_tags"):
            forms[form] = source
            continue
        tags = [tag for tag in source["ai_tags"] if not tag.lstrip().lower().startswith("todo:")]
        positive = {tag.strip().casefold() for tag in tags}
        # Vision 由来の旧説明は構造再同期で更新されないため、混在させない。
        current = dict(source, ai_tags=tags, natural_language_description=", ".join(tags),
                       outfit_features=[], silhouette_notes={})
        for key in ("negative_visuals", "negative_keywords"):
            current[key] = [item for item in source.get(key) or [] if item.strip().casefold() not in positive]
        current["prompt_export"] = ", ".join(tags)
        current["negative_prompt_export"] = ", ".join(current["negative_visuals"])
        forms[form] = current
    return {**hints, "common": common, "forms": forms}


def _sanitize_natural_language_description(text: Any) -> str:
    """翻訳指示のメタ文言を除去し、モデルに渡す説明文を安定化する。"""
    if not isinstance(text, str):
        return ""
    cleaned = text.strip()
    cleaned = re.sub(r"^\[TRANSLATE[^\]]*\]:\s*", "", cleaned, flags=re.IGNORECASE)
    return cleaned


def _image_index_path() -> str:
    return os.environ.get(
        "IMAGE_INDEX_PATH",
        str(_project_root() / "_creations-ai" / "ai-dataset" / "image-index.json"),
    )


def _index_entry_path(entry: Any) -> str:
    """image-index.json の配列要素からパス文字列を取り出す。

    2026-09-07 (CreationsAI#1 / GeneratorsAI#20 依頼2・破壊的変更): 要素が
    パス文字列から ``{"path": ..., "category": ..., "long_edge_px": ...}`` の
    オブジェクトへ変わった。旧形式 (文字列) も読めるようにして移行の谷を作らない。
    """
    if isinstance(entry, str):
        return entry
    if isinstance(entry, dict):
        value = entry.get("path")
        if isinstance(value, str):
            return value
    return ""


@lru_cache(maxsize=4)
def _image_index_meta(index_path: str) -> dict[str, tuple[tuple[str, dict[str, Any]], ...]]:
    """image-index.json の画像メタを ``{ファイル名: ((相対パス, メタ), ...)}`` で返す。

    索引のパスは creations-db ルート相対 (``data/...``)、実際に扱うのは絶対パスなので、
    ファイル名で引いてから相対パスが末尾一致するものを採る (同名衝突があっても誤答しない)。
    """
    try:
        with open(index_path, encoding="utf-8") as f:
            idx = json.load(f)
    except (OSError, ValueError) as err:  # 索引が無くても推定へ落ちるだけ
        print(f"[WARN] image-index.json を読めないためカテゴリを推定します: {index_path} ({err})")
        return {}

    buckets: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    sources: list[Any] = list((idx.get("general_images") or []))
    for work in (idx.get("works") or {}).values():
        if isinstance(work, dict):
            for field in ("images", "references", "general_images"):
                sources.extend(work.get(field) or [])
    for entry in sources:
        rel = _index_entry_path(entry).replace("\\", "/")
        if not rel:
            continue
        meta = entry if isinstance(entry, dict) else {}
        buckets.setdefault(rel.rsplit("/", 1)[-1], []).append((rel, meta))
    return {name: tuple(items) for name, items in buckets.items()}


def _image_meta(path_text: str) -> dict[str, Any]:
    """image-index.json が持つ画像メタ (category / 解像度 / 言語変種) を返す。索引外は空辞書。"""
    # 公開 URL のクエリ (``?v=1`` など) とフラグメントは索引のファイル名に無いので外して照合する（GeneratorsAI #77 のレビュー）
    norm = _bare_image_path(path_text)
    for rel, meta in _image_index_meta(_image_index_path()).get(norm.rsplit("/", 1)[-1], ()):
        if norm == rel or norm.endswith("/" + rel):
            return meta
    return {}


def _image_category(path_text: str) -> str:
    """画像の種別。上流実測の ``category`` を正典とし、索引外のパスだけ推定に落とす。

    2026-09-07 (GeneratorsAI#20 依頼3): パス名ヒューリスティックは索引外
    (``Ref_Glossary/`` の作品共通図・``NT_ORIGIN_REFS_DIR`` の作者指名画像) 専用へ後退。
    上流が種別を増やしても (``card_design`` / ``new_year`` 等) 追従漏れが起きない。
    """
    meta = _image_meta(path_text)
    if meta:
        return meta.get("category") or "other"
    return _infer_image_category(path_text)


# 種別名の表記ゆれ → 上流 image-index の `category` 表記。DB のフィールド名
# (`ConceptAlt_PNGName` 等) やパス名は区切り無しの camelCase 由来なので突き合わせに必要。
# `cocneptalt` は原典 DB 側の綴り誤りに対する既存の受け皿 (上流修正まで維持)。
_CATEGORY_ALIASES: dict[str, str] = {
    "cocneptalt": "concept_alt",
    "conceptalt": "concept_alt",
    "designalt": "design_alt",
    "tailsunit": "tails_unit",
    "carddesign": "card_design",
    "newyear": "new_year",
}


def _normalize_category_name(name: str) -> str:
    return _CATEGORY_ALIASES.get(name, name)


def _infer_image_category(path_text: str) -> str:
    """索引に載っていない画像の種別をパス名から推定する (フォールバック専用)。"""
    lower = path_text.replace("\\", "/").lower()
    if "/attr/tailsunit/" in lower:
        return "tails_unit"
    for segment in (p for p in lower.split("/") if p):
        normalized = _normalize_category_name(segment)
        if normalized in {
            "corefolder", "arts", "design", "design_alt", "concept", "concept_alt",
            "catalog", "humanoid", "tails_unit", "card_design", "new_year",
            "weakening", "keycapper",
        }:
            return normalized
    return "other"


def _get_category_priority(form: str) -> dict[str, int]:
    if form == "humanoid":
        # tails_unit (2026-07-10 addon-ai-tag 追加): 尾の構造化資料画像。
        # 尾の形状・分岐は DesignAlt 同様に確定情報のため design 系のすぐ後に置く。
        # catalog (2026-08-29): 作者直筆のキャラデザ表。作風・識別要素の最強アンカーとして design 系の後に置く。
        # 2026-09-07 (GeneratorsAI#20 依頼3): 種別名を上流 image-index の `category` 表記へ
        # 統一 (designalt → design_alt / conceptalt → concept_alt)。humanoid は
        # Humanoid_PNGPath 由来の形態確定画像なので arts の直後に置く。
        ordered = ["arts", "humanoid", "design", "design_alt", "tails_unit", "catalog", "concept", "concept_alt"]
    else:
        # arts (完成イラスト) を 2 位へ (2026-08-29): 作風は完成イラストにしか宿らないため、
        # ref_limit の枠から設定画に押し出されないようにする。
        ordered = ["corefolder", "arts", "design", "design_alt", "catalog", "concept", "concept_alt"]

    return {name: idx for idx, name in enumerate(ordered)}


def _get_db_priority(path_text: str) -> int:
    lower = path_text.replace("\\", "/").lower()
    # 2026-11-28: 上流が人間キャラクターを PrimaryHuman / SemiPrimaryHuman へ分けた。親 DB の直後に置く。
    db_order = ["db_primary", "db_primaryhuman", "db_semiprimary", "db_semiprimaryhuman",
                "db_secondary", "db_selfsecondary"]
    for idx, db_name in enumerate(db_order):
        if f"/{db_name}/" in lower:
            return idx
    return len(db_order)


def _get_within_category_priority(path_text: str, form: str) -> int:
    """同カテゴリ内の細かい優先度を返す。小さいほど優先。"""
    lower = path_text.replace("\\", "/").lower()

    if form == "corefolder":
        if "/corefolder/" in lower:
            return 0
        if "/arts/corefolders/" in lower:
            return 1
    elif form == "humanoid":
        if "/arts/humanoids/" in lower:
            return 0
        if "/humanoid" in lower:
            return 1

    return 5


def _apply_form_reference_focus(paths: list[str], form: str) -> list[str]:
    """形態ごとの参照絞り込みを適用する。"""
    if form != "corefolder":
        return paths

    focused_primary: list[str] = []
    focused_fallback: list[str] = []
    for path in paths:
        category = _image_category(path)
        lower = path.replace("\\", "/").lower()
        if category in ("corefolder", "catalog") or "/arts/corefolders/" in lower:
            _append_unique(focused_primary, path)
        elif category == "concept":
            _append_unique(focused_fallback, path)

    # 2026-08-29: primary があっても concept を全捨てしない。
    # emstk 系スタンプだけが primary になるキャラで作風情報が枯れるのを防ぐため、
    # concept を 1 枚だけ残す。
    if focused_primary:
        return focused_primary + focused_fallback[:1]
    if focused_fallback:
        return focused_fallback

    return paths


def _sort_paths_for_form(
    paths: list[str],
    form: str,
    preferred: frozenset[str] = frozenset(),
) -> list[str]:
    """参照画像を「種別 → 上流の代表指定 → 形態適合 → DB 格 → 原寸 → 元順」で並べる。

    2026-09-07 (GeneratorsAI#20 依頼3): 種別を上流 `category` に、原寸判定を
    `is_large_original_candidate` (長辺 1024px 以上) に委譲。``preferred`` は
    レコードの ``preferred_reference_images`` (上流が宣言する代表画像) の絶対パス集合で、
    同種別内では代表指定を先に出す。原寸は DB 格 (Primary が正典) の後に置く
    — 解像度より原典性を優先する。
    """
    category_priority = _get_category_priority(form)
    ranked = sorted(
        enumerate(paths),
        key=lambda item: (
            category_priority.get(_image_category(item[1]), len(category_priority)),
            0 if item[1] in preferred else 1,
            _get_within_category_priority(item[1], form),
            _get_db_priority(item[1]),
            not _image_meta(item[1]).get("is_large_original_candidate", False),
            item[0],
        ),
    )
    return [path for _, path in ranked]


def _extract_work_dir_from_key(work_key: str) -> str:
    return work_key[1:] if work_key.startswith("#") else work_key


# corefolder 形態では人型衣装語をプロンプトの「現在形態の重点要素」に載せないようフィルタする。
# `_creations-ai` の outfit_features には humanoid 服飾語が混入している事例があり、
# そのまま prompt に入れると生成モデルが人型装を描いてしまう。
# 2026-06-09: 追加 (A2) — arm warmer / sock / shoe / high heel / bodysuit / armored /
# metallic leg / tunic / belt / cap / beret / hat / mask / hair ornament 系を捕捉し、
# 18 時バッチで観察された corefolder への humanoid 衣装混入を減らす。
_HUMANOID_OUTFIT_KEYWORDS: tuple[str, ...] = (
    # 既存（衣服・装飾の humanoid 専用語）
    "blazer", "shirt", "tshirt", "t-shirt", "shorts", "boots", "boot",
    "dress", "robe", "jacket", "uniform", "skirt", "pants", "trousers",
    "choker", "turtleneck", "sailor-collar", "sailor collar", "scarf",
    "necktie", "tie ", "stocking", "tights", "leggings", "coat", "sweater",
    "vest", "cardigan", "kimono", "hakama", "yukata", "gloves", "glove",
    "sash", "waist", "collar", "sleeve",
    # 追加 (2026-06-09 A2): 足回り・装甲・帽子・髪飾り・マスク
    "arm warmer", "leg warmer",
    "sock", "sneaker", "shoe", "high heel", "heels",
    "bodysuit", "body suit",
    "armored", "armor", "metallic leg", "leg element",
    "tunic", "belt",
    "cap ", "cap,", " cap", "beret", "messenger cap", "baseball cap",
    "hat ", " hat", "hat,",
    "mask",
    "hair ornament", "hair pin", "hairpin", "hair ribbon", "hair tie",
)

# silhouette_notes 内の各セグメントを判定する語彙。outfit_features より厳しく具体化し、
# 球体本体や色味の説明（"warmer coloring"等）を誤って削らないようにする。
_SILHOUETTE_HUMANOID_KEYWORDS: tuple[str, ...] = (
    "arm warmer", "leg warmer",
    "sock", "socks", "sneaker", "sneakers", "shoes", "shoe,",
    "high heel", "heels",
    "metallic leg", "leg element", "angular metallic",
    "armor plating", "armored bodysuit", "bodysuit", "body suit",
    "tunic",
    "human arm", "human leg", "human torso", "humanoid torso",
    "bare leg", "bare-leg", "bare legs",
    "thigh-high", "knee-high",
    "boots", "stocking", "tights",
    # 旧 body_description の人型装飾は混入を防ぎ、形態別の attached_items から残す。
    "hair pin", "hairpin", "hair ornament", "hair ribbon", "hair tie",
    "hologram ring", "halo-like hologram", "holographic ring",
)


def _filter_corefolder_outfit_features(features: list[str]) -> list[str]:
    """corefolder 形態の outfit_features から humanoid 服飾語を除外して返す。

    残すのは「番号 marking」「hood / shell / harness / core 系」を中心とした
    コアフォルダ記号要素だけ。フィルタ結果が空ならその旨を呼び出し側で処理する。
    """
    if not features:
        return []
    kept: list[str] = []
    for feature in features:
        if not isinstance(feature, str):
            continue
        text = feature.strip()
        if not text:
            continue
        lower = text.lower()
        if any(keyword in lower for keyword in _HUMANOID_OUTFIT_KEYWORDS):
            continue
        kept.append(text)
    return kept


def _filter_corefolder_silhouette_notes(notes: list[str]) -> list[str]:
    """corefolder の silhouette_notes から humanoid 衣装・四肢の節を除外する。

    silhouette_notes は "; " 区切りの文を持ちうるので、セグメント単位で判定し、
    残ったセグメントだけを再結合する。空になった note 自体は捨てる。
    主に新スキーマの `body_description` 側に適用する想定（強めのフィルタ）。
    """
    if not notes:
        return []
    kept_notes: list[str] = []
    for note in notes:
        if not isinstance(note, str):
            continue
        text = note.strip()
        if not text:
            continue
        segments = re.split(r"[;；]", text)
        kept_segments: list[str] = []
        for seg in segments:
            seg_text = seg.strip()
            if not seg_text:
                continue
            lower = seg_text.lower()
            if any(kw in lower for kw in _SILHOUETTE_HUMANOID_KEYWORDS):
                continue
            kept_segments.append(seg_text)
        if not kept_segments:
            continue
        kept_notes.append("; ".join(kept_segments))
    return kept_notes


# attached_items (新スキーマの装着アクセサリ) に対するゆるめのフィルタ。
# キャラ固有のティアラ・マスク・ネックレス・ホログラム輪などは「設定上の装飾」として残し、
# 明確な humanoid 衣装語（pants / dress / shoes / bodysuit など）だけを除外する。
# 2026-06-09 (A5): _creations-db addon-ai-tag の silhouette_notes object 化に対応。
_ATTACHED_ITEM_HUMANOID_KEYWORDS: tuple[str, ...] = (
    "pants", "trousers", "shorts", "skirt", "dress", "robe",
    "blazer", "shirt", "blouse", "jacket", "coat", "sweater",
    "vest", "cardigan", "uniform", "hoodie",
    "bodysuit", "body suit", "leotard",
    "shoes", "boots", "sneakers", "loafers", "high heels",
    "socks", "stockings", "tights", "leggings",
    "kimono", "hakama", "yukata",
    "human arms", "human legs", "human torso",
    "arm warmers", "leg warmers",
    "metallic leg", "armored leg",
)


def _filter_corefolder_attached_items(items: list[str]) -> list[str]:
    """corefolder の attached_items から明確な humanoid 衣装語のみ除外する。

    body_description より弱いフィルタ。キャラ固有装飾（tiara / crown / mask / necklace /
    hologram ring / hair accessory 等）はそのまま残す。
    """
    if not items:
        return []
    kept_items: list[str] = []
    for item in items:
        if not isinstance(item, str):
            continue
        text = item.strip()
        if not text:
            continue
        segments = re.split(r"[;；]", text)
        kept_segments: list[str] = []
        for seg in segments:
            seg_text = seg.strip()
            if not seg_text:
                continue
            lower = seg_text.lower()
            if any(kw in lower for kw in _ATTACHED_ITEM_HUMANOID_KEYWORDS):
                continue
            kept_segments.append(seg_text)
        if not kept_segments:
            continue
        kept_items.append("; ".join(kept_segments))
    return kept_items


def _extract_silhouette_notes_for_prompt(
    form_data: dict[str, Any],
    form: str,
) -> tuple[list[str], list[str]]:
    """silhouette_notes を新旧両スキーマから (body, attached) のペアで取り出す。

    新スキーマ (`{body_description: [...], attached_items: [...]}`) と
    旧スキーマ (flat `[...]`) の両方に対応。corefolder の場合は
    `body_description` には強フィルタを、`attached_items` には弱フィルタを掛ける。
    """
    raw = form_data.get("silhouette_notes")
    body: list[str] = []
    attached: list[str] = []

    if isinstance(raw, dict):
        body = [
            str(x).strip()
            for x in (raw.get("body_description") or [])
            if str(x).strip()
        ]
        attached = [
            str(x).strip()
            for x in (raw.get("attached_items") or [])
            if str(x).strip()
        ]
    elif isinstance(raw, list):
        # 旧 array 形式は body_description として扱う（attached なし）。
        body = [str(x).strip() for x in raw if str(x).strip()]

    if form == "corefolder":
        body = _filter_corefolder_silhouette_notes(body)
        attached = _filter_corefolder_attached_items(attached)

    return body, attached


def _sanitize_corefolder_form_description(text: Any) -> str:
    """corefolder の natural_language_description から humanoid 衣装節を除去する。

    `_sanitize_natural_language_description` の上位互換。
    "Corefolder form: oversized coat over wide-leg pants, with the number '7' marked"
    のような文章を `,` `;` で分割し、humanoid 衣装語を含むセグメントだけ除外する。
    "Corefolder form:" のような形態プレフィックスは保持する。
    全セグメント除去された場合は球体型の汎用記述で補填し、空文字を返さない。
    """
    cleaned = _sanitize_natural_language_description(text)
    if not cleaned:
        return ""
    prefix_match = re.match(
        r"^(\s*corefolder form\s*[:：]?\s*)", cleaned, flags=re.IGNORECASE
    )
    if prefix_match:
        prefix = prefix_match.group(1)
        body = cleaned[prefix_match.end():]
    else:
        prefix = ""
        body = cleaned
    segments = re.split(r"[,，;；]", body)
    kept_segments: list[str] = []
    removed_any = False
    for seg in segments:
        seg_text = seg.strip().rstrip(".")
        if not seg_text:
            continue
        lower = seg_text.lower()
        if any(kw in lower for kw in _HUMANOID_OUTFIT_KEYWORDS):
            removed_any = True
            continue
        kept_segments.append(seg_text)
    if not removed_any:
        return cleaned
    if not kept_segments:
        fallback = (
            "a spherical cushion-like compact body in the character's signature color,"
            " with the number marking on the harness or front of the sphere"
        )
        return ((prefix or "Corefolder form: ") + fallback + ".").strip()
    rebuilt = ", ".join(kept_segments).strip()
    if not rebuilt.endswith("."):
        rebuilt += "."
    return ((prefix or "") + rebuilt).strip()


def _extract_face_features_for_corefolder(silhouette_features: list[str]) -> list[str]:
    """corefolder 形態でも有効な「顔/瞳」要素を silhouette_features から抽出する。

    corefolder は球体型で髪・耳・尻尾は持つが、blonde ponytail などの髪型指示は
    球体コアと矛盾するため通常は除外している。一方「瞳の色」「耳の種類」「尻尾の数」は
    顔パーツやアクセサリとして表現に効くため、それだけを再注入する。
    """
    if not silhouette_features:
        return []
    kept: list[str] = []
    for feature in silhouette_features:
        if not isinstance(feature, str):
            continue
        text = feature.strip()
        if not text:
            continue
        lower = text.lower()
        # 髪型・髪色のような hair/ponytail/braid を含む要素は corefolder に矛盾する。
        if any(banned in lower for banned in ("hair", "ponytail", "braid", "bun")):
            continue
        # 瞳色・耳・尻尾は corefolder の顔/種別記号としても有効。
        if any(keep in lower for keep in ("eye", "ears", "tail", "fang", "horn")):
            kept.append(text)
    return kept


# ── インデックスバッジ命名 (2026-08-02 上流一括改名) ───────────────────────────
# 上流 creations-db が画像ファイル名の識別子を「インデックスバッジ」体系へ一括改名した
# (`_work_in_progress/2026-08-02_progress_image-rename-index-badge.md`、NumberTales 574 件)。
#
#   旧: cnsp_img57.png     / cnsp_img2-alt.png  / attr_numberMark10alt.png / cnsp_img67-A.png
#   新: cnsp_imgNTS-57.png / cnsp_imgNTS-2B.png / attr_numberMarkNTS-10D.png / cnsp_imgNTS-67B.png
#
# 命名規則は `{prefix}_{kind}{Works_Code}-{バッジ本体}{接尾辞}`。
#   - `Works_Code`  … `data/db_meta.json` の `CreationWorks.<work_key>.Works_Code` (NumberTales = "NTS")
#   - `バッジ本体`  … 作品別 `db_type.json` の `$IndexDef.$badge`。NumberTales は
#                     `keys: ["Num_Badge", {key:"Num", whenMissing:"Num_Badge"}]` ＝ Num_Badge 優先、無ければ Num
#   - `接尾辞`      … `-humanoid` / `-1` / `RZ` (旧 -numberize) / `MP` (旧 -mp) など。改名では触られていない
#
# 番号の直書きだった旧命名を前提にした部分一致では、新命名で次の破綻が起きる:
#   - `Num:"2-alt"` (バッジ `2B`) は "2-alt" を含まないファイル名になり参照画像を全て失う
#   - `Num:2` の部分一致が `NTS-2B` (=2-alt) や接尾辞 `-2` (`NTS-10-2` 等) を拾い他キャラが混入する
#   - `Num:67` と `Num:"67-old"` がバッジ `67A` / `67B` に分かれ、互いの画像を取り違える
#
# そこで「ファイル名からバッジを読み取り、レコードのバッジと厳密一致させる」方向で照合する。
# 逆向き (バッジからファイル名を組み立てる) は上流も実装していない — 接尾辞と連名が復元できないため。
_BADGE_RUN_RE = re.compile(r"[0-9a-z]+")


@lru_cache(maxsize=8)
def _load_works_code(work_key: str, creations_db_base: str = "") -> str:
    """作品の `Works_Code` (ファイル名に載る作品コード) を返す。取得できなければ空文字。

    `data/db_meta.json` の `CreationWorks.<work_key>.Works_Code` が正。
    """
    roots: list[Path] = []
    if creations_db_base:
        roots.append(Path(creations_db_base))
    roots.append(_creations_db_repo_root())

    for root in roots:
        meta_path = root / "data" / "db_meta.json"
        try:
            with meta_path.open(encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue
        works = meta.get("CreationWorks")
        if not isinstance(works, dict):
            continue
        entry = works.get(work_key)
        if not isinstance(entry, dict):
            # `Works_NumberTales` のように `#` を欠いた指定でも引けるようにする。
            entry = works.get(f"#{_extract_work_dir_from_key(work_key)}")
        if isinstance(entry, dict):
            code = entry.get("Works_Code")
            if isinstance(code, str) and code.strip():
                return code.strip()
    return ""


def _extract_record_badge(record: dict[str, Any]) -> str:
    """レコードのインデックスバッジ本体を返す (`Num_Badge` 優先、無ければ `Num`)。

    `$IndexDef.$badge` の `whenMissing` 宣言に対応する。バッジを持たない作品では空文字。
    """
    for source in (record.get("data"), record.get("db_record")):
        if not isinstance(source, dict):
            continue
        for key in ("Num_Badge", "Num"):
            value = source.get(key)
            if value is None:
                continue
            text = str(value).strip()
            if text:
                return text
    return ""


@lru_cache(maxsize=8)
def _load_badge_vocabulary(work_key: str, manifest_path: str = "") -> tuple[str, ...]:
    """作品内に実在するバッジ本体を **長い順** に返す (最長前方一致で使う)。

    ファイル名の `NTS-` 直後は `57` / `2B` / `10D` のようなバッジと、`RZ` / `MP` のような
    接尾辞が地続きに並ぶ (`NTS-57RZ`)。区切り文字が無いため、語彙との最長前方一致でしか
    バッジ本体を切り出せない。`2` と `2B`、`67A` と `67` を取り違えないための順序。
    """
    try:
        records = load_manifest(manifest_path or None)
    except (OSError, json.JSONDecodeError):
        return ()

    badges: set[str] = set()
    for record in records:
        if record.get("_type") != "character":
            continue
        if record.get("work_key") != work_key:
            continue
        badge = _extract_record_badge(record)
        if badge:
            badges.add(badge)
    return tuple(sorted(badges, key=lambda b: (-len(b), b)))


def _badge_tokens_in_filename(
    path_text: str,
    works_code: str,
    vocabulary: tuple[str, ...],
) -> set[str]:
    """ファイル名に含まれる `{Works_Code}-{バッジ}` を語彙との最長前方一致で解決して返す。

    連名 (`art_imgNTS-56,NTS-65-corefolderA.png`) は複数バッジを返す。
    バッジ命名を持たないファイル名 (`art_numbertalesAniv2nd.png` 等) では空集合。
    """
    if not works_code or not vocabulary:
        return set()

    name = Path(path_text.replace("\\", "/")).name.lower()
    prefix = f"{works_code.lower()}-"
    found: set[str] = set()
    cursor = 0
    while True:
        index = name.find(prefix, cursor)
        if index < 0:
            break
        cursor = index + len(prefix)
        run = _BADGE_RUN_RE.match(name, cursor)
        if run is None:
            continue
        text = run.group(0)
        for badge in vocabulary:  # 長い順なので最初の前方一致が最長一致
            if text.startswith(badge.lower()):
                found.add(badge)
                break
    return found


def _looks_like_target_character(
    path_text: str,
    num_value: Any,
    *,
    badge: str = "",
    work_key: str = "",
    creations_db_base: str = "",
    require_badge: bool = False,
) -> bool:
    """パスが対象キャラクター本人の画像かを判定する。

    新命名 (インデックスバッジ) を第一の正とし、ファイル名からバッジを解決できた場合は
    レコードのバッジとの **厳密一致** で判定する。

    バッジを解決できないファイル名 (イベント年月ベースの `art_numbertalesAniv2nd.png` 等や、
    バッジ命名を持たない作品) の扱いは呼び出し文脈で変える:

    - ``require_badge=True``  … DB が紐付けていない **ディレクトリ総当たり** 由来。
      キャラクターを同定できないパスは他キャラの混入源にしかならないため落とす。
    - ``require_badge=False`` … DB の ``images`` が当該レコードへ紐付けたパス。
      旧命名の部分一致へフォールバックして後方互換を保つ。
    """
    if badge and work_key:
        works_code = _load_works_code(work_key, creations_db_base)
        vocabulary = _load_badge_vocabulary(work_key)
        tokens = _badge_tokens_in_filename(path_text, works_code, vocabulary)
        if tokens:
            return badge in tokens
        if require_badge:
            return False

    if num_value is None:
        return False

    token = str(num_value).strip().lower()
    if not token:
        return False

    lower = path_text.replace("\\", "/").lower()
    if token.isdigit():
        # 前後が数字でない場所にだけマッチさせる。
        # 例: token="22" のとき "/corefolder/22/" はマッチ、 "/corefolder/222/" はマッチさせない。
        # 注: f-string でも raw 接頭辞 (rf"") があれば \d はリテラルの数字メタ文字として渡る。
        return bool(re.search(rf"(?<!\d){re.escape(token)}(?!\d)", lower))
    return token in lower


def _is_path_compatible_with_form(path_text: str, form: str) -> bool:
    lower = path_text.replace("\\", "/").lower()

    # 翻訳版 (`_lang_EN/` 等) は原語版と同一イラストのため参照枠を重複消費させない。
    if "/_lang_" in lower:
        return False

    # catalog (キャラデザ表) は 2026-08-29 より許可。作者直筆の設定画そのものであり、
    # 作風・識別要素の最も信頼できるアンカー (旧: 「作風誘導が強すぎる」として除外していたが、
    # 原典の作風へ誘導することこそが目的のため方針転換)。

    if form == "corefolder":
        # humanoid 単独作品や humanoid アートは corefolder への作風誘導が強いため除外。
        if "/arts/humanoids/" in lower:
            return False
        if "-humanoid" in lower or "_humanoid" in lower:
            return False
        # TailsUnit 参考画像 (attr/tailsUnit) は 2026-11-22 から corefolder にも部位図として渡す。
        # 2026-07-10 から「球体に枝分かれした尾を誘発する」懸念で外していたが、外すと尾を文だけで描き、
        # 333(トリニティア) の房状の尾が「scorpion」の語どおりの節と毒針の尾になった。
        # 部位図は全体図・構図の見本ではないと添付ラベルで断るので、尾の形と配色だけを写させる。
    elif form == "humanoid":
        # corefolder 単独画像や corefolder アートは humanoid への誘導が強いため除外。
        if "/corefolder/" in lower:
            return False
        if "/arts/corefolders/" in lower:
            return False
        if "-corefolder" in lower or "_corefolder" in lower:
            return False

    return True


def _collect_forced_local_images(
    record: dict[str, Any],
    form: str,
    creations_db_base: str,
) -> list[str]:
    work_key = str(record.get("work_key") or "#Works_NumberTales")
    work_dir = _extract_work_dir_from_key(work_key)
    images_root = Path(creations_db_base) / "data" / work_dir / "Images"
    if not images_root.exists() or not images_root.is_dir():
        return []

    num_value = (record.get("data") or {}).get("Num")
    badge = _extract_record_badge(record)
    allowed_suffixes = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
    found: list[str] = []

    for path in images_root.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in allowed_suffixes:
            continue

        text = str(path)
        if is_ai_excluded_image(text) or not _is_path_compatible_with_form(text, form):
            continue
        # DB の紐付けを介さない総当たり収集。バッジで同定できないパスは採らない
        # (旧命名前提の部分一致では `NTS-10-2` の接尾辞 `-2` を Num:2 が拾う等の混入が起きる)。
        if _looks_like_target_character(
            text,
            num_value,
            badge=badge,
            work_key=work_key,
            creations_db_base=creations_db_base,
            require_badge=True,
        ):
            _append_unique(found, text)

    return found


# 公開URL → ローカルパス変換に使用する URL prefix。
# `_creations-ai/creations-db/` 配下に同じ相対パスでファイルが存在することを期待する。
# 2026-06-09 (A4): work_common.reference_images.{form}_reference[] は URL のみで保存されている
# ことが多いため、URL を見つけたらローカルパスにも変換を試みて Gemini に実バイトで渡せるようにする。
_URL_TO_LOCAL_PREFIXES: tuple[str, ...] = (
    "https://database.numbertales-radiann.net/",
    "http://database.numbertales-radiann.net/",
)


def _try_resolve_url_to_local_path(url: str, creations_db_base: str) -> str | None:
    """公開URLが既知の prefix なら、`_creations-ai/creations-db/` 配下の同名ファイルパスを返す。

    対応する prefix に該当しない URL や、ローカルにファイルが存在しない場合は ``None``。
    """
    for prefix in _URL_TO_LOCAL_PREFIXES:
        if url.startswith(prefix):
            rel = url[len(prefix):].lstrip("/")
            if not rel:
                return None
            candidate = Path(creations_db_base) / rel
            try:
                if candidate.exists():
                    return str(candidate)
            except OSError:
                return None
            return None
    return None


def _collect_work_common_reference_images(
    record: dict[str, Any],
    form: str,
    creations_db_base: str,
) -> tuple[list[str], list[str]]:
    """`ai_hints.work_common.reference_images.{form}_reference[]` から URL とローカルを収集する。

    作品共通の設計図 (`Ref_Glossary/concept-figure/cnsp-fg_*CoreFolder.png` 等) を想定する。
    キャラクター番号フィルタは通さない (作品共通リソースのため)。
    ローカル相対パスは ``_creations-ai/creations-db/`` 配下と仮定して絶対化する。
    2026-06-09 (A4): URL しか格納されていない場合でも、対応するローカルファイルが
    ``_creations-ai/creations-db/`` 配下に存在すれば ``locals_`` にも追加する。
    """
    hints = record.get("ai_hints") or {}
    work_common = hints.get("work_common") or {}
    ref_block = work_common.get("reference_images") or {}
    key = f"{form}_reference"
    raw = ref_block.get(key) or []
    if not isinstance(raw, list):
        return ([], [])

    urls: list[str] = []
    locals_: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            continue
        text = item.strip()
        if not text or not _usable_reference(text) or _flagged_by_record(record, text):
            continue
        if text.startswith(("http://", "https://")):
            if not _is_path_compatible_with_form(text, form):
                continue
            _append_unique(urls, text)
            # 同名のローカルファイルを併設できる場合はローカル添付対象にも追加する。
            local_candidate = _try_resolve_url_to_local_path(text, creations_db_base)
            if local_candidate and _is_path_compatible_with_form(local_candidate, form):
                _append_unique(locals_, local_candidate)
        else:
            path = str(Path(creations_db_base) / text)
            if _is_path_compatible_with_form(path, form):
                _append_unique(locals_, path)
    return (urls, locals_)


def _collect_preferred_reference_paths(
    record: dict[str, Any],
    form: str,
    creations_db_base: str,
) -> frozenset[str]:
    """``preferred_reference_images`` (上流が宣言する代表参照画像) を絶対パス集合で返す。

    2026-09-07 (CreationsAI#1 / GeneratorsAI#20 依頼3): レコードに追加された
    ローカル相対パスのまとめ。``common`` と当該形態の分だけを採り、``_sort_paths_for_form``
    の同種別内タイブレークに使う (種別順そのものは動かさない)。
    """
    block = record.get("preferred_reference_images")
    if not isinstance(block, dict):
        return frozenset()
    groups = [block.get("common"), (block.get("forms") or {}).get(form)]
    return frozenset(
        str(Path(creations_db_base) / rel)
        for group in groups
        if isinstance(group, dict)
        for rel in group.values()
        if isinstance(rel, str) and rel
    )


def _state_reference_images(
    record: dict[str, Any], creations_db_base: str, allow: Callable[[str], bool],
) -> tuple[list[str], list[str]]:
    """名前で選んだ状態に上流の AIHints が置いた参照画像（``forms.<状態>.reference_images``）を (URL, ローカル) で返す。

    他作品は形態を ``humanoid`` として読むので、状態の枠（獣爾騎兵の ``beasted`` など）はここでしか読まれない。
    巳刻カミツの獣化は、この画像にしか描かれていない。
    """
    state = (record.get("_selection") or {}).get("state")
    hint = ((record.get("ai_hints") or {}).get("forms") or {}).get(state) if state else None
    urls, paths = [], []
    for url in ((hint or {}).get("reference_images") or {}).values() if isinstance(hint, dict) else []:
        if not isinstance(url, str) or "/data/" not in url:
            continue
        # URL は URL のまま判定して残す。DB 画像を手元に置かず公開 URL で読む環境では、ローカルのファイルが
        # 無くても観察（_observe）の URL フォールバックで状態別の画像を使える（PR #45 のレビュー）。
        if allow(url):
            urls.append(url)
        path = str(Path(creations_db_base) / ("data/" + url.split("/data/", 1)[1]))
        if Path(path).is_file() and allow(path):
            paths.append(path)
    return urls, paths


def collect_reference_images(
    record: dict[str, Any],
    form: str = "corefolder",
    creations_db_base: str | None = None,
    max_images: int = 6,
) -> dict[str, list[str]]:
    """レコードから参照画像 URL とローカルパスを集約して返す。

    フィルタ方針：
      - 該当キャラクター本人の画像のみ (他キャラクターの装備・顔が混入しないよう ``_looks_like_target_character``)
      - 形態互換性 (``_is_path_compatible_with_form``)
      - カテゴリ优先順 (``_sort_paths_for_form``)
    """
    # 2026-08-29: 既定を cwd 非依存に。相対パス既定のままリポジトリルート外から起動すると
    # 参照画像が無言で全消しになるバグの修正 (_project_root ベースで解決)。
    if not creations_db_base:
        creations_db_base = str(_creations_db_repo_root())
    num_value = (record.get("data") or {}).get("Num")
    badge = _extract_record_badge(record)
    work_key = str(record.get("work_key") or "#Works_NumberTales")
    # 状態を名前で選んだときは、別の状態だけを描いた画像を、共通の枠に入っていても渡さない（ShapeChangerAI #33 と
    # 同じ規則。巳刻カミツの獣化に通常絵が混ざった）。状態の印（form）が無い画像は共通の資料なので残す。
    state = (record.get("_selection") or {}).get("state")
    other_state = {str(entry.get("path")) for entries in (record.get("images") or {}).values()
                   if isinstance(entries, list) for entry in entries
                   if isinstance(entry, dict) and entry.get("form") not in (None, state, *_PIPELINE_FORMS)
                   } if state else set()

    def _allow_path(path: str) -> bool:
        if (not _usable_reference(path) or _flagged_by_record(record, path)
                or not _is_path_compatible_with_form(path, form)):
            return False
        if other_state and any(path.replace("\\", "/").endswith(rel) for rel in other_state):
            return False
        # 該当キャラクターのバッジ (旧命名では番号) を含まないパスは
        # 他キャラクターの装備・顔が混入するため捨てる。
        if num_value is not None and not _looks_like_target_character(
            path,
            num_value,
            badge=badge,
            work_key=work_key,
            creations_db_base=creations_db_base,
        ):
            return False
        return True

    hints = record.get("ai_hints") or {}
    common = hints.get("common") or {}
    form_data = (hints.get("forms") or {}).get(form) or {}
    url_values: list[str] = []

    for value in (form_data.get("reference_images") or {}).values():
        if isinstance(value, str) and _allow_path(value):
            _append_unique(url_values, value)
    for value in (common.get("reference_images") or {}).values():
        if isinstance(value, str) and _allow_path(value):
            _append_unique(url_values, value)

    local_values: list[str] = []
    local_candidates: list[str] = []
    images_struct = record.get("images") or {}
    if isinstance(images_struct, dict):
        _new_fmt_keys = {"concept", "arts", "design_alt", "concept_alt", "corefolder", "humanoid", "tails_unit", "catalog"}
        if _new_fmt_keys & images_struct.keys():
            # 新形式: concept / concept_alt / corefolder / humanoid / tails_unit は文字列パスの配列
            # tails_unit (2026-07-10 addon-ai-tag 追加): TailsUnit[*].TailsUnit_PNGName 由来の
            # 尾構造参考画像。_is_path_compatible_with_form が corefolder では除外する。
            # 2026-11-26 (CreationsDB#75): 上流は Images_Appearance を images.* の全カテゴリへ投影する
            # ようになり、対応表にある画像は文字列から {path, form, ..., characters} へ広がる。
            # 種別ごとの形式を固定せず path を取り出し、参考用 (reference_only) は除く。
            for key in ("concept", "concept_alt", "corefolder", "humanoid", "tails_unit", "catalog"):
                for item in (images_struct.get(key) or []):
                    if isinstance(item, dict):
                        item = None if item.get("reference_only") else item.get("path")
                    if isinstance(item, str) and item:
                        path = str(Path(creations_db_base) / item)
                        if _allow_path(path):
                            _append_unique(local_candidates, path)
            # arts / design_alt は {path, form, characters:[id...]} オブジェクトの配列
            for key in ("arts", "design_alt"):
                for entry in (images_struct.get(key) or []):
                    if not isinstance(entry, dict):
                        continue
                    rel = entry.get("path")
                    if not isinstance(rel, str) or not rel:
                        continue
                    path = str(Path(creations_db_base) / rel)
                    # 人物は下の characters で判定するので _allow_path は通さない。AI 生成 (項目か索引の印)
                    # と権利上外す画像だけは、順位付け・枚数制限の前にここで落とす (GeneratorsAI #77 のレビュー)。
                    if is_ai_generated_image(entry) or not _usable_reference(path) or _flagged_by_record(record, path):
                        continue
                    if not _is_path_compatible_with_form(path, form):
                        continue
                    chars = entry.get("characters")
                    # 2026-11-26 (CreationsDB#63): 上流が reference_only (参考用・外見設定外) の行にも
                    # characters を明示するようになった。参考用の集合絵 (ハロウィン等) が写る全員の参照へ
                    # 混ざらないよう、参考用の行は characters に含まれることに加えてファイル名の判定も通す。
                    if (chars is not None and num_value is not None and entry.get("reference_only")
                            and not _looks_like_target_character(
                                path, num_value, badge=badge, work_key=work_key,
                                creations_db_base=creations_db_base)):
                        continue
                    if chars is not None:
                        if num_value is None:
                            continue
                        char_ids: set[object] = set()
                        for _c in chars:
                            if isinstance(_c, (int, float)):
                                char_ids.add(int(_c))
                            elif isinstance(_c, str) and _c.isdigit():
                                char_ids.add(int(_c))
                            elif isinstance(_c, str) and _c.strip():
                                char_ids.add(_c.strip())
                        try:
                            if int(num_value) not in char_ids:
                                continue
                        except (TypeError, ValueError):
                            if str(num_value) not in char_ids:
                                continue
                    elif not _looks_like_target_character(
                        path,
                        num_value,
                        badge=badge,
                        work_key=work_key,
                        creations_db_base=creations_db_base,
                    ):
                        continue
                    _append_unique(local_candidates, path)
        else:
            # 旧形式: DB_Primary / DB_SemiPrimary / DB_Secondary / DB_SelfSecondary
            for db_name in ("DB_Primary", "DB_SemiPrimary", "DB_Secondary", "DB_SelfSecondary"):
                entries = images_struct.get(db_name) or []
                if isinstance(entries, str):
                    entries = [entries]
                if not isinstance(entries, list):
                    continue
                for rel in entries:
                    if not isinstance(rel, str):
                        continue
                    path = str(Path(creations_db_base) / rel)
                    if not _allow_path(path):
                        continue
                    _append_unique(local_candidates, path)

    for forced_path in _collect_forced_local_images(record, form, creations_db_base):
        if _allow_path(forced_path):
            _append_unique(local_candidates, forced_path)

    preferred = _collect_preferred_reference_paths(record, form, creations_db_base)
    detail_paths = [p for p in _collect_appearance_detail_images(record, form, creations_db_base)
                    if _allow_path(p)]
    # 部位図は AppearanceDetail の形態宣言で選ぶ。総当たり由来の他形態の部位図は除外。
    local_candidates = [p for p in local_candidates
                        if not is_detail_reference(p) or _image_category(p) == "tails_unit"]
    if form == "corefolder":
        # コアフォルダは全体図を corefolder 系に絞る (_apply_form_reference_focus) ので、尾の部位図は
        # 部位図の枠で渡す。全体図の枠は減らない (2026-11-22)。
        for p in local_candidates:
            if _image_category(p) == "tails_unit":
                _append_unique(detail_paths, p)

    ranked_candidates = _sort_paths_for_form(local_candidates, form, preferred)
    for path in ranked_candidates:
        _append_unique(local_values, path)

    url_values = _apply_form_reference_focus(url_values, form)
    local_values = _apply_form_reference_focus(local_values, form)
    url_values = _sort_paths_for_form(url_values, form)
    local_values = _sort_paths_for_form(local_values, form, preferred)

    # work_common (作品共通の設計図画像) を末尾に追加。
    # キャラ固有性が低いため最優先にはせず、キャラ固有参照の後に並べる。
    wc_urls, wc_locals = _collect_work_common_reference_images(
        record, form, creations_db_base
    )
    for wc_url in wc_urls:
        _append_unique(url_values, wc_url)
    for wc_local in wc_locals:
        _append_unique(local_values, wc_local)

    # corefolder カテゴリ (corefolder_PNGPath[] 由来の正規コアフォルダ絵) は最大 2 枚まで。
    # ※「絵文字スタンプ」ではない (2026-08-29 CreationsDB#28 で分類訂正)。
    # 2026-09-07 (GeneratorsAI#20): 判定を `emstk_` 接頭辞から上流 `category` へ移した。
    # 低解像度は上流の原寸化 (長辺中央値 477px → 1554px・全 196 枚が 1024px 以上) で解消済みなので、
    # キャップの根拠は「解像度の低い絵に枠を食われる」から「同一種別で ref_limit を埋め切らない
    # (catalog のキャラデザ表や arts の完成イラストを必ず 1 枚は残す)」へ変わっている。
    _core_seen = 0
    _capped: list[str] = []
    for p in local_values:
        if _image_category(p) == "corefolder":
            _core_seen += 1
            if _core_seen > 2:
                continue
        _capped.append(p)
    local_values = _capped

    # 作者指名アンカー (原点画像 / 原典 VRM レンダー) を最優先参照に注入する。
    # 環境変数の指名が無ければ、キャラシートのサムネ画像から自動で原点を選ぶ。
    pinned = _collect_pinned_refs(num_value, form) or _pick_origin_ref(
        local_values, work_key, creations_db_base
    )
    if pinned:
        local_values = pinned + [p for p in local_values if p not in pinned]
    # 名前で選んだ状態の姿を描いた画像を先頭へ。原点画像はふつう通常の姿なので、それより前に置く。
    state_urls, state_paths = _state_reference_images(record, creations_db_base, _allow_path)
    if state_paths:
        local_values = state_paths + [p for p in local_values if p not in state_paths]
    url_values = state_urls + [u for u in url_values if u not in state_urls]

    # 原点画像の直後へ部位図を確保。max_images は全体図だけに適用し、部位図で全体図を押し出さない
    # (送信側 gemini/openai は部位図の枚数ぶん添付枠を広げる)。
    anchor_count = len(pinned) or min(1, len(local_values))
    body_locals = [p for p in local_values if p not in detail_paths][:max_images]
    local_values = body_locals[:anchor_count] + detail_paths + body_locals[anchor_count:]
    detail_urls = ["https://database.numbertales-radiann.net/"
                   + Path(p).relative_to(Path(creations_db_base)).as_posix() for p in detail_paths]
    body_urls = [u for u in url_values if u not in detail_urls][:max_images]
    url_values = body_urls[:1] + detail_urls + body_urls[1:]

    return {
        "urls": url_values,
        "local_paths": local_values,
    }


# 「この 1 枚が原点」という作者指名のアンカー参照。カテゴリ順ソートの外側で
# 参照リスト先頭へ差し込むため、ref_limit の枠から押し出されない。
#   - NT_ORIGIN_REFS_DIR  : 原点画像 origin_<form><num>.<ext> (2026-08-30 新設)
#   - NT_VRM_STYLE_REFS_DIR: 原典 VRM サムネ vrm_<form><num>.<ext> (2026-08-29)
# 環境変数が未設定・ディレクトリ不在・該当ファイル無しならいずれも黙って無効 = 従来挙動。
_PINNED_REF_SOURCES: tuple[tuple[str, str], ...] = (
    ("NT_ORIGIN_REFS_DIR", "origin_{form}{num}.*"),
    ("NT_VRM_STYLE_REFS_DIR", "vrm_{form}{num}.*"),
)
_PINNED_REF_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


@lru_cache(maxsize=8)
def _sheet_thumbnail_order(work_key: str, creations_db_base: str) -> tuple[str, ...]:
    """キャラシートのサムネ選択順 = ``db_type.json`` の Images 宣言順 (カテゴリ名)。

    サイト側 (``pages/characters.js`` の ``resolveImageFromFields``) は
    typedef の宣言順で最初に値を持つ画像フィールドを代表サムネに使う。同じ順序を
    こちらでも読み、「シートで顔として出ている 1 枚」を原点画像の第一候補にする。
    ``concept_PNGName`` → ``concept`` のように接尾辞を落とし、``_normalize_category_name``
    で表記を揃えると ``_image_category`` の返り値 (上流 image-index の ``category``) と一致する。
    """
    path = (
        Path(creations_db_base)
        / "data"
        / _extract_work_dir_from_key(work_key)
        / "DataBases"
        / "db_type.json"
    )
    try:
        def_types = json.loads(path.read_text(encoding="utf-8")).get("$DefType") or []
    except (OSError, ValueError) as err:  # 欠損・壊れ JSON は「順序不明」に倒す
        print(f"[WARN] db_type.json を読めないためサムネ順を使いません: {path} ({err})")
        return ()
    for entry in def_types:
        if not isinstance(entry, dict) or entry.get("hashTag") != "Images":
            continue
        subs = entry.get("$type")
        if not isinstance(subs, list):
            continue
        return tuple(
            _normalize_category_name(str(sub.get("hashTag", "")).rsplit("_", 1)[0].lower())
            for sub in subs
            if isinstance(sub, dict) and sub.get("hashTag")
        )
    return ()


@lru_cache(maxsize=256)
def _has_alpha(path: str) -> bool:
    """透過情報を持つ画像かどうか (ヘッダのみ参照。復号はしない)。"""
    try:
        from PIL import Image

        with Image.open(path) as im:
            return bool(im.has_transparency_data)
    except Exception:  # noqa: BLE001 — 壊れ画像・PIL 未導入は「透過なし」扱い
        return False


def _pick_origin_ref(
    paths: list[str], work_key: str, creations_db_base: str
) -> list[str]:
    """原点画像を 1 枚選んで返す (見つからなければ空リスト)。

    優先順は ① キャラシートのサムネ順 ② 透過画像 ③ 元の並び。
    ``paths`` は形態適合・本人判定を通過済みの候補なので、ここでは順位付けだけ行う。
    """
    if not paths:
        return []
    order = _sheet_thumbnail_order(work_key, creations_db_base)

    def rank(item: tuple[int, str]) -> tuple[int, bool, int]:
        index, path = item
        category = _image_category(path)
        thumb_rank = order.index(category) if category in order else len(order)
        return (thumb_rank, not _has_alpha(path), index)

    return [min(enumerate(paths), key=rank)[1]]


def _collect_pinned_refs(num_value: Any, form: str) -> list[str]:
    """作者指名の最優先参照を、ソースごとに最大 1 枚ずつ集めて返す。"""
    if num_value is None:
        return []
    try:
        token = str(int(num_value))
    except (TypeError, ValueError):
        token = str(num_value).strip()
    if not token:
        return []

    found: list[str] = []
    for env_name, pattern in _PINNED_REF_SOURCES:
        root = os.environ.get(env_name)
        if not root or not Path(root).is_dir():
            continue
        matches = sorted(
            path
            for path in Path(root).rglob(pattern.format(form=form, num=token))
            if path.is_file() and path.suffix.lower() in _PINNED_REF_SUFFIXES
        )
        if matches:
            _append_unique(found, str(matches[0]))
    return found


def collect_record_capabilities(
    record: dict[str, Any],
    form: str = "corefolder",
    creations_db_base: str | None = None,
) -> dict[str, Any]:
    """レコードが備える AI ヒント・DB 画像の充実度を辞書化する。

    生成実行ログ (``run_meta.json``) に同梱して、後から
    「どのキャラクターがどの程度サポートされていたか」を確認しやすくする。

    返却例::

        {
            "has_ai_hints": True,
            "has_common_hints": True,
            "form_hints_available": ["corefolder", "humanoid"],
            "current_form_hints_present": True,
            "outfit_features_count": 3,
            "outfit_features_after_filter": 0,
            "reference_url_count": 1,
            "reference_local_count": 3,
            "db_image_present": {
                "corefolder": True,
                "humanoid": True,
                "current_form": True
            },
            "manifest_ai_training_allowed": True,
        }
    """
    hints = record.get("ai_hints") or {}
    common = hints.get("common") or {}
    forms = hints.get("forms") or {}
    form_data = forms.get(form) or {}

    outfit_raw = list(form_data.get("outfit_features", []) or [])
    if form == "corefolder":
        outfit_filtered = _filter_corefolder_outfit_features(list(outfit_raw))
    else:
        outfit_filtered = list(outfit_raw)

    references = collect_reference_images(
        record, form=form, creations_db_base=creations_db_base
    )

    # 各形態でローカル参照画像が拾えるかを「DBにその形態の画像が存在するか」の代理指標として記録する。
    # record["images"] が空のレコードでも、ai_hints と DB ファイル走査の結果から検出できる。
    db_image_presence: dict[str, bool] = {}
    for target_form in ("corefolder", "humanoid"):
        if target_form == form:
            db_image_presence[target_form] = bool(references["local_paths"])
            continue
        other_refs = collect_reference_images(
            record, form=target_form, creations_db_base=creations_db_base
        )
        db_image_presence[target_form] = bool(other_refs["local_paths"])
    db_image_presence["current_form"] = db_image_presence.get(form, False)

    return {
        "has_ai_hints": bool(hints),
        # 2026-09-07 (GeneratorsAI#20): AIHints の出所。"source" = 上流整備 /
        # "derived" = データセット側の最小 scaffold / None = 不明。作画品質のばらつきを
        # run_meta.json から切り分けるための指標。
        "ai_hints_source": record.get("ai_hints_source"),
        "has_common_hints": bool(common),
        # 2026-08-02: 参照画像の同定に使ったインデックスバッジ。新命名の追従漏れを
        # run_meta.json から追えるようにする (例: Num:"2-alt" → "2B")。
        "character_badge": _extract_record_badge(record),
        "form_hints_available": sorted(
            [name for name, value in forms.items() if value]
        ),
        "current_form_hints_present": bool(form_data),
        "outfit_features_count": len(outfit_raw),
        "outfit_features_after_filter": len(outfit_filtered),
        "reference_url_count": len(references["urls"]),
        "reference_local_count": len(references["local_paths"]),
        "db_image_present": db_image_presence,
        "has_tails_unit": bool(record.get("has_tails_unit")),
        "manifest_ai_training_allowed": bool(
            (record.get("ai_training") or {}).get("allowed", True)
        ),
    }


# ── AI 学習/生成オプトアウト判定（軸判別 fail-closed）─────────────────────────
# 判定の正典は上流 _creations-ai/scripts/lib/policy.js。ここでは policy.js がビルド時に
# manifest レコードへ畳み込んだ ai_training.{allowed, reason} を「読むだけ」で、
# 権利軸 (AI_Optout / DB_Hidden / Works_Hidden / isPrivate 等) と
# 充填軸 (AI_Unready / Progress) を判別する。policy を src で再実装しない。
#
# 充填軸の理由文だけが持つ一意マーカー。policy.js の aiTrainingDisallowedProgressUnready()
# が生成する文言 "...This is NOT a rights-based opt-out: rights are expressed only by AI_Optout."
# に対応する。この文字列を含まない allowed=false は保守的に「権利軸」(hard) として扱う。
_AI_TRAINING_FILL_AXIS_MARKER = "NOT a rights-based opt-out"


def _ai_optout_enforced() -> bool:
    """AI オプトアウト・ゲートを有効にするか。既定 ON（デバッグ用 kill スイッチ）。

    環境変数 ``AI_OPTOUT_ENFORCE`` に偽値 (0/false/no/off) を設定した時のみ無効化する。
    """
    raw = os.environ.get("AI_OPTOUT_ENFORCE", "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def ai_training_allowed(record: dict[str, Any] | None) -> bool:
    """レコードの ``ai_training.allowed`` を読む。欠落時は既定 True (fail-open)。

    判定値は上流 policy.js がビルド時に manifest へ畳み込んだもの。src では再計算しない。
    """
    if not record:
        return True
    return bool((record.get("ai_training") or {}).get("allowed", True))


def ai_training_axis(record: dict[str, Any] | None) -> str:
    """``ai_training`` が表す軸を判別して返す: ``"allowed"`` / ``"fill"`` / ``"rights"``。

    - allowed=True                    → ``"allowed"``
    - allowed=False かつ 充填軸マーカー → ``"fill"``   (AI_Unready/Progress。制作途中で内容が無いだけ)
    - allowed=False かつ それ以外       → ``"rights"`` (権利軸オプトアウト。**未知理由も保守的にこちら**)

    充填軸マーカーは上流 policy.js ``aiTrainingDisallowedProgressUnready()`` の理由文に一意。
    未知の理由文は fail-safe に ``"rights"`` (hard) 側へ倒す。
    """
    if ai_training_allowed(record):
        return "allowed"
    reason = str(((record or {}).get("ai_training") or {}).get("reason", ""))
    if _AI_TRAINING_FILL_AXIS_MARKER in reason:
        return "fill"
    return "rights"


def generation_permitted(
    record: dict[str, Any] | None,
    *,
    usage: str = "image",
) -> tuple[str, str]:
    """用途別に生成可否を判定して ``(decision, reason)`` を返す。

    decision:
      - ``"allow"``  … そのまま生成してよい
      - ``"warn"``   … 生成は許可するが警告を残す（充填軸: 制作途中）
      - ``"refuse"`` … 生成しない（権利軸オプトアウト）

    用途別ゲート原則 (``usage``):
      - ``"image"``    明示許可のみ通す。権利軸・充填軸・判定値の欠落は refuse
      - ``"text"``     権利軸=refuse / 充填軸=warn+allow（慎重）
      - ``"roleplay"`` 権利軸=refuse / 充填軸=refuse（最厳格。生成済みロールプレイ本文の漏洩防止）

    画像を作る ``"image"`` は画像を外部の API へ送るので、``ai_training.allowed`` が true と明示された
    レコードだけを通す（欠落と充填軸も refuse。``AI_OPTOUT_ENFORCE`` では切れない）。

    ``AI_OPTOUT_ENFORCE=0`` のときは ``"text"`` / ``"roleplay"`` を ``("allow", ...)`` にする。
    ai_training を読むだけで policy 再実装しない。
    """
    if usage == "image":
        training = (record or {}).get("ai_training") or {}
        reason = str(training.get("reason", "")) or "ai_training.allowed が true ではありません"
        if training.get("allowed") is True:
            return "allow", "ai_training.allowed=true"
        return "refuse", reason
    if not _ai_optout_enforced():
        return "allow", "ai-optout-enforcement-disabled"

    axis = ai_training_axis(record)
    reason = str(((record or {}).get("ai_training") or {}).get("reason", "")) or axis
    if axis == "allowed":
        return "allow", "ai_training.allowed=true"
    if axis == "rights":
        return "refuse", reason
    # axis == "fill": 充填軸（制作途中）。テキストは警告のみ、ロールプレイは最厳格に refuse。
    if usage == "roleplay":
        return "refuse", reason
    return "warn", reason


def apply_generation_gate(
    record: dict[str, Any] | None,
    *,
    usage: str = "image",
    num: int | str | None = None,
    printer: Callable[[str], None] | None = None,
) -> tuple[bool, dict[str, Any]]:
    """生成入口共通のオプトアウト・ゲート。``(proceed, gate_meta)`` を返す。

    - ``proceed=False`` … 権利軸オプトアウト等で生成を止めるべき（呼び出し側で skip/return）。
    - ``gate_meta`` … ``run_meta.json`` へ相乗りさせる記録（enforce/usage/axis/allowed/reason/decision/skipped）。
      本文や機微情報は載せない（理由文のみ）。
    - ``printer`` が与えられれば warn / refuse 時に 1 行メッセージを出力する。

    各入口はこれを ``find_character()`` 直後に呼び、``proceed`` で分岐して ``gate_meta`` を
    run_meta へ載せるだけでよい。判定は WS2 の ``generation_permitted`` に委譲（policy 再実装なし）。
    """
    decision, reason = generation_permitted(record, usage=usage)
    axis = ai_training_axis(record)
    if usage == "image" and decision == "refuse" and axis == "allowed":
        axis = "unknown"
    gate_meta = {
        "enforce": usage == "image" or _ai_optout_enforced(),
        "usage": usage,
        "axis": axis,
        "allowed": decision == "allow" if usage == "image" else axis == "allowed",
        "reason": reason,
        "decision": decision,
        "skipped": decision == "refuse",
    }
    label = f"num={num} " if num is not None else ""
    if decision == "refuse":
        if printer:
            printer(f"[ai-optout] {label}生成をスキップ（AI 利用の許可がありません）: {reason}")
        return False, gate_meta
    if decision == "warn" and printer:
        printer(f"[ai-optout] {label}充填軸（制作途中）につき警告のうえ続行: {reason}")
    return True, gate_meta


def extract_char_name(record_or_data: dict, fallback: str = "Unknown") -> str:
    """キャラクターレコードから表示用名称を取得する。

    Name_JP に改行区切りで複数名称が格納されている場合は先頭行のみを使う。
    プロンプト等への埋め込みに使用する。
    """
    data = record_or_data.get("data", record_or_data)
    raw = data.get("Name_JP") or data.get("Name") or ""
    name = raw.split("\n")[0].strip()
    if not name:
        num = data.get("Num")
        if num is not None:
            return f"#{num:03d}" if isinstance(num, int) else f"#{num}"
        return fallback
    return name


def load_manifest(manifest_path: str | None = None) -> list[dict[str, Any]]:
    """manifest.jsonl を読み込んでキャラクターレコードのリストを返す。

    生成用途では manifest.jsonl（全レコード）を使用する。レコード列挙は
    has_ai_hints で絞り、権利軸オプトアウト（``ai_training.allowed`` が権利軸で
    False）は各生成入口の :func:`apply_generation_gate` が fail-closed に弾く。
    充填軸（``AI_Unready``）は画像/テキストでは警告のみで生成継続。判定の正典は
    上流 policy.js（src では再実装しない）。manifest-training.jsonl は学習許可済み
    サブセット。パスは環境変数 MANIFEST_PATH で上書き可能。
    """
    path = (
        manifest_path
        or os.environ.get("MANIFEST_PATH")
        or str(_project_root() / "_creations-ai" / "ai-dataset" / "manifest.jsonl")
    )
    records: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            records.append(_strip_ai_excluded(json.loads(line), line))
    return records


def get_characters(manifest_path: str | None = None) -> list[dict[str, Any]]:
    """キャラクターレコードを返す（画像生成の列挙用）。

    2026-08-29 (CreationsAI#1 検証を受けた変更): ``has_ai_hints`` での絞り込みをやめ、
    References 参照レコード (種族・地域・派閥等。``db_source`` が ``data/References/``)
    を「キャラクターではない」として型で除外する方式へ変更。
    旧実装は has_ai_hints が References を偶然除外する一方、AIHints 未収録の
    SemiPrimary / SelfSecondary キャラ (3x11 等 17 件) までローカル列挙から漏らし、
    実 API フォールバック頼み (オフラインで解決不可) にしていた。
    ai_hints の有無は各消費側が ``record.get("ai_hints") or {}`` で吸収する。

    加えて ``ai_training.allowed === true`` のレコードのみ列挙する (§3.2 の「参照起点は
    許可済みデータ」原則)。旧 has_ai_hints フィルタはこれを偶然満たしていたが、単純に
    外すとフル manifest のオプトアウト対象キャラ (名前等) が列挙・名前辞書へ漏れるため、
    明示的な許可フィルタに置き換える。生成時の拒否は従来どおり各生成入口の
    :func:`apply_generation_gate` も担う (二重防御)。
    """
    return [
        r for r in load_manifest(manifest_path)
        if r.get("_type") == "character"
        and ai_training_allowed(r)
        and not str(r.get("db_source") or "").replace("\\", "/").startswith("data/References/")
    ]


def _num_matches(stored_num: Any, target: int | str) -> bool:
    """DB の Num フィールドと検索対象を型を跨いで比較する。
    int 57 は DB Num 57 (int) / "57" (str) / 57.0 (float) にマッチ。
    str "2-alt" は DB Num "2-alt" (str) にのみマッチ。
    文字列の Num は表記が同じときだけ一致させる: "0" (零 零) / "00" (零 百) / "000" (チトセ) は別のキャラクター。
    """
    if stored_num is None:
        return False
    if isinstance(target, int):
        if isinstance(stored_num, str):
            return stored_num.strip() == str(target)
        try:
            return int(stored_num) == target
        except (ValueError, TypeError):
            return False
    return str(stored_num) == str(target)


def resolve_badge(
    value: Any, work_key: str = "#Works_NumberTales", manifest_path: str | None = None
) -> int | str:
    """CLI / MCP の --badge 値をレコードの Num へ解決する (argparse の type= にも使える)。

    57 / "57" → 57、"2B" (DB の Num_Badge) → "2-alt"、"67B" → "67-old"。
    バッジは文字列の完全一致で引く (ShapeChangerAI の find_character と同じ)。"0" → "0" (零 零)、
    "00" → "00" (零 百)、"000" → "000" (チトセ) で、数値の 0 にまとめない。
    バッジに一致しない値 ("2-alt" や名前) はそのまま返し、従来の Num 照合に委ねる。
    `manifest_path` 指定時は find_character() と同じレコード集合から解決する。
    """
    if isinstance(value, int):
        return value
    text = str(value).strip()
    try:
        records = load_manifest(manifest_path)
    except (OSError, json.JSONDecodeError):
        return int(text) if text.isdigit() else text
    chars = [r for r in records
             if r.get("_type") == "character" and r.get("work_key") == work_key
             and not str(r.get("db_source") or "").replace("\\", "/").startswith("data/References/")]
    hits = [r for r in chars
            if str((r.get("data") or {}).get("Num_Badge") or "").lower() == text.lower()]
    if hits:
        return (hits[0].get("data") or {}).get("Num", text)
    if text.isdigit():      # バッジに無い数字 ("057" や manifest に無い番号) は、従来どおり数値として照合する
        return int(text)
    # Num を持たない作品はバッジ ("EZ1") か作品内の識別子 ("mouse") で指し、識別子 ("Mouse") へ揃える。
    return next((record_num(r, manifest_path) for r in chars
                 if (r.get("data") or {}).get("Num") is None
                 and text.lower() in (record_badge(r).lower(), _identity_label(r).lower())), text)


def _identity_label(record: dict[str, Any]) -> str:
    """作品内でレコードを指す識別子 (獣爾騎兵は獣名 "Mouse"、豹変系女子は方位 "ENE")。"""
    index = (record.get("record_identity") or {}).get("index") or {}
    return next((str(v) for v in index.values() if v not in (None, "")), "")


def record_num(record: dict[str, Any], manifest_path: str | None = None) -> Any:
    """レコードを指す値。NumberTales は `Num`、`Num` を持たない作品は作品内の識別子。

    識別子が同じ作品の別 DB と重なる場合 (豹変系女子 #DB_Regioministrators の "W" と
    #DB_Primary の "W") は、後ろの DB のレコードをバッジ ("AW") で指す。
    インデックスが複数キーで先頭の値だけでは一意にならない作品 (アンオースドロジカ #DB_PrimaryMobs の
    `Logic.LogicSeries` "74x" と `Logic.Num` 181) も、先頭以外のレコードはバッジ ("74x181") で指す。
    """
    num = (record.get("data") or {}).get("Num")
    if num is not None:
        return num
    label = _identity_label(record)
    try:
        records = load_manifest(manifest_path)
    except (OSError, json.JSONDecodeError):
        return label
    first = next((r for r in records
                  if r.get("_type") == "character" and r.get("work_key") == record.get("work_key")
                  and (r.get("data") or {}).get("Num") is None and _identity_label(r) == label
                  and not str(r.get("db_source") or "").replace("\\", "/").startswith("data/References/")),
                 record)
    same = (first is record or (first.get("db_key") == record.get("db_key")
                                and first.get("record_identity") == record.get("record_identity")))
    return label if same else record_badge(record)


def normalize_form(form: str, work_key: str = "#Works_NumberTales") -> str:
    """コアフォルダ形態は NumberTales 固有。他作品のキャラクターは人型 (humanoid) として扱う。"""
    return form if work_key == "#Works_NumberTales" else "humanoid"


def _is_numbertales(record: dict[str, Any]) -> bool:
    """コアフォルダ形態・私服の区別・AIHints 必須など、NumberTales 固有の指定を出すレコードか。"""
    return (record.get("work_key") or "#Works_NumberTales") == "#Works_NumberTales"


def work_title(record: dict[str, Any], lang: str = "ja") -> str:
    """プロンプトに書く作品名 (manifest の先頭行)。無ければ NumberTales の表記。"""
    fallback = "ナンバーテールズ" if lang == "ja" else "NumberTales"
    return str(record.get(f"work_title_{lang}") or fallback).split("\n")[0].strip()


# コアフォルダ形態と「私服寄り」の区別は NumberTales 固有。他作品は設定画どおりの人型を描く。
_OTHER_WORK_FORM_LOCK = (
    "- 腕は 2 本、手は 2 つで固定し、余分な腕を描かないこと\n"
    "- 衣装と付属物は [DB部位別仕様] と参照画像のとおりに描くこと"
)

# 人型を前提にした既定。種族プロファイル (`race_profiles`) を持つ作品・種族はそちらで置き換える。
_HUMANOID_BODY_NEGATIVES = ("extra arms", "extra hands", "more than two arms")
_HUMANOID_PRESERVED_TRAITS = {"ja": "耳、尾の種類と本数、髪、瞳、番号や紋章",
                              "en": "ear type, tail count, hair color, eye color"}


def race_profile(record: dict) -> dict[str, Any]:
    """作品別 `Works_*.json` の `race_profiles.<RaceType>`。人型とは限らない種族の描き方を決める。

    アンオースドロジカのオートマトンのように、腕の本数や耳・尾・髪・瞳を前提にできない種族に使う。
    NumberTales と、宣言の無い作品・種族では空辞書を返し、従来の人型の規則のままにする。
    """
    if _is_numbertales(record):
        return {}
    # RaceType は単一候補の {"value": ...} / [{"value": ...}] でも書ける（#DictIndex_withAbout[]）。
    # 候補が複数で場面から決まらないときは LLM を呼ばず、宣言なしと同じ扱いにする（GeneratorsAI #77 のレビュー）
    value = _resolve_ambiguous_field(record, "RaceType", resolve_llm=False).get("value")
    race = str(value if value is not None else "").strip()
    profiles = _load_form_common_dataset(str(record.get("work_key") or "")).get("race_profiles") or {}
    profile = profiles.get(race) if race and isinstance(profiles, dict) else None
    return profile if isinstance(profile, dict) else {}


def other_work_form_lock(record: dict) -> str:
    """NumberTales 以外の [形態固定ルール]。種族プロファイルの `form_lock` があればそれを使う。"""
    lines = [str(x).strip() for x in race_profile(record).get("form_lock") or [] if str(x).strip()]
    return "\n".join(f"- {line}" for line in lines) if lines else _OTHER_WORK_FORM_LOCK


def body_negatives(record: dict) -> list[str]:
    """体のつくりに関する禁止語。種族プロファイルが `negative_keywords` を持てばそれに置き換える。"""
    profile = race_profile(record)
    if "negative_keywords" in profile:
        return [str(x).strip() for x in profile.get("negative_keywords") or [] if str(x).strip()]
    return list(_HUMANOID_BODY_NEGATIVES)


def preserved_traits(record: dict | None, lang: str = "ja") -> str:
    """状態・衣装の指定でも変えずに保つ特徴の列挙。既定は耳・尾・髪・瞳。"""
    profile = race_profile(record) if record else {}
    return str(profile.get(f"preserved_traits_{lang}") or _HUMANOID_PRESERVED_TRAITS[lang])


# ── 作者指定の設計メモ ───────────────────────────────────────────
# DB にまだ外見の記述や設定画が無いキャラクター（構想中の機体など）を、作者がその実行のあいだだけ
# 文章で指定する。リポジトリにも DB にも保存せず、プロンプト・観察・検査に同じ文面を渡す。
_DESIGN_BRIEFS: contextvars.ContextVar[dict] = contextvars.ContextVar("design_briefs", default={})
DESIGN_BRIEF_MAX_CHARS = 4000


def load_design_brief(value: str | None) -> str:
    """`--design-brief` の値を本文にする。既存ファイルのパスなら UTF-8 で読み、それ以外は文そのもの。"""
    text = str(value or "").strip()
    if not text:
        return ""
    path = Path(text)
    try:
        if len(text) < 1024 and path.is_file():
            text = path.read_text(encoding="utf-8").strip()
    except OSError:
        pass
    if len(text) > DESIGN_BRIEF_MAX_CHARS:
        raise ValueError(f"設計メモは {DESIGN_BRIEF_MAX_CHARS} 字以内にしてください（{len(text)} 字）。")
    return text


@contextlib.contextmanager
def design_brief_scope(briefs: dict[tuple[str, Any], str]):
    """この実行のあいだ、``{(作品キー, 番号): 設計メモ}`` を find_character() の結果へ付ける。"""
    token = _DESIGN_BRIEFS.set({(work, str(num)): text for (work, num), text in briefs.items() if text})
    try:
        yield
    finally:
        _DESIGN_BRIEFS.reset(token)


def design_brief_block(record: dict) -> str:
    """作者指定の設計メモをプロンプト用の節にする。無ければ空。"""
    brief = str(record.get("_design_brief") or "").strip()
    if not brief:
        return ""
    return (
        "[作者指定の設計メモ]\n"
        "原作者がこの実行のために書いた設計メモ。DB の外見記述が無い部分は、これを外見の正典とする。"
        "書かれていない部位は、参照画像と矛盾しない範囲で控えめに描き、新しい設定（名前・文字・紋章）を足さない。\n"
        "Author's design notes for this run. Treat them as the canonical appearance where the database has none;"
        " do not invent names, lettering or emblems that are not written here.\n"
        + brief + "\n\n"
    )


@lru_cache(maxsize=64)
def _load_creations_db_json(rel: str) -> Any:
    """原典 DB の `data/` 配下の JSON を読む。読めなければ None。"""
    try:
        return json.loads((_creations_db_repo_root() / "data" / rel).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def resolve_index_def(types: dict[str, Any], db_key: Any) -> dict[str, Any]:
    """作品別 `db_type.json` から、その DB に当てる `$IndexDef` 宣言を選ぶ。無ければ空の辞書。

    上流 `lib/graph/graph-model.js` の `resolveIndexDef()` と同じ順: DB 名の完全一致
    (`$IndexDef_Mobs7274`) → 末尾 `*` の接頭辞のうち最長のもの (`$IndexDef_Mobs*`) → 作品既定 (`$IndexDef`)。
    """
    suffix = re.sub(r"^#?(DB|Ref|Loc)_", "", str(db_key or "").strip(), flags=re.IGNORECASE)
    suffix = suffix[:1].upper() + suffix[1:]
    names = [suffix] + [suffix[:i] + "*" for i in range(len(suffix), 0, -1)] if suffix else []
    for name in names:
        scoped = types.get("$IndexDef_" + name)
        if isinstance(scoped, dict):
            return scoped
    default = types.get("$IndexDef")
    return default if isinstance(default, dict) else {}


def record_badge(record: dict[str, Any]) -> str:
    """レコードのインデックスバッジ本体 (`57` / `2B` / `EZ1` / `ENE`)。宣言が読めなければ空文字。

    上流 `lib/graph/graph-badge.js` の `buildBadgeBody()` と同じく、作品別 `db_type.json` の
    `$IndexDef.$badge` 宣言から組み立てる (番号や獣名から機械導出しない)。
    """
    work_dir = _extract_work_dir_from_key(str(record.get("work_key") or ""))
    data = record.get("data") or {}
    types = _load_creations_db_json(f"{work_dir}/DataBases/db_type.json") or {}
    index_def = resolve_index_def(types, record.get("db_key"))
    root, subs = index_def.get("hashTag"), index_def.get("$type")
    pairs = (data.get(root) if isinstance(subs, list) else {root: data.get(root)}) or {}
    spec = index_def.get("$badge") or {}
    keys = spec.get("keys") or [subs[0].get("hashTag") if isinstance(subs, list) and subs else root]

    def value_of(key: Any) -> Any:  # インデックスの値が先、無ければレコードのフィールド (Num_Badge など)
        return next((source[key] for source in (pairs, data)
                     if isinstance(source, dict) and source.get(key) not in (None, "")), None)

    parts: list[str] = []
    for key in keys:
        key = {"key": key} if isinstance(key, str) else (key or {})
        if key.get("whenMissing") and value_of(key["whenMissing"]) is not None:
            continue
        piece = value_of(key.get("key"))
        if piece is None:
            continue
        piece = str(piece).strip()
        if key.get("codeFrom"):
            # shortcut: 作品別 dict_<キー名>.json の文字列の列だけを引く。$dict 宣言や配列の列は必要になったら対応する。
            rows = _load_creations_db_json(f"{work_dir}/Dictionaries/dict_{key['key']}.json") or []
            piece = next((str(row[key["codeFrom"]]).strip() for row in rows
                          if isinstance(row, dict) and str(row.get(key["key"])) == piece
                          and row.get(key["codeFrom"])), piece)
        # 相手の値がこの要素の値で始まるときは重ねない（系統 "40" + 番号 "4001" → "4001"）
        other = value_of(key["whenNotPrefixOf"]) if key.get("whenNotPrefixOf") else None
        if other is not None and str(other).strip().startswith(piece):
            continue
        parts.append(f"{key.get('prefix', '')}{piece}")
    return str(spec.get("separator", "-")).join(parts)


# ── 状態と衣装の指定 ─────────────────────────────────────────────
# パイプラインは同じキャラクターを各ステージで find_character() し直す。指定を引数で配り回す代わりに、
# 実行のあいだだけ有効な指定をここに置き、find_character() が返すレコードへ付ける。
_SELECTION: contextvars.ContextVar[dict] = contextvars.ContextVar("character_selection", default={})


@contextlib.contextmanager
def character_selection(selection: dict[tuple[str, Any], dict[str, str]]):
    """この実行のあいだ、``{(作品キー, 番号): {"state": …, "costume": …}}`` の指定を有効にする。"""
    token = _SELECTION.set({(work, str(num)): chosen for (work, num), chosen in selection.items()})
    try:
        yield
    finally:
        _SELECTION.reset(token)


def _all_appearance_entries(record: dict) -> list[dict]:
    return [e for key in ("data", "db_record") if isinstance(record.get(key), dict)
            for e in record[key].get("AppearanceDetail") or [] if isinstance(e, dict)]


def state_names(record: dict) -> list[str]:
    """DB に項目があって名前で選べる状態（豹変系女子の afterChanged、獣爾騎兵の beasted など）。"""
    return sorted({e["Formation"] for e in _all_appearance_entries(record)
                   if e.get("Formation") and e["Formation"] not in _PIPELINE_FORMS})


def costume_names(num: int | str, work_key: str = "#Works_NumberTales") -> list[str]:
    """DB に項目があって名前で選べる衣装（通常衣装を含む。AI 向けに使えない衣装は読み込みの時点で落ちている）。"""
    record = _find_character(num, work_key) or {}
    return sorted({str(e["Costume"]) for e in _all_appearance_entries(record) if e.get("Costume")})


def _apply_selection(record: dict, chosen: dict[str, str]) -> dict:
    """指定の衣装の項目だけを残し、状態と衣装の指定を ``_selection`` として付けたレコードを返す。

    DB にある名前はその項目を選ぶ。名前に当たらない文は、体型と衣装・着用物だけを変える自由な指定として残す。
    """
    state, costume = (" ".join(str(chosen.get(key) or "").split()) for key in ("state", "costume"))
    if (record.get("work_key"), costume) in _AI_EXCLUDED_COSTUMES:
        raise ValueError(f"衣装 '{costume}' は、AI 向けの利用から外しているため選べません。")
    costumes = sorted({str(e["Costume"]) for e in _all_appearance_entries(record) if e.get("Costume")})
    named_costume = costume if costume in costumes else ""
    states = state_names(record)
    record = drop_costumes(record, lambda value: value != (named_costume or _DEFAULT_COSTUME))
    if not (state or costume):
        return record
    return dict(record, _selection={
        "state": state if state in states else "", "state_note": "" if state in states else state,
        "costume": named_costume, "costume_note": "" if named_costume else costume,
    })


def _state_block(record: dict, form: str) -> str:
    """状態と衣装の指定を、生成・観察・検査に渡す文にする。指定が無ければ空。"""
    chosen = record.get("_selection") or {}
    lines: list[str] = []
    if chosen.get("state"):
        lines.append(f"- 状態: {chosen['state']}（設定資料にある状態）。上の部位別仕様は、この状態のもの。")
    if chosen.get("costume"):
        lines.append(f"- 衣装: {chosen['costume']}（設定資料にある衣装）。上の部位別仕様は、この衣装のもの。")
    if chosen.get("state_note"):
        lines.append(f"- 状態の指定: {chosen['state_note']}")
    if chosen.get("costume_note"):
        lines.append(f"- 衣装の指定: {chosen['costume_note']}")
    if not lines:
        return ""
    if chosen.get("state_note") or chosen.get("costume_note"):
        lines.append(f"- 上の指定で変えてよいのは、体型と衣装・着用物だけ。{preserved_traits(record)}は設定のまま保つ。")
    if chosen.get("state_note"):
        drawn = (chosen["state"],) if chosen.get("state") else _DEFAULT_STATES
        items = [next((str(a.get("value_JP") or a.get("value_EN")) for a in e.get("Attrs") or []
                       if isinstance(a, dict) and (a.get("value_JP") or a.get("value_EN"))), "")
                 for e in appearance_details_for_form(record, form)
                 if e.get("Detachable") and e.get("Formation") in (None, form, *drawn)]
        items = [item for item in items if item]
        lines.append(f"- 外してよい着用物は、着脱できる設定のもの（{' / '.join(items)}）だけ。ほかの衣装は着たままにする。"
                     if items else "- 着脱できる設定の着用物は無い。衣装を脱がせる指定は反映しない。")
    if chosen.get("state"):
        # 設定画には通常の姿と別の状態が並ぶことがある（六花ルノの豹変後）。「通常の姿を写している」と書くと、
        # 状態の特徴（耳・尾・瞳）を参照画像の通常の姿で打ち消してしまう。
        lines.append(f"- 描くのは状態 {chosen['state']} の姿。参照画像に別の状態の姿も描かれているときは、"
                     "上の部位別仕様（この状態のもの）に合う姿だけを見る。顔立ち・髪・配色の基準は参照画像のまま。")
        lines.append("- この状態で体のつくり（手足の有無、胴の形）が変わるなら、この状態の体で描く。"
                     "この状態に無い手足・袖・靴は描かない。")
    if chosen.get("costume") or chosen.get("state_note") or chosen.get("costume_note"):
        lines.append("- 公式の参照画像と観察は、主に通常の状態・通常衣装の姿を写している。体型と衣装がこの指定と食い違うときは、"
                     "この指定を採る。この指定で変えた体型と衣装は、違反や欠落に数えない。")
    return "[状態と衣装の指定]\n" + "\n".join(lines) + "\n\n"


def resolve_target(
    badge: Any, form: str = "corefolder", work_key: str = "#Works_NumberTales"
) -> tuple[int | str, str, str]:
    """CLI / MCP の指定を、生成処理で使う ``(num, form, work_key)`` へ揃える。

    バッジは作品コード付き (`SAR-EZ1` / `NTS-57`) でもよく、その場合は作品キーをコードから決める。
    """
    code, _, body = str(badge).strip().partition("-")
    works = (_load_creations_db_json("db_meta.json") or {}).get("CreationWorks") or {}
    coded = next((key for key, entry in works.items() if isinstance(entry, dict)
                  and str(entry.get("Works_Code") or "").lower() == code.lower()), None) if code and body else None
    if coded:
        badge, work_key = body, coded
    return resolve_badge(badge, work_key), normalize_form(form, work_key), work_key


def find_character(
    num: int | str,
    work_key: str = "#Works_NumberTales",
    manifest_path: str | None = None,
) -> dict[str, Any] | None:
    """キャラクターを検索し、描く衣装の記述だけを残して返す。見つからない場合は None。

    指定が無ければ通常衣装（``Costume`` が usual）だけを残す。:func:`character_selection` で状態か衣装が
    指定されている実行では、その衣装の項目を残し、指定を ``_selection`` として付ける。
    検索の手順は :func:`_find_character`。
    """
    record = _find_character(num, work_key, manifest_path)
    if not record:
        return record
    key = (record.get("work_key") or work_key, str(num))
    record = _apply_selection(record, _SELECTION.get().get(key, {}))
    brief = _DESIGN_BRIEFS.get().get(key)
    return dict(record, _design_brief=brief) if brief else record


def _find_character(
    num: int | str,
    work_key: str = "#Works_NumberTales",
    manifest_path: str | None = None,
) -> dict[str, Any] | None:
    """番号・特殊ID・バッジ (Num_Badge) と作品キーでキャラクターを検索して返す。見つからない場合は None。

    優先順:
      1. ローカル manifest.jsonl から検索
      2. `_creations-ai/creations-db/pkg/python` の CreationsDBClient で原典 DB レコードを取得
      3. 実物 API (CREATIONS_DB_API_BASE_URL) からフォールバック取得
         - ローカルで見つかっても ai_hints が欠けている場合は API から ai_hints を補完
         - ローカルで見つからない場合は API から全データを取得して manifest 相当に整形
    """
    num = resolve_badge(num, work_key, manifest_path)
    target: dict[str, Any] | None = None
    # 列挙用の許可フィルタを通すと、拒否/制作途中のレコードが API 経路へ抜けてしまう。
    for r in load_manifest(manifest_path):
        data = r.get("data", {})
        if (r.get("_type") == "character" and r.get("work_key") == work_key
                and not str(r.get("db_source") or "").replace("\\", "/").startswith("data/References/")
                and (_num_matches(data.get("Num"), num) if data.get("Num") is not None
                     else str(num) in (_identity_label(r), record_badge(r)))):
            target = r
            break

    if target is not None and ai_training_axis(target) == "rights":
        return target
    if target is not None and (target.get("data") or {}).get("Num") is None:
        return target  # 原典 DB パッケージと実物 API は Num でしか引けない

    # ── pkg/python 経由で原典 DB レコードを取得してマージ ──
    db_record = _fetch_db_record_via_creations_db_pkg(num=num, work_key=work_key)
    if db_record is not None and target is not None:
        merged = dict(target)
        merged["db_record"] = db_record
        target = merged

    if target is not None and target.get("ai_hints"):
        # ai_hints が揃っていれば完結
        return target

    # ── 実物 API フォールバック ──
    api_data = _fetch_record_via_api(num=num, work_key=work_key)
    if api_data is None:
        return target  # API も失敗 → ローカル結果をそのまま返す（None の場合もある）

    if target is None:
        # ローカルに無い → API データで manifest 相当のレコードを構成
        return _build_record_from_api(api_data, num=num, work_key=work_key)

    # fail-closed: ローカル manifest が権利軸オプトアウト (rights) と判定するなら、
    # API が ai_hints を返しても採用しない。build 時に policy.js が畳み込んだローカル
    # ai_training を「権利判定の正」とし、上流 API 側の入手経路遮断に穴 (例:
    # migrate-aihints のカテゴリ単位未対応) が開いても src 側で塞ぐ。
    # 充填軸 (fill) / allowed はそのまま補完してよい (制作途中であって権利上の拒否ではない)。
    if ai_training_axis(target) == "rights":
        return target

    # ローカルにあるが ai_hints が欠けている → API の ai_hints で補完
    ai_hints_from_api = api_data.get("ai_hints") or api_data.get("_aihints")
    if ai_hints_from_api:
        merged = dict(target)
        merged["ai_hints"] = ai_hints_from_api
        merged["has_ai_hints"] = True
        return merged

    return target


def _is_creations_db_pkg_enabled() -> bool:
    return os.environ.get("CREATIONS_DB_PACKAGE_ENABLE", "1").strip() not in {
        "0",
        "false",
        "False",
    }


def _project_root() -> Path:
    """リポジトリルートを解決する（cwd 非依存）。

    優先順: 環境変数 ``PROJECT_ROOT`` → このファイル位置から 3 つ上
    (``src/utils/dataset.py`` の ``parents[2]`` = リポジトリルート)。
    パーソナルスキル/ランチャー経由で任意の cwd から実行されても
    manifest や creations-db を正しく解決できるようにするための基準点。
    """
    return Path(
        os.environ.get("PROJECT_ROOT", Path(__file__).resolve().parents[2])
    )


def _creations_db_repo_root() -> Path:
    project_root = _project_root()
    return Path(
        os.environ.get(
            "CREATIONS_DB_REPO_ROOT", project_root / "_creations-ai" / "creations-db"
        )
    )


@lru_cache(maxsize=1)
def _get_creationdb_client() -> Any | None:
    """`_creations-ai/creations-db/pkg/python` の CreationsDBClient を返す。利用不可なら None。"""
    if not _is_creations_db_pkg_enabled():
        return None

    repo_root = _creations_db_repo_root()
    if not repo_root.exists() or not repo_root.is_dir():
        return None

    pkg_path = repo_root / "pkg" / "python"
    if not pkg_path.exists():
        return None

    pkg_path_text = str(pkg_path)
    if pkg_path_text not in sys.path:
        sys.path.insert(0, pkg_path_text)

    try:
        module = importlib.import_module("creationsdb")
    except Exception:
        return None

    client_cls = getattr(module, "CreationsDBClient", None)
    if client_cls is None:
        return None

    try:
        return client_cls(str(repo_root))
    except Exception:
        return None


def _fetch_db_record_via_creations_db_pkg(
    num: int | str, work_key: str
) -> dict[str, Any] | None:
    """原典DBレコードを `pkg/python` 経由で取得する。"""
    client = _get_creationdb_client()
    if client is None:
        return None

    work_id = work_key[1:] if work_key.startswith("#") else work_key
    try:
        record = client.get_record(work_id, "Primary", num, idx_key="Num")
    except Exception:
        return None

    return record if isinstance(record, dict) else None


def _fetch_record_via_api(
    num: int | str,
    work_key: str,
    db_name: str = "Primary",
    *,
    form: str | None = None,
) -> dict[str, Any] | None:
    """実物 API (Cloudflare Workers) からキャラクターレコードを取得する。

    通常レコード: GET /api/v1/{work}/{db}/records/{num}?idxKey=Num
    AIHints:      GET /api/ai/{work}/{db}/aihints/{num}[?form=<f>]  (Bearer 認証必要)

    ``form`` に ``corefolder`` / ``humanoid`` を渡すと AIHints を指定形態のみ
    (``common`` + 該当 ``form``) に絞り込む (API v2.0.0 の ``?form=`` 対応)。
    既定 None のときは従来通り全形態を取得する。``find_character`` の既定経路は
    単一レコードを両形態で使い回すため None で呼ぶ (将来のピンポイント取得用の口)。

    環境変数:
        CREATIONS_DB_API_BASE_URL   ベース URL (デフォルト: https://database.numbertales-radiann.net/api/v1)
        CREATIONS_DB_API_TOKEN      Bearer トークン (AIHints 取得に必要)
    """
    base_url = (
        os.environ.get("CREATIONS_DB_API_BASE_URL", "").rstrip("/")
        or "https://database.numbertales-radiann.net/api/v1"
    )
    token = os.environ.get("CREATIONS_DB_API_TOKEN", "").strip()
    work_id = work_key[1:] if work_key.startswith("#") else work_key

    try:
        import urllib.request as _urllib_request
        import urllib.error as _urllib_error
    except ImportError:
        return None

    def _get_json(url: str, headers: dict | None = None) -> dict | None:
        req = _urllib_request.Request(url, headers=headers or {})
        try:
            with _urllib_request.urlopen(req, timeout=10) as resp:  # noqa: S310
                body = resp.read().decode("utf-8")
                return json.loads(body)
        except (_urllib_error.HTTPError, _urllib_error.URLError, json.JSONDecodeError, OSError):
            return None

    # 通常レコード取得。番号以外 (特殊 ID や名前) も URL に載るので、パスの 1 区切りとしてエスケープする。
    from urllib.parse import quote as _quote
    num_segment = _quote(str(num), safe="")
    record_url = f"{base_url}/{work_id}/{db_name}/records/{num_segment}?idxKey=Num"
    record = _get_json(record_url)

    if record is None:
        return None

    # AIHints 取得（トークンがある場合のみ）
    if token:
        ai_base = base_url.replace("/api/v1", "/api/ai")
        hints_url = f"{ai_base}/{work_id}/{db_name}/aihints/{num_segment}"
        if form in {"corefolder", "humanoid"}:
            hints_url += f"?form={form}"
        hints = _get_json(hints_url, headers={"Authorization": f"Bearer {token}"})
        if isinstance(hints, dict):
            record["ai_hints"] = hints
            record["_aihints"] = hints

    return record


def _build_record_from_api(
    api_data: dict[str, Any],
    num: int | str,
    work_key: str,
) -> dict[str, Any]:
    """実物 API レスポンスを manifest.jsonl 相当の構造に整形する。"""
    ai_hints = api_data.pop("ai_hints", None) or api_data.pop("_aihints", None)
    return {
        "_type": "character",
        "work_key": work_key,
        "has_ai_hints": bool(ai_hints),
        "data": api_data,
        "ai_hints": ai_hints or {},
        "db_record": api_data,
        "_source": "api",
    }


def _extract_work_dir_from_work_key(work_key: str) -> str:
    """`#Works_NumberTales` -> `Works_NumberTales` の正規化。"""
    text = (work_key or "").strip()
    return text[1:] if text.startswith("#") else text


def _form_common_dataset_candidate_paths(work_key: str) -> list[Path]:
    """作品キーに対応する共通形態データセットの候補パスを返す。

    優先順位:
      1. 環境変数 ``FORM_COMMON_DATASET_PATH`` (明示指定; 旧運用との完全互換)
      2. ``_ideas/form_common_datasets/{Works_<Name>}.json`` (作品別; 新標準)
      3. ``_ideas/form_common_dataset_numbertales.json`` (旧パス; NumberTales 限定の後方互換)
    """
    candidates: list[Path] = []

    env_path = os.environ.get("FORM_COMMON_DATASET_PATH")
    if env_path:
        candidates.append(Path(env_path))

    # 2026-08-29: _project_root() 基準に変更 (cwd 非依存)。相対パスのままだと
    # リポジトリルート外から起動したとき [作風指示] ブロックが無言で空になるバグの修正。
    root = _project_root()
    work_dir = _extract_work_dir_from_work_key(work_key or "#Works_NumberTales")
    if work_dir:
        candidates.append(root / "_ideas" / "form_common_datasets" / f"{work_dir}.json")

    # 旧パス: 既存ユーザー環境との後方互換 (NumberTales のみ)
    if work_dir == "Works_NumberTales":
        candidates.append(root / "_ideas" / "form_common_dataset_numbertales.json")

    return candidates


@lru_cache(maxsize=8)
def _load_form_common_dataset(work_key: str = "#Works_NumberTales") -> dict[str, Any]:
    """指定作品キーの共通形態データセットを読み込む。存在しない場合は空辞書。"""
    for path in _form_common_dataset_candidate_paths(work_key):
        if not path.exists() or not path.is_file():
            continue
        try:
            with path.open(encoding="utf-8") as f:
                loaded = json.load(f)
        except Exception:
            continue
        if isinstance(loaded, dict):
            return loaded
    return {}


def _filter_immutable_traits_by_form(traits: list[str], form: str) -> list[str]:
    """immutable_traits リストを指定フォームのみに絞り込む。

    DB 更新 (2026-06-17) により immutable_traits の各エントリ末尾に
    ``(corefolder)`` / ``(humanoid)`` の形態注記が付くようになった。
    注記なしエントリ（フォーム共通）はすべての形態で保持する。
    """
    other = "humanoid" if form == "corefolder" else "corefolder"
    result: list[str] = []
    for t in traits:
        if not isinstance(t, str):
            continue
        lower = t.lower().rstrip()
        if lower.endswith(f"({other})"):
            continue
        result.append(t)
    return result


# 番号印字に関する語彙。identity_tags / immutable_traits / attached_items から
# 番号関連エントリだけを抽出するために使う。
# 2026-06-09: 番号印字の再現性向上のため [番号印字仕様] ブロックに集約する目的で追加。
_NUMBER_PRINT_KEYWORDS: tuple[str, ...] = (
    "number",
    "emblem",
    "marking",
    "marked",
    "printed",
    "embroider",  # embroidery / embroidered も拾う
    "badge",
    "logo",
    "patch",
    "engrav",  # engraved / engraving
    "stamped",
    "decal",
    "insignia",
    "numeral",
    "digit",
)


def _looks_like_number_related(text: str, num_token: str | None) -> bool:
    """テキストが番号印字に関連するかを判定する。"""
    if not text:
        return False
    lower = text.lower()
    if any(kw in lower for kw in _NUMBER_PRINT_KEYWORDS):
        return True
    if num_token:
        # `'2'` `"57"` `#73` のような表記を拾う。
        token = num_token.strip()
        if token and (
            f"'{token}'" in lower
            or f'"{token}"' in lower
            or f"#{token}" in lower
            or f" {token} " in f" {lower} "
        ):
            return True
    return False


def _extract_number_print_spec(record: dict[str, Any], form: str) -> list[str]:
    """番号印字に関する仕様行を集めて返す。

    `ai_hints.common.identity_tags` / `immutable_traits` /
    `ai_hints.forms.{form}.silhouette_notes.attached_items` / `outfit_features`
    から、番号関連のエントリだけを抽出する。重複排除済み。
    """
    hints = generation_ai_hints(record)
    common = hints.get("common") or {}
    form_data = (hints.get("forms") or {}).get(form) or {}

    data = record.get("data") or {}
    num_value = data.get("Num")
    num_token: str | None = None
    if num_value is not None:
        candidate = str(num_value).strip()
        if candidate:
            num_token = candidate

    candidates: list[str] = []
    for source in (
        common.get("identity_tags") or [],
        _filter_immutable_traits_by_form(common.get("immutable_traits") or [], form),
        form_data.get("outfit_features") or [],
        form_data.get("ai_tags") or [],
    ):
        for item in source:
            if isinstance(item, str):
                candidates.append(item.strip())

    silhouette_notes = form_data.get("silhouette_notes")
    if isinstance(silhouette_notes, dict):
        for item in silhouette_notes.get("attached_items") or []:
            if isinstance(item, str):
                candidates.append(item.strip())
        for item in silhouette_notes.get("body_description") or []:
            if isinstance(item, str):
                candidates.append(item.strip())
    elif isinstance(silhouette_notes, list):
        for item in silhouette_notes:
            if isinstance(item, str):
                candidates.append(item.strip())

    spec_lines: list[str] = []
    seen: set[str] = set()
    for text in candidates:
        if not text:
            continue
        if not _looks_like_number_related(text, num_token):
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        spec_lines.append(text)

    return spec_lines


def _extract_identity_motif_en(record: dict[str, Any], form: str) -> list[str]:
    """record.data または db_record から指定 form の IdentityMotif.Motif_EN を返す。

    フォームラベル自体 ("corefolder form" / "humanoid form") は除外。
    corefolder 形態では outfit_features フィルタを適用して humanoid 衣装語を除去する。
    IdentityMotif は 2026-07-11 の DB・API大幅整備 その18 で廃止済み (AppearanceDetail へ統合)。
    残置データが無い通常ケースは常に _extract_appearance_detail_motif_en へフォールバックする。
    """
    data = record.get("data") or {}
    identity_motif = data.get("IdentityMotif")
    if not identity_motif:
        db_record = record.get("db_record") or {}
        identity_motif = db_record.get("IdentityMotif")
    if not isinstance(identity_motif, list):
        return _extract_appearance_detail_motif_en(record, form)
    form_label = f"{form} form"
    for entry in identity_motif:
        if not isinstance(entry, dict):
            continue
        if entry.get("Formation") != form:
            continue
        motif_en = (entry.get("Motif") or {}).get("Motif_EN") or []
        if not isinstance(motif_en, list):
            return _extract_appearance_detail_motif_en(record, form)
        tags = [str(t).strip() for t in motif_en if str(t).strip().lower() != form_label]
        tags = [t for t in tags if t]
        if form == "corefolder":
            tags = _filter_corefolder_outfit_features(tags)
        return tags
    return _extract_appearance_detail_motif_en(record, form)


def _extract_appearance_detail_motif_en(record: dict[str, Any], form: str) -> list[str]:
    """AppearanceDetail から指定 form の外見モチーフ EN テキストを返す。

    IdentityMotif 廃止 (2026-07-11) 後の主経路。
    #Element_Motif と #Element_CostumeItem エントリの #DesignAttr_Overview.value_EN を収集する。
    Formation が指定 form または null のエントリを対象とする。
    """
    db_record = record.get("db_record") or {}
    data = record.get("data") or {}
    appearance_detail = db_record.get("AppearanceDetail") or data.get("AppearanceDetail")
    if not isinstance(appearance_detail, list):
        return []

    target_elements = {"#Element_Motif", "#Element_CostumeItem"}
    form_label = f"{form} form"
    tags: list[str] = []
    seen: set[str] = set()

    for entry in appearance_detail:
        if not isinstance(entry, dict):
            continue
        entry_formation = entry.get("Formation")
        if entry_formation is not None and entry_formation != form:
            continue
        if entry.get("DesignElement") not in target_elements:
            continue
        for attr in (entry.get("Attrs") or []):
            if not isinstance(attr, dict):
                continue
            if attr.get("AttrLabel") != "#DesignAttr_Overview":
                continue
            # value_EN (現行スキーマ) / Value_EN (旧マイグレーション形式) の両方を試みる
            val = (attr.get("value_EN") or attr.get("Value_EN") or "").strip()
            if val and val.lower() != form_label and val not in seen:
                seen.add(val)
                tags.append(val)

    if form == "corefolder":
        tags = _filter_corefolder_outfit_features(tags)
    return tags


def _extract_number_mark_from_appearance_detail(record: dict[str, Any], form: str) -> list[dict[str, str]]:
    """AppearanceDetail の #Element_NumberMark エントリから指定 form の番号印字仕様を返す。

    NumberMarkLocation 廃止 (2026-07-11 DB・API大幅整備 その18) に伴うフォールバック用。
    Formation が指定 form または null (両形態共通、例: イヤリング等の装飾で番号を表現するケース)
    のエントリを対象とする。#DesignAttr_Position/Color/Notation を
    旧 MarkPosition_EN/MarkColor_EN/MarkNotation_EN 相当のキーに変換する。
    """
    db_record = record.get("db_record") or {}
    data = record.get("data") or {}
    appearance_detail = db_record.get("AppearanceDetail") or data.get("AppearanceDetail")
    if not isinstance(appearance_detail, list):
        return []

    attr_label_map = {
        "#DesignAttr_Position": "MarkPosition_EN",
        "#DesignAttr_Color": "MarkColor_EN",
        "#DesignAttr_Notation": "MarkNotation_EN",
    }
    marks: list[dict[str, str]] = []
    for entry in appearance_detail:
        if not isinstance(entry, dict):
            continue
        if entry.get("DesignElement") != "#Element_NumberMark":
            continue
        entry_formation = entry.get("Formation")
        if entry_formation is not None and entry_formation != form:
            continue
        mark: dict[str, str] = {}
        for attr in (entry.get("Attrs") or []):
            if not isinstance(attr, dict):
                continue
            key = attr_label_map.get(attr.get("AttrLabel"))
            if not key:
                continue
            val = (attr.get("value_EN") or attr.get("Value_EN") or "").strip()
            if val:
                mark[key] = val
        if mark:
            marks.append(mark)
    return marks


_APPEARANCE_DETAIL_LAT_LABELS: dict[str, str] = {
    "#Lat_Upper": "upper",
    "#Lat_Lower": "lower",
    "#Lat_Left": "left",
    "#Lat_Right": "right",
    "#Lat_Both": "both",
    # 2026-07-10 追加 (TailsUnit.Branches / LayoutDirection で実使用を確認)。
    "#Lat_Periphery": "periphery",
    "#Lat_Center": "center",
}

_LATERALITY_LABELS_JP: dict[str, str] = {
    "#Lat_Upper": "上",
    "#Lat_Lower": "下",
    "#Lat_Left": "左",
    "#Lat_Right": "右",
    "#Lat_Both": "両",
    "#Lat_Periphery": "周辺",
    "#Lat_Center": "中央",
}

# TailsUnit.Branches[].Laterality が null のエントリ（Upper/Lower に挟まれた中間層など）を
# 欠落させないためのフォールバック表記。
_LATERALITY_NULL_LABEL_JP = "中間"
_LATERALITY_NULL_LABEL_EN = "middle"

# creations-db 側 db_meta.json の $EnumDef_TailShapeType と対応 (JP, EN)。
# 2026-07-07 の DB 構造改善で AppearanceDetail(#Element_TailsUnit) から
# 専用フィールド TailsUnit ($Def_TailsUnit[]) へ移行された際に追従。
_TAIL_SHAPE_TYPE_LABELS: dict[str, tuple[str, str]] = {
    "#TailShapeType_Fox": ("キツネ型", "Fox-type"),
    "#TailShapeType_FoxBranched": ("キツネ(枝分かれ)型", "Fox (branched)"),
    "#TailShapeType_Cat": ("猫型", "Cat-type"),
    "#TailShapeType_CatAccessory": ("猫型(アクセサリー)", "Cat-type (accessory)"),
    "#TailShapeType_Nekomata": ("猫又型", "Nekomata-type"),
    "#TailShapeType_Scorpion": ("サソリ型", "Scorpion-type"),
    "#TailShapeType_Bud": ("つぼみ型", "Bud-type"),
    "#TailShapeType_Dog": ("犬型", "Dog-type"),
    "#TailShapeType_FoxSpecial": ("キツネ(特殊)型", "Fox (Special) type"),
    "#TailShapeType_NekomataSpecial": ("猫又(特殊)型", "Nekomata (Special) type"),
    "#TailShapeType_CaudalFin": ("尾鰭(特殊)型", "Caudal-Fin (Special) type"),
    "#TailShapeType_Octopus": ("蛸足(特殊)型", "Octopus-leg (Special) type"),
    "#TailShapeType_Mixed": ("多様(枝分かれ)型", "Mixed (branched) type"),
    "#TailShapeType_Reptile": ("爬虫類型", "Reptile-type"),
    # 2026-08-08 の ai-dataset 更新 (888 / 999 / 1111) で新登場。
    "#TailShapeType_BirdTailOnly": (
        "尾羽のみ(翼部形状と併せて設計)",
        "Tail feathers only (designed in conjunction with wing shape)",
    ),
}


def _describe_laterality(code: Any) -> tuple[str, str]:
    """Laterality コード (#Lat_* または None) を (JP, EN) ラベルへ変換する。

    TailsUnit.Branches[].Laterality は Upper/Lower に挟まれた中間層で null になる
    実データがあるため（例: 148番 upper 1x3 / null 3x2 / lower 4x1）、null は
    「中間」フォールバックで欠落させずに表記する。
    """
    if code is None:
        return _LATERALITY_NULL_LABEL_JP, _LATERALITY_NULL_LABEL_EN
    lat_code = str(code)
    return (
        _LATERALITY_LABELS_JP.get(lat_code, ""),
        _APPEARANCE_DETAIL_LAT_LABELS.get(lat_code, ""),
    )


def _describe_tails_unit_entry(entry: dict[str, Any]) -> tuple[str, str]:
    """TailsUnit ($Def_TailsUnit) の1エントリを (JP文, EN文) に変換する。

    #TailShapeType_FoxBranched / Count=7 / Branches=[upper:2x5, lower:1x2] のような
    構造化データから、旧 TailsUnit_JP/TailsUnit_EN と同じ体裁の文字列を組み立てる。
    Segment (節数・Scorpion 型等で使用) と LayoutDirection (分岐配置の起点→終点、
    例: Periphery→Center) も 2026-07-10 の addon-ai-tag 更新で実データが入ったため反映する。
    """
    shape_code = str(entry.get("TailShapeType") or "")
    # 未知コードは捨てずに可読ラベルへ落とす (上流の列挙値追加に耐えるため)。
    # _BODY_PART_LABELS / _COLOR_ROLE_LABELS と同じフォールバック方針。
    _shape_fb = _hashtag_fallback_label(shape_code) if shape_code else ""
    shape_jp, shape_en = _TAIL_SHAPE_TYPE_LABELS.get(shape_code, (_shape_fb, _shape_fb))
    count = entry.get("Count")
    segment = entry.get("Segment")
    note_jp = str(entry.get("Note_JP") or "").strip()
    note_en = str(entry.get("Note_EN") or "").strip()

    branch_jp_parts: list[str] = []
    branch_en_parts: list[str] = []
    for branch in (entry.get("Branches") or []):
        if not isinstance(branch, dict):
            continue
        tail_count = branch.get("TailCount")
        cluster_count = branch.get("ClusterCount")
        if tail_count is None or cluster_count is None:
            continue
        lat_jp, lat_en = _describe_laterality(branch.get("Laterality"))
        if lat_jp:
            branch_jp_parts.append(f"{lat_jp}{int(cluster_count)}束{int(tail_count)}本")
        if lat_en:
            cluster_word = "cluster" if int(cluster_count) == 1 else "clusters"
            branch_en_parts.append(f"{lat_en}: {int(cluster_count)} {cluster_word} x{int(tail_count)}")

    layout = entry.get("LayoutDirection")
    layout_jp = ""
    layout_en = ""
    if isinstance(layout, dict):
        from_jp, from_en = _describe_laterality(layout.get("LayoutFrom"))
        to_jp, to_en = _describe_laterality(layout.get("LayoutTo"))
        if from_jp and to_jp:
            layout_jp = f"{from_jp}→{to_jp}の配置"
        if from_en and to_en:
            layout_en = f"arranged from {from_en} to {to_en}"

    jp = shape_jp
    if count is not None:
        jp += f"{int(count)}本"
    if segment is not None:
        jp += f"{int(segment)}節"
    if branch_jp_parts:
        jp += f"({'+'.join(branch_jp_parts)})"
    if layout_jp:
        jp = f"{jp} {layout_jp}".strip()
    if note_jp:
        jp = f"{jp} {note_jp}".strip()

    en_parts = [shape_en] if shape_en else []
    # Count は 2026-11-15 から #Number|#Null (888 / 999 の尾羽は null)。
    # 本数が無くても節数・分岐配置は JP 側と同じく落とさない。
    detail_parts: list[str] = []
    if count is not None:
        detail_parts.append(f"{int(count)} tail{'s' if int(count) != 1 else ''}")
    if segment is not None:
        detail_parts.append(f"{int(segment)} segment{'s' if int(segment) != 1 else ''}")
    tail_str = ", ".join(detail_parts)
    if branch_en_parts:
        tail_str = f"{tail_str} ({', '.join(branch_en_parts)})".strip()
    if tail_str:
        en_parts.append(tail_str)
    en = ": ".join(en_parts)
    if layout_en:
        en = f"{en} ({layout_en})" if en else layout_en
    if note_en:
        en = f"{en} ({note_en})" if en else note_en

    return jp, en


def _extract_tails_unit_texts(record: dict[str, Any]) -> tuple[str, str]:
    """構造化フィールド `TailsUnit` ($Def_TailsUnit[]) から (JP文, EN文) を組み立てる。

    2026-07-07 の DB 構造改善で TailsUnit_JP/TailsUnit_EN の単純文字列フィールドは廃止され、
    AppearanceDetail(#Element_TailsUnit) から独立した構造化フィールドへ全面移行された。
    複数エントリ（複合ユニット構成）がある場合は「; 」で連結する。
    """
    data = record.get("data") or {}
    db_record = record.get("db_record") or {}
    tails_unit = data.get("TailsUnit")
    if not isinstance(tails_unit, list) or not tails_unit:
        tails_unit = db_record.get("TailsUnit")
    if not isinstance(tails_unit, list) or not tails_unit:
        return "", ""

    jp_parts: list[str] = []
    en_parts: list[str] = []
    for entry in tails_unit:
        if not isinstance(entry, dict):
            continue
        jp, en = _describe_tails_unit_entry(entry)
        if jp:
            jp_parts.append(jp)
        if en:
            en_parts.append(en)

    return "; ".join(jp_parts), "; ".join(en_parts)


def tail_point_lines(record: dict[str, Any], form: str) -> list[str]:
    """尾の要点を、生成と検査の両方に渡す日本語の行で返す（#63）。

    humanoid は TailsUnit の全文（本数・節・分岐・注記）。corefolder は球体への枝分かれシッポを誘発しないよう
    （``_build_form_common_dataset_block`` の注記）、サソリ型で分岐（Branches）を持たないエントリの注記（Note_JP）
    だけを渡す。ほかの型の注記（「大1束+小9束」「枝数・節数は不定」など）は束や枝の数を読ませるので、実生成で
    確かめるまで corefolder には渡さない。
    333 の尾は部位図を背面視と書いても、束がほどけ、先端が灰白色にならなかった（2026-12-10）。
    """
    units = (record.get("data") or {}).get("TailsUnit")
    if not isinstance(units, list) or not units:
        units = (record.get("db_record") or {}).get("TailsUnit")
    if not isinstance(units, list):
        return []
    lines: list[str] = []
    for unit in units:
        if not isinstance(unit, dict):
            continue
        if form == "humanoid":
            text = _describe_tails_unit_entry(unit)[0]
        elif unit.get("Branches") or unit.get("TailShapeType") != "#TailShapeType_Scorpion":
            continue
        else:
            text = str(unit.get("Note_JP") or "").strip()
        text = " ".join(text.split())     # 注記の改行を詰めて、箇条書きの 1 行にする
        if text and text not in lines:
            lines.append(text)
    return lines


def _tail_structure_hints_en(record: dict[str, Any]) -> list[str]:
    """サソリ型という分類から姿勢を固定せず、個体の構造と形態別の資料を参照させる。"""
    units = (record.get("data") or {}).get("TailsUnit")
    if not isinstance(units, list) or not units:
        units = (record.get("db_record") or {}).get("TailsUnit")
    if not isinstance(units, list) or not any(
        isinstance(unit, dict) and unit.get("TailShapeType") == "#TailShapeType_Scorpion"
        for unit in units
    ):
        return []
    return [
        "For scorpion-type tails, follow this character's documented tail count, segment count, "
        "grouping and tip shape. Use official part diagrams when available and pose the tails for the scene."
    ]


def _extract_tails_unit_en_from_appearance_detail(record: dict[str, Any]) -> str:
    """AppearanceDetail の #Element_TailsUnit エントリから EN 文字列を再構築して返す。

    TailsUnit_EN が存在しない場合のフォールバック用。
    #DesignAttr_Shape / #DesignAttr_Count / #DesignAttr_Branch を組み合わせて
    "Fox (branched): 7 tails (upper: 2 clusters x5, lower: 1 cluster x2)" 形式に変換する。
    Attrs に count/branch がなく shape_en のみの場合は shape_en をそのまま返す
    （旧マイグレーション形式でフル文字列が 1 エントリに収まっている場合）。
    """
    db_record = record.get("db_record") or {}
    data = record.get("data") or {}
    appearance_detail = db_record.get("AppearanceDetail") or data.get("AppearanceDetail")
    if not isinstance(appearance_detail, list):
        return ""

    for entry in appearance_detail:
        if not isinstance(entry, dict):
            continue
        if entry.get("DesignElement") != "#Element_TailsUnit":
            continue

        shape_en = ""
        count: int | None = None
        branches: list[str] = []

        for attr in (entry.get("Attrs") or []):
            if not isinstance(attr, dict):
                continue
            label = attr.get("AttrLabel")
            if label == "#DesignAttr_Shape":
                shape_en = (attr.get("value_EN") or attr.get("Value_EN") or "").strip()
            elif label == "#DesignAttr_Count":
                raw = attr.get("value_Num")
                if raw is not None:
                    count = int(raw)
            elif label == "#DesignAttr_Branch":
                lat = _APPEARANCE_DETAIL_LAT_LABELS.get(attr.get("vdict_Laterality") or "", "")
                n_tails = attr.get("value_Num_1")
                n_clusters = attr.get("value_Num_2")
                if lat and n_tails is not None and n_clusters is not None:
                    cluster_word = "cluster" if int(n_clusters) == 1 else "clusters"
                    branches.append(f"{lat}: {int(n_clusters)} {cluster_word} x{int(n_tails)}")

        # 旧マイグレーション形式: shape_en にフル文字列が入っており count/branch がない
        if shape_en and count is None and not branches:
            return shape_en

        parts: list[str] = []
        if shape_en:
            parts.append(shape_en)
        if count is not None:
            tail_str = f"{count} tail{'s' if count != 1 else ''}"
            if branches:
                tail_str += f" ({', '.join(branches)})"
            parts.append(tail_str)
        elif branches:
            parts.append(f"({', '.join(branches)})")

        return ": ".join(parts) if parts else ""

    return ""


def number_only_on_other_form(record: dict[str, Any], form: str) -> bool:
    """番号の表示箇所が、原典で別の形態にだけ指定されているか（この形態では番号を描かない）。

    どの形態にも指定が無いレコードは False（従来どおり汎用の表示箇所を使う）。
    """
    if not _is_numbertales(record) or form not in _PIPELINE_FORMS:
        return False

    def has_marks(target: str) -> bool:
        for entry in (record.get("db_record") or {}).get("NumberMarkLocation") or []:
            if isinstance(entry, dict) and entry.get("Formation") == target and entry.get("Marks"):
                return True
        return bool(_extract_number_mark_from_appearance_detail(record, target))

    return not has_marks(form) and any(has_marks(other) for other in _PIPELINE_FORMS if other != form)


_NUMBER_MARK_ATTRS = ("#DesignAttr_Position", "#DesignAttr_Color", "#DesignAttr_Notation")


def form_declares_no_number(record: dict[str, Any], form: str) -> bool:
    """原典が、この形態には番号の印字が無いと宣言しているか。

    CreationsDB #93（2026-12-03）は、コアフォルダ姿に番号が無い子（29・58・85・92・333）へ
    ``Formation`` がその形態で、位置・色・表記を持たない ``#Element_NumberMark`` 行
    （「この形態では番号の印字なし」）を足した。この行は表示箇所ではないので、
    汎用の「球体本体に 1 か所」を渡すと、無い番号を描かせてしまう。
    """
    if not _is_numbertales(record):
        return False
    db_record = record.get("db_record") or {}
    data = record.get("data") or {}
    details = db_record.get("AppearanceDetail") or data.get("AppearanceDetail")
    if not isinstance(details, list):
        return False
    for entry in details:
        if not isinstance(entry, dict) or entry.get("DesignElement") != "#Element_NumberMark":
            continue
        if entry.get("Formation") != form:
            continue
        labels = {attr.get("AttrLabel") for attr in entry.get("Attrs") or [] if isinstance(attr, dict)}
        if labels and not labels & set(_NUMBER_MARK_ATTRS):
            return True
    return False


def form_without_number(record: dict[str, Any], form: str) -> bool:
    """この形態では番号を描かない（原典が印字なしと宣言している、または別の形態にだけ表示箇所がある）。"""
    return form_declares_no_number(record, form) or number_only_on_other_form(record, form)


def form_number_marks(record: dict[str, Any], form: str) -> list[dict]:
    """原典がこの形態に指定する番号の表示箇所（無ければ空）。1 件が複数部位を記述することがある。"""
    # NumberMarkLocation (db_record 由来、旧スキーマ) があればキャラ固有の印字位置を使う。
    # 廃止済み (2026-07-11 DB・API大幅整備 その18) のため、
    # AppearanceDetail(#Element_NumberMark) からのフォールバックを次点で使う。
    for entry in (record.get("db_record") or {}).get("NumberMarkLocation") or []:
        if isinstance(entry, dict) and entry.get("Formation") == form and entry.get("Marks"):
            return entry["Marks"]
    return _extract_number_mark_from_appearance_detail(record, form) or []


def _build_number_print_block(record: dict[str, Any], form: str) -> str:
    """`[番号印字仕様]` プロンプトブロックを生成する。

    キャラクターの ``Num`` を最優先で明示し、続けて identity_tags /
    immutable_traits / silhouette_notes.attached_items から拾った
    番号関連行を箇条書きで列挙する。
    """
    if not _is_numbertales(record):
        return ""  # 番号印字は NumberTales 固有。他作品の数値タグ (尾の本数など) を番号と取り違えない
    data = record.get("data") or {}
    num_value = data.get("Num")
    num_token: str | None = None
    if num_value is not None:
        candidate = str(num_value).strip()
        if candidate:
            num_token = candidate

    spec_lines = _extract_number_print_spec(record, form)
    if not num_token and not spec_lines:
        return ""
    if num_token and form_declares_no_number(record, form):
        return (
            "[番号印字仕様 (必須・最優先)]\n"
            "- この形態の原典には番号の印字が無い。この形態では番号・数字を描かないこと。\n"
            "- The official design has no number marking in this form. Do not draw the number or any digits"
            " in this form."
        )
    if num_token and number_only_on_other_form(record, form):
        # 例: 333(トリニティア) の番号は人型のドレスの裾にだけあり、コアフォルダの原画には無い。
        # 汎用の「球体本体に 1 か所」を渡すと、原画に無い番号が胴に大きく描かれた (2026-11-22)。
        return (
            "[番号印字仕様 (必須・最優先)]\n"
            "- この形態の原典には番号の表示箇所が無い（番号は別の形態の衣装にだけ付いている）。"
            "この形態では番号・数字を描かないこと。\n"
            "- This form has no number marking in the official design (the number appears only on the"
            " other form's outfit). Do not draw the number or any digits in this form."
        )

    lines: list[str] = ["[番号印字仕様 (必須・最優先)]"]
    if num_token and not num_token.isdigit():
        # "2-alt" や "777.Jackpot" はレコードの識別子で、絵に描く表記ではない (バイナの表記は「Bi 2 nor」)。
        # 「番号は厳密に 2-alt」と渡すと、ラフに「Bi 2 alt」と描かれ、Stage 4 もそれを正しいと判定した。
        lines.append(
            "- このキャラクターに描く番号の表記は、下の原典指定と公式の部位図のとおり。"
            f"レコードの識別子 \"{num_token}\" は表記ではないので、絵には描かないこと。"
            " 字形・線幅・間隔・切れ目・装飾は公式の部位図と原典指定を再現し、別番号や汎用フォントへ置き換えないこと。"
        )
        lines.append(
            "- Draw the number marking exactly as the official specification below and the official part"
            f" diagram show it. The record identifier \"{num_token}\" is not the marking: never write it in the image."
            " Match the official glyph shape, stroke width, spacing and gaps. Do not substitute another number"
            " or a generic font."
        )
    elif num_token:
        lines.append(
            f"- このキャラクターの番号は厳密に \"{num_token}\" です。"
            " 番号の字形・線幅・間隔・切れ目・装飾は公式の部位図と原典指定を再現し、"
            "別番号や汎用フォントへ置き換えないこと。"
        )
        lines.append(
            f"- The character number is exactly \"{num_token}\"."
            " Match the official glyph shape, stroke width, spacing and gaps, including any"
            " stylized motif specified by the DB. Do not substitute another number or a generic font."
        )
    if num_token:
        # 原典の指定が無ければ汎用フォールバック（1 か所のみ）を使用する。
        form_marks = form_number_marks(record, form)
        if form_marks:
            # 1 エントリが複数部位を記述するため、行数を表示箇所数と解釈しない。
            lines.append(
                "- 番号・数字モチーフの表示箇所と数は以下の原典指定に従うこと。"
                "指定された複数部位や回転配置を保持し、指定外へ追加しないこと。"
            )
            for mark in form_marks:
                if not isinstance(mark, dict):
                    continue
                pos_en = (mark.get("MarkPosition_EN") or "").strip()
                color_en = (mark.get("MarkColor_EN") or "").strip()
                notation_en = (mark.get("MarkNotation_EN") or "").strip()
                parts = [p for p in [notation_en, color_en, pos_en] if p]
                if parts:
                    lines.append(f"  - {', '.join(parts)}")
        elif form == "corefolder":
            lines.append(
                "- corefolder では、番号は球体本体の原典指定箇所に 1 か所のみ表示する"
                "（複数箇所への重複表示は禁止）。"
            )
        else:
            lines.append(
                "- humanoid では、番号は原典指定の固定箇所"
                "（首飾り / スカーフの垂れ端 / 衣装パッチ等）に 1 か所のみ表示する。"
            )
    if spec_lines:
        lines.append("- 番号関連の原典指定（位置・装着方法・装飾形式）:")
        for entry in spec_lines:
            # 表示時にフォーム注記 "(corefolder)" / "(humanoid)" を除去する
            display = re.sub(r"\s*\((corefolder|humanoid)\)\s*$", "", entry).strip()
            lines.append(f"  - {display}")

    return "\n".join(lines)


def _build_variation_block(
    scene: str = "",
    style: str = "",
    composition: str = "",
    background: str = "",
) -> str:
    """シーン/作風/構図/背景指定の追加要望ブロックを返す。

    いずれかの値が指定されていれば `[シーン・追加要望]` ブロックを 1 つだけ作る。
    すべて空なら空文字を返す。プロンプト末尾に挿入する想定で、識別記号などの
    不変則ブロックより後ろに置くこと。
    """
    items: list[tuple[str, str]] = []
    for label, value in (
        ("シーン", scene),
        ("作風 (style)", style),
        ("構図 (composition)", composition),
        ("背景 (background)", background),
    ):
        if isinstance(value, str) and value.strip():
            items.append((label, value.strip()))
    if not items:
        return ""
    lines = ["[シーン・追加要望]"]
    for label, value in items:
        lines.append(f"- {label}: {value}")
    return "\n".join(lines)


def _build_revision_block(revisions: list[str] | tuple[str, ...] | None) -> str:
    """`--iterate-from` で渡される修正指示ブロックを生成する。

    プロンプト先頭付近に差し込み、添付された前回生成画像を起点に「ここを直して」
    と最高優先で伝える目的で使う。空なら空文字を返す。
    """
    if not revisions:
        return ""
    cleaned: list[str] = []
    for item in revisions:
        if not isinstance(item, str):
            continue
        text = item.strip()
        if text:
            cleaned.append(text)
    if not cleaned:
        return ""
    lines = [
        "[修正指示 (添付された前回生成画像を起点に・最優先で適用)]",
        "- 添付の参照画像のうち先頭の 1 枚は『直前 run の生成結果』です。",
        "- そのキャラクター個性 (シルエット / ポーズ / 配色) は可能な限り維持し、以下の修正項目だけを適用してください。",
        "- ただし左右の向き・非対称要素の配置 (尻尾の束構成・マーキング位置・髪の分け目など) は、"
        "起点画像ではなく後続の公式 DB 参照画像を正とします。"
        "起点画像が原典と左右反転している場合は、原典の向きに合わせて修正してください。",
    ]
    for entry in cleaned:
        lines.append(f"- 修正: {entry}")
    return "\n".join(lines)



def _build_preferred_art_style_block(record: dict[str, Any] | None = None) -> str:
    """共通形態データセットのトップレベル ``preferred_art_style`` を [作風指示] として整形。

    値が存在しない場合は空文字を返す。``record["work_key"]`` から作品別 JSON を読み込み、
    リスト or 文字列を許容する。Gemini/DALL-E どちらでも同じブロック表現を共有する。
    """
    work_key = "#Works_NumberTales"
    if record and isinstance(record.get("work_key"), str) and record["work_key"]:
        work_key = record["work_key"]
    items = get_art_style_keywords(work_key)
    if not items:
        return ""
    body = "\n".join(f"- {item}" for item in items)
    return f"\n[作風指示 (preferred art style)]\n{body}\n"


def get_art_style_keywords(work_key: str = "#Works_NumberTales") -> list[str]:
    """作品の作風キーワードを返す (preferred_art_style + style_analysis_summary.keywords_en)。

    2026-08-29: `style_analysis_summary.keywords_en` (Pastel colors / Minimal shading /
    White background 等、塗り・配色・背景の作風の核) はビルド済みなのに未参照だったため、
    ここで統合する。重複は preferred_art_style 側を優先して除去。
    """
    dataset = _load_form_common_dataset(work_key)
    if not isinstance(dataset, dict):
        return []
    raw = dataset.get("preferred_art_style")
    if isinstance(raw, list):
        items = [str(x).strip() for x in raw if str(x).strip()]
    elif isinstance(raw, str) and raw.strip():
        items = [raw.strip()]
    else:
        items = []
    summary = dataset.get("style_analysis_summary")
    if isinstance(summary, dict):
        for kw in summary.get("keywords_en") or []:
            text = str(kw).strip()
            if text and text not in items:
                items.append(text)
    return items


# ColorPalette (creations-db 2026-07 新設) の列挙値ラベル。
# 正本は creations-db の `data/db_meta.json` の $EnumDef_ColorRole / $EnumDef_DesignBodyPart。
_COLOR_ROLE_LABELS: dict[str, str] = {
    "#ColorRole_Primary": "主色",
    "#ColorRole_Secondary": "補助色",
    "#ColorRole_Accent": "差し色",
    "#ColorRole_Sub": "副色",
    "#ColorRole_CommonOverride": "共通配色の上書き",
}
_COLOR_ROLE_ORDER: tuple[str, ...] = (
    "#ColorRole_Primary",
    "#ColorRole_Secondary",
    "#ColorRole_Accent",
    "#ColorRole_Sub",
)
_BODY_PART_LABELS: dict[str, str] = {
    "#BodyPart_Head": "head",
    "#BodyPart_Hair": "hair",
    "#BodyPart_Eye": "eye",
    "#BodyPart_Ear": "ear",
    "#BodyPart_Cheek": "cheek",
    "#BodyPart_Neck": "neck",
    "#BodyPart_Shoulder": "shoulder",
    "#BodyPart_Arm": "arm",
    "#BodyPart_Hand": "hand",
    "#BodyPart_Chest": "chest",
    "#BodyPart_Back": "back",
    "#BodyPart_Waist": "waist",
    "#BodyPart_Leg": "leg",
    "#BodyPart_Foot": "foot",
    "#BodyPart_Tail": "tail",
    "#BodyPart_Wing": "wing",
    "#BodyPart_Interchangeable": "interchangeable parts",
    "#BodyPart_FaceMaking": "face makeup",
}
# `#Hexcode_Color` = #RRGGBB / #RRGGBBAA。DB 側の型に合わせて検証する。
_HEXCODE_RE = re.compile(r"^#(?:[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})$")
# 副色は 1 レコードあたり数件入りうるため、プロンプト肥大を避けて上限を設ける。
_COLOR_PALETTE_SUB_LIMIT = 4


def _hashtag_fallback_label(hashtag: str) -> str:
    """未知の `#Enum_Value` を人間可読ラベルへ落とす (DB 側の列挙値追加に耐えるため)。"""
    tail = hashtag.split("_", 1)[-1] if "_" in hashtag else hashtag.lstrip("#")
    return re.sub(r"(?<!^)(?=[A-Z])", " ", tail).lower()


def extract_color_palette(record: dict[str, Any], form: str) -> list[dict[str, Any]]:
    """`ColorPalette` から指定 form 向けの配色エントリを整列して返す。

    creations-db 2026-07 で新設された構造化フィールド。設定画のカラーチップから
    実測した作者指定の HEX で、`AppliesTo` に適用部位が入る。
    `Formation` が指定 form または null (両形態共通) のエントリのみを対象とし、
    Role を 主色 → 補助色 → 差し色 → 副色 の順に並べる。

    `ColorPalette` を持たないレコードでは `ai_hints.common.palette_priority`
    (上流で ColorPalette から機械導出される 3 スロット) へフォールバックする。
    """
    db_record = record.get("db_record") or {}
    data = record.get("data") or {}
    palette = db_record.get("ColorPalette") or data.get("ColorPalette")

    entries: list[dict[str, Any]] = []
    if isinstance(palette, list):
        for entry in palette:
            if not isinstance(entry, dict):
                continue
            entry_formation = entry.get("Formation")
            if entry_formation is not None and entry_formation != form:
                continue
            hex_code = str(entry.get("Hex") or "").strip()
            if not _HEXCODE_RE.match(hex_code):
                continue
            role = str(entry.get("Role") or "")
            applies_to = [
                _BODY_PART_LABELS.get(str(p), _hashtag_fallback_label(str(p)))
                for p in (entry.get("AppliesTo") or [])
                if str(p).strip()
            ]
            entries.append(
                {
                    "role": role,
                    "role_ja": _COLOR_ROLE_LABELS.get(role, _hashtag_fallback_label(role)),
                    "hex": hex_code.upper(),
                    "name": str(entry.get("ColorName_EN") or entry.get("ColorName_JP") or "").strip(),
                    "applies_to": applies_to,
                    "note": str(entry.get("Note_EN") or entry.get("Note_JP") or "").strip(),
                }
            )

    if entries:
        def _sort_key(item: dict[str, Any]) -> int:
            role = item["role"]
            return _COLOR_ROLE_ORDER.index(role) if role in _COLOR_ROLE_ORDER else len(
                _COLOR_ROLE_ORDER
            )

        entries.sort(key=_sort_key)
        sub = [e for e in entries if e["role"] == "#ColorRole_Sub"]
        if len(sub) > _COLOR_PALETTE_SUB_LIMIT:
            keep = {id(e) for e in sub[:_COLOR_PALETTE_SUB_LIMIT]}
            entries = [
                e for e in entries if e["role"] != "#ColorRole_Sub" or id(e) in keep
            ]
        return entries

    # フォールバック: ColorPalette 未整備のレコード / 作品向け。
    common = (record.get("ai_hints") or {}).get("common") or {}
    priority = common.get("palette_priority") or {}
    for slot, role in (
        ("primary", "#ColorRole_Primary"),
        ("secondary", "#ColorRole_Secondary"),
        ("accent", "#ColorRole_Accent"),
    ):
        hex_code = str(priority.get(slot) or "").strip()
        if not _HEXCODE_RE.match(hex_code):
            continue
        entries.append(
            {
                "role": role,
                "role_ja": _COLOR_ROLE_LABELS[role],
                "hex": hex_code.upper(),
                "name": "",
                "applies_to": [],
                "note": "",
            }
        )
    return entries


def _format_color_palette_lines(entries: list[dict[str, Any]]) -> list[str]:
    """配色エントリを `- 主色 #FF8682 (coral) : chest, hair` 形式の行へ整形する。"""
    lines: list[str] = []
    for entry in entries:
        line = f"- {entry['role_ja']} {entry['hex']}"
        if entry["name"]:
            line += f" ({entry['name']})"
        if entry["applies_to"]:
            line += f" : {', '.join(entry['applies_to'])}"
        if entry["note"]:
            line += f" — {entry['note']}"
        lines.append(line)
    return lines


def _build_color_palette_block(record: dict[str, Any], form: str) -> str:
    """`[配色仕様]` プロンプトブロックを生成する。配色が無ければ空文字。

    HEX は DB の実測値 (作者が設定画に描いたカラーチップ) であり、参照画像と同じ
    配色を指す。両者が食い違って見える場合は参照画像を優先させる (印刷・撮影差で
    HEX がわずかにずれることがあるため、色相の指針として使わせる)。
    """
    entries = extract_color_palette(record, form)
    if not entries:
        return ""
    body = "\n".join(_format_color_palette_lines(entries))
    return (
        "[配色仕様 (DB実測値・遵守すること)]\n"
        f"{body}\n"
        "- 上記の色相・明度をキャラクターの該当部位へ忠実に適用すること\n"
        "- 参照画像の配色と矛盾して見える場合は参照画像を優先すること\n"
    )


@dataclass(frozen=True)
class _AmbiguousFieldSpec:
    """`#DictIndex_withAbout[]` 的な複数候補リストを持ちうるフィールドの宣言。

    候補は `[{"value":..., "about_JP":..., "about_EN":...}, ...]` 形で、
    シーン文脈に応じて1つを選ぶ意味を持つもの限定（例: RaceType, Height_cm）。
    Weight_kg のような「基本値+加算内訳」は意味が異なるためここには含めない。
    """

    field_name: str
    label_ja: str
    forms: tuple[str, ...]
    render: Callable[[Any], str] = str


_AMBIGUOUS_FIELD_SPECS: tuple[_AmbiguousFieldSpec, ...] = (
    _AmbiguousFieldSpec("RaceType", "種別", ("humanoid",)),
    _AmbiguousFieldSpec(
        "Height_cm", "身長", ("humanoid",),
        render=lambda v: f"{v}cm" if v not in (None, "") else "",
    ),
)

_AMBIGUOUS_FIELD_LLM_SYSTEM_PROMPT = (
    "あなたはナンバーテールズシリーズの設定に精通したアシスタントです。"
    "あるフィールドには複数の候補があり、各候補には value（識別値）と "
    "about_JP / about_EN（その候補が指す状況の説明）が付いています。"
    "与えられた『シーン説明』を読み、そのシーンで実際に採用すべき候補を1つだけ選んでください。\n"
    "- シーン説明が『完成形として』『目標とする姿』『〜モードで』のように "
    "候補の about_JP/about_EN が示す非日常的・限定的な状態を明示的に示唆している場合は、その候補を選ぶ。\n"
    "- シーン説明がそのような示唆を含まない場合は、"
    "『現状』『現在』『実際』『通常』のように既定・平常の状態を示す候補を選ぶこと。"
    "どの候補が既定かは about_JP/about_EN の文面の意味から判断すること"
    "（配列内の並び順には依存しないこと）。\n"
    "出力は次の JSON のみ、他のテキストは一切含めないこと:\n"
    '{"value": "<選んだ候補の value を文字列化したもの>", "reasoning": "<30文字程度の日本語で選定理由>"}'
)


def _strip_json_fence(raw: str) -> str:
    """```json フェンス除去 + 最初/最後の括弧位置で切り出す。

    natural_parser._strip_markdown_json と同型だが、pipeline → utils の
    逆依存を避けるためここにローカル複製する。
    """
    text = re.sub(r"^```(?:json|JSON)?\s*", "", raw.strip(), flags=re.MULTILINE)
    text = re.sub(r"\s*```$", "", text, flags=re.MULTILINE).strip()
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start : end + 1]
    return text


@lru_cache(maxsize=256)
def _llm_pick_candidate_value(
    candidate_sig: tuple[tuple[str, str, str], ...], scene: str
) -> tuple[str, str, str]:
    """候補シグネチャ + シーン文から (value文字列, source, reasoning) を返す。

    candidate_sig は ((value文字列, about_JP, about_EN), ...)。OpenAI → Gemini の順に
    フォールバックし、両方失敗/不一致なら最後の候補を返す（実データ上、既定候補は
    末尾に来る傾向がある）。例外は投げない（画像生成を絶対にブロックしない）。
    """
    candidates_json = json.dumps(
        [{"value": v, "about_JP": jp, "about_EN": en} for v, jp, en in candidate_sig],
        ensure_ascii=False,
    )
    user_message = f"シーン説明: {scene or '(指定なし)'}\n\n候補:\n{candidates_json}"

    def _try_openai() -> str | None:
        try:
            from openai import OpenAI
        except ImportError:
            return None
        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            return None
        try:
            client = OpenAI(api_key=api_key)
            resp = client.chat.completions.create(
                model=os.environ.get("GPT_MODEL", "gpt-4o"),
                messages=[
                    {"role": "system", "content": _AMBIGUOUS_FIELD_LLM_SYSTEM_PROMPT},
                    {"role": "user", "content": user_message},
                ],
                max_completion_tokens=200,
            )
            return resp.choices[0].message.content or ""
        except Exception as err:
            print(f"[WARN] 曖昧フィールド解決 (OpenAI) に失敗: {err}")
            return None

    def _try_gemini() -> str | None:
        try:
            from google.genai import types as genai_types
            from src.utils.gemini_text import text_client
        except ImportError:
            return None
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            return None
        try:
            client = text_client(api_key, "ambiguous_field")
            resp = client.models.generate_content(
                model=os.environ.get("GEMINI_TEXT_MODEL", "gemini-2.5-flash-lite"),
                contents=user_message,
                config=genai_types.GenerateContentConfig(
                    system_instruction=_AMBIGUOUS_FIELD_LLM_SYSTEM_PROMPT,
                    max_output_tokens=200,
                ),
            )
            return resp.text or ""
        except Exception as err:
            print(f"[WARN] 曖昧フィールド解決 (Gemini) に失敗: {err}")
            return None

    raw = _try_openai()
    source = "llm_openai"
    if not raw:
        raw = _try_gemini()
        source = "llm_gemini"
    if raw:
        try:
            parsed = json.loads(_strip_json_fence(raw))
            picked = str(parsed.get("value") or "").strip()
            reasoning = str(parsed.get("reasoning") or "").strip()
            valid_values = {v for v, _, _ in candidate_sig}
            if picked in valid_values:
                return picked, source, reasoning
        except Exception as err:
            print(f"[WARN] 曖昧フィールド解決 応答パースに失敗: {err}")

    fallback_value = candidate_sig[-1][0] if candidate_sig else ""
    return fallback_value, "fallback_last", "LLM解決に失敗/不一致のため最後の候補を使用"


def _match_field_override(override: str, candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
    needle = override.strip().lower()
    if not needle:
        return None
    for c in candidates:  # 1st pass: value の完全一致
        if str(c.get("value") if c.get("value") is not None else "").strip().lower() == needle:
            return c
    for c in candidates:  # 2nd pass: value/about_JP/about_EN の部分一致
        haystacks = (c.get("value"), c.get("about_JP"), c.get("about_EN"))
        if any(needle in str(h).lower() for h in haystacks if h is not None):
            return c
    return None


def _resolve_ambiguous_field(
    record: dict[str, Any], field_name: str, scene: str = "", override: str = "", *, resolve_llm: bool = True
) -> dict[str, Any]:
    """曖昧フィールド (`_AMBIGUOUS_FIELD_SPECS` 対象) の値を解決する。

    戻り値は常にこの形: {"value": Any, "source": str, "reasoning": str, "candidates": list[dict]}
    source ∈ {"plain_value","empty","single_candidate",
              "override_matched","override_verbatim",
              "llm_openai","llm_gemini","fallback_last"}
    """
    _data_src = record.get("data") or {}
    _db_src = record.get("db_record") or {}
    raw = _data_src.get(field_name)
    if raw in (None, ""):
        raw = _db_src.get(field_name)

    if isinstance(raw, dict):
        # 非公開マスク (例: {"hideText": "非公開"}、Weight_kg 等の同系フィールドで実例あり)
        # や単一候補が dict のままのケース。str() で repr を漏らさないよう安全に取り出す。
        if "hideText" in raw:
            return {"value": str(raw.get("hideText") or "").strip(), "source": "plain_value", "reasoning": "", "candidates": []}
        if "value" in raw:
            return {"value": raw.get("value"), "source": "plain_value", "reasoning": "", "candidates": []}
        return {"value": "", "source": "empty", "reasoning": "", "candidates": []}

    if not isinstance(raw, list):
        return {"value": raw if raw not in (None, "") else "", "source": "plain_value", "reasoning": "", "candidates": []}

    candidates = [c for c in raw if isinstance(c, dict) and c.get("value") is not None]
    if not candidates:
        return {"value": "", "source": "empty", "reasoning": "", "candidates": []}

    override = (override or "").strip()
    if override:
        matched = _match_field_override(override, candidates)
        if matched:
            return {
                "value": matched.get("value"),
                "source": "override_matched",
                "reasoning": f"override='{override}' matched candidate",
                "candidates": candidates,
            }
        return {
            "value": override,
            "source": "override_verbatim",
            "reasoning": f"override='{override}' matched no candidate; used verbatim",
            "candidates": candidates,
        }

    if len(candidates) == 1:
        return {"value": candidates[0].get("value"), "source": "single_candidate", "reasoning": "", "candidates": candidates}
    if not resolve_llm:
        return {"value": "", "source": "unresolved", "reasoning": "", "candidates": candidates}

    candidate_sig = tuple(
        (str(c.get("value")), str(c.get("about_JP") or ""), str(c.get("about_EN") or ""))
        for c in candidates
    )
    picked_str, source, reasoning = _llm_pick_candidate_value(candidate_sig, scene.strip())
    picked_candidate = next((c for c in candidates if str(c.get("value")) == picked_str), None)
    value = picked_candidate.get("value") if picked_candidate is not None else picked_str
    return {"value": value, "source": source, "reasoning": reasoning, "candidates": candidates}


def describe_ambiguous_field_resolutions(
    record: dict[str, Any],
    form: str,
    scene: str = "",
    field_overrides: dict[str, str] | None = None,
    *,
    resolve_llm: bool = True,
) -> dict[str, dict[str, Any]]:
    """`form` に該当する曖昧フィールドの解決結果をまとめて返す（ログ/対話UI/プロンプト整形の共通入口）。

    そもそも曖昧でないフィールド（単純値 or 空）は結果から除外する。
    `_resolve_ambiguous_field` は `lru_cache` 経由の LLM 呼び出しを含むため、
    同一 (record, scene, override) の組み合わせに対して複数回呼んでも実質無料。
    """
    if not isinstance(record, dict):
        return {}
    overrides = field_overrides or {}
    results: dict[str, dict[str, Any]] = {}
    for spec in _AMBIGUOUS_FIELD_SPECS:
        if form not in spec.forms:
            continue
        info = _resolve_ambiguous_field(
            record, spec.field_name, scene=scene, override=overrides.get(spec.field_name, ""),
            resolve_llm=resolve_llm,
        )
        if info["source"] in ("plain_value", "empty"):
            continue
        results[spec.field_name] = info
    return results


def _build_form_common_dataset_block(
    form: str, record: dict[str, Any] | None = None, scene: str = "", field_overrides: dict[str, str] | None = None,
    *, resolve_llm: bool = True,
) -> str:
    """共通形態データセットの要点をプロンプト用テキストとして返す。

    `record["db_record"]` がある場合は、原典DB起源の不変属性（TailsUnit / RaceType / FormalName）を
    差し込んで形態表現のぶれを抑える。

    作品キーは ``record["work_key"]`` から取得し、対応する
    ``_ideas/form_common_datasets/<work>.json`` を読み込む。
    """
    work_key = "#Works_NumberTales"
    if isinstance(record, dict):
        candidate = record.get("work_key")
        if isinstance(candidate, str) and candidate.strip():
            work_key = candidate.strip()

    dataset = _load_form_common_dataset(work_key)
    forms = dataset.get("forms") or {}
    profile = forms.get(form) if isinstance(forms, dict) else None
    if not isinstance(profile, dict):
        profile = {}

    definition_ja = str(profile.get("definition_ja") or "").strip()
    definition_en = str(profile.get("definition_en") or "").strip()
    surface_ja = str(profile.get("surface_description_ja") or "").strip()
    surface_en = str(profile.get("surface_description_en") or "").strip()
    silhouette_ja = str(profile.get("silhouette_summary_ja") or "").strip()
    silhouette_en = str(profile.get("silhouette_summary_en") or "").strip()
    shape_keywords = ", ".join(profile.get("required_shape_keywords") or [])
    disallow_keywords = ", ".join(profile.get("disallow_cross_form_keywords") or [])
    common_equipment = ", ".join(profile.get("common_equipment") or [])
    texture_traits = ", ".join(profile.get("texture_traits") or [])
    function_traits = ", ".join(profile.get("function_traits") or [])

    db_lines: list[str] = []
    # 識別モチーフ(en) は両形態で有効（DB 側で形態別に設計済み、AppearanceDetail経由）。
    if isinstance(record, dict):
        motif_en_tags = _extract_identity_motif_en(record, form)
        if motif_en_tags:
            db_lines.append(f"- DB原典/識別モチーフ(en): {', '.join(motif_en_tags)}")

    # TailsUnit / RaceType / FormalName は humanoid 形態でのみ注入する。
    # corefolder に TailsUnit（尾の本数・構造）を注入すると球体型への枝分かれシッポを誘発するため出力しない。
    if form == "humanoid" and isinstance(record, dict):
        # record["data"]（manifest 由来）を優先し、なければ db_record（CreationsDBClient 由来）を使う。
        _data_src = record.get("data") or {}
        _db_src = record.get("db_record") or {}
        _tails_unit_struct_jp, _tails_unit_struct_en = _extract_tails_unit_texts(record)
        tails_unit_en = str(_data_src.get("TailsUnit_EN") or _db_src.get("TailsUnit_EN") or "").strip()
        if not tails_unit_en:
            tails_unit_en = _tails_unit_struct_en or _extract_tails_unit_en_from_appearance_detail(record)
        tails_unit = str(_data_src.get("TailsUnit_JP") or _db_src.get("TailsUnit_JP") or "").strip()
        if not tails_unit:
            tails_unit = _tails_unit_struct_jp
        formal_name = str(_data_src.get("FormalName_JP") or _data_src.get("FormalName") or _db_src.get("FormalName_JP") or _db_src.get("FormalName") or "").strip()
        formal_name_en = str(_data_src.get("FormalName_EN") or _db_src.get("FormalName_EN") or "").strip()
        if tails_unit_en:
            db_lines.append(f"- DB原典/尾の構造(en): {tails_unit_en}")
        elif tails_unit:
            db_lines.append(f"- DB原典/尾の構造: {tails_unit}")
        for hint in _tail_structure_hints_en(record):
            db_lines.append(f"- DB原典/尾の立体解釈(en): {hint}")

        # RaceType / Height_cm 等は _AMBIGUOUS_FIELD_SPECS レジストリ経由で解決する。
        # ほとんどのキャラは単純文字列（plain_value）だが、その場合もそのまま出力する
        # （describe_ambiguous_field_resolutions はログ/対話UI用に「曖昧なフィールドのみ」
        # を返す別用途の関数なのでここでは使わない — 単純文字列を除外してしまうため）。
        _overrides = field_overrides or {}
        for spec in _AMBIGUOUS_FIELD_SPECS:
            if form not in spec.forms:
                continue
            info = _resolve_ambiguous_field(
                record, spec.field_name, scene=scene, override=_overrides.get(spec.field_name, ""),
                resolve_llm=resolve_llm,
            )
            if info["source"] == "unresolved":
                options = " / ".join(str(c.get("value")) for c in info["candidates"])
                db_lines.append(f"- DB原典/{spec.label_ja} (未選択候補): {options}")
                continue
            if info["source"] == "empty":
                continue
            rendered = spec.render(info.get("value"))
            if rendered:
                db_lines.append(f"- DB原典/{spec.label_ja}: {rendered}")

        if formal_name:
            db_lines.append(f"- DB原典/正式名: {formal_name}")
        if formal_name_en:
            db_lines.append(f"- DB原典/正式名(en): {formal_name_en}")

    db_block = ("\n" + "\n".join(db_lines)) if db_lines else ""

    has_any_content = any([
        definition_ja, definition_en,
        surface_ja, surface_en,
        silhouette_ja, silhouette_en,
        shape_keywords, disallow_keywords,
        common_equipment, texture_traits, function_traits,
        db_block,
    ])
    if not has_any_content:
        return ""

    lines: list[str] = ["[形態共通データセット]"]
    lines.append(f"- 定義(ja): {definition_ja or '(なし)'}")
    lines.append(f"- 定義(en): {definition_en or '(なし)'}")
    if surface_ja or surface_en:
        lines.append(f"- 表面/質感(ja): {surface_ja or '(なし)'}")
        lines.append(f"- 表面/質感(en): {surface_en or '(なし)'}")
    if silhouette_ja or silhouette_en:
        lines.append(f"- シルエット要約(ja): {silhouette_ja or '(なし)'}")
        lines.append(f"- シルエット要約(en): {silhouette_en or '(なし)'}")
    if common_equipment:
        lines.append(f"- 共通装備/付属要素: {common_equipment}")
    if texture_traits:
        lines.append(f"- 質感特徴: {texture_traits}")
    if function_traits:
        lines.append(f"- 機能/振る舞い: {function_traits}")
    lines.append(f"- 必須形状キーワード: {shape_keywords or '(なし)'}")
    lines.append(f"- 形態混入の禁止キーワード: {disallow_keywords or '(なし)'}")
    if db_block:
        lines.append(db_block.lstrip("\n"))

    return "\n".join(lines)


def build_novelai_prompt(record: dict[str, Any], form: str = "corefolder") -> dict[str, str]:
    """NovelAI / Stable Diffusion 用のポジティブ・ネガティブプロンプトを返す。"""
    hints = generation_ai_hints(record)
    form_data = (hints.get("forms") or {}).get(form) or {}
    return {
        "positive": form_data.get("prompt_export", ""),
        "negative": form_data.get("negative_prompt_export", ""),
    }


def build_dalle_prompt(
    record: dict[str, Any],
    form: str = "corefolder",
    scene: str = "",
    style: str = "",
    composition: str = "",
    background: str = "",
    revisions: list[str] | tuple[str, ...] | None = None,
    field_overrides: dict[str, str] | None = None,
) -> str:
    """DALL-E / ChatGPT 用の自然文プロンプトを返す。"""
    hints = generation_ai_hints(record)
    common = hints.get("common") or {}
    form_data = (hints.get("forms") or {}).get(form) or {}
    references = collect_reference_images(record, form=form)

    identity_tags = ", ".join(common.get("identity_tags") or [])
    immutable_traits = ", ".join(
        _filter_immutable_traits_by_form(common.get("immutable_traits") or [], form)
    )
    form_tags = ", ".join(form_data.get("form_tags") or [])
    form_silhouette_body, form_silhouette_attached = _extract_silhouette_notes_for_prompt(
        form_data, form
    )
    form_immutable_constraints = [
        str(x).strip() for x in (form_data.get("immutable_constraints") or []) if str(x).strip()
    ]
    form_negative_keywords = [
        str(x).strip() for x in (form_data.get("negative_keywords") or []) if str(x).strip()
    ]
    extra_negative_items: list[str] = []
    if form == "corefolder":
        extra_negative_items.extend(
            [
                "full humanoid body",
                "human arms",
                "human legs",
            ]
        )
    else:
        extra_negative_items.extend(body_negatives(record))
    negative_parts = [
        *(form_data.get("negative_visuals") or []),
        *form_negative_keywords,
        *extra_negative_items,
    ]
    negative_visuals = ", ".join(negative_parts)
    from src.utils import reference_allowlist

    ref_urls = ", ".join(url for url in references["urls"] if reference_allowlist.allowed_url(url))
    if form == "corefolder" and not form_data.get("ai_tags"):
        current_form_description = _sanitize_corefolder_form_description(
            form_data.get("natural_language_description", "")
        )
    else:
        current_form_description = _sanitize_natural_language_description(
            form_data.get("natural_language_description", "")
        )
    if "TODO:" in current_form_description:
        _num_val = (record.get("data") or {}).get("Num")
        _num_tok = str(_num_val).strip() if _num_val is not None else ""
        _num_clause = f" with the number '{_num_tok}' marked" if _num_tok else ""
        if form == "corefolder":
            current_form_description = f"Corefolder form: a spherical cushion-like body{_num_clause}."
        else:
            current_form_description = f"Humanoid form: a humanoid character{_num_clause}."
    if form == "corefolder":
        current_form_description += (
            " Keep a compact spherical corefolder silhouette,"
            " with no humanoid torso and no human limbs."
        )
    form_common_block = _build_form_common_dataset_block(form, record, scene=scene, field_overrides=field_overrides)
    if form == "corefolder":
        form_lock = (
            "- corefolder 形態として描く\n"
            "- humanoid 形態由来の要素は一切混入しない\n"
            "- 装備・衣装の識別要素を省略しない\n"
            "- 人型の腕・手・脚・足を描かない（非人型のコアフォルダ体型を維持）"
        )
    else:
        form_lock = (
            "- humanoid 形態として描く\n"
            "- corefolder 装備を混入しない\n"
            "- 私服寄りの表現を優先する\n"
            "- 腕は必ず 2 本、手は 2 つ（余分な腕・手を描かない）"
        )
    if form_immutable_constraints:
        form_lock += "\n" + "\n".join(
            f"- {item}" for item in form_immutable_constraints
        )

    current_outfit_features = form_data.get("outfit_features", []) or []
    if form == "corefolder":
        current_outfit_features = _filter_corefolder_outfit_features(
            list(current_outfit_features)
        )
    current_outfit_dalle = ", ".join(current_outfit_features)
    silhouette_raw = common.get("silhouette_features", []) or []
    silhouette_features = ", ".join(silhouette_raw)
    current_focus_lines: list[str] = []
    if current_outfit_dalle:
        current_focus_lines.append(f"- 衣装: {current_outfit_dalle}")
    # silhouette_features (髪型・瞳色など) は humanoid 形態でのみ有効。
    # corefolder (球体型・髪なし) に「ポニーテールのブロンド髪」を指示すると矛盾するため出さない。
    if form == "humanoid" and silhouette_features:
        current_focus_lines.append(f"- シルエット (形態によらず固定): {silhouette_features}")
    # corefolder でも 瞳色・耳・尾などの「顔/種別記号」は保持したいときだけ抽出して注入。
    if form == "corefolder":
        face_features = _extract_face_features_for_corefolder(list(silhouette_raw))
        if face_features:
            current_focus_lines.append(
                f"- 顔/種別記号 (保持): {', '.join(face_features)}"
            )
    if form_silhouette_body:
        current_focus_lines.append(
            "- 形状補足 (body): " + "; ".join(form_silhouette_body)
        )
    if form_silhouette_attached:
        current_focus_lines.append(
            "- 装着アクセサリ (attached): " + "; ".join(form_silhouette_attached)
        )
    current_focus_block = (
        "[現在形態の重点要素]\n" + "\n".join(current_focus_lines) + "\n\n"
        if current_focus_lines
        else ""
    )

    # 別形態由来のセクションは「抽象表現」のみとし、具体的な衣装単語をプロンプトに露出しない。
    # （拡散モデルは否定語より「具体名のチラ見せ」に引きずられやすいため）
    if form == "corefolder":
        cross_form_block = "- 対象形態の AIHints にない humanoid 衣装・人型体型を混入しない"
    else:
        cross_form_block = "- corefolder 形態由来の球体コア・ハーネス・フードを一切混入しない"
    if not _is_numbertales(record):
        form_lock, cross_form_block = other_work_form_lock(record), "- (なし)"

    # シーン指定・作風ヒントを末尾に付け足す。
    variation_block_text = _build_variation_block(
        scene=scene, style=style, composition=composition, background=background
    )
    scene_block = ("\n\n" + variation_block_text) if variation_block_text else ""
    art_style_block = _build_preferred_art_style_block(record)
    number_print_block = _build_number_print_block(record, form)
    number_print_section = (number_print_block + "\n\n") if number_print_block else ""
    revision_block_text = _build_revision_block(revisions)
    revision_section = (revision_block_text + "\n\n") if revision_block_text else ""
    color_palette_block = _build_color_palette_block(record, form)
    color_palette_section = (color_palette_block + "\n") if color_palette_block else ""

    # [素体特徴] — manifest が空なら db_record["AIHints"] → silhouette_features の順でフォールバック
    _body_nld = _sanitize_natural_language_description(common.get('natural_language_description', ''))
    if not _body_nld and not form_data.get("ai_tags"):
        _db_ai_common = ((record.get("db_record") or {}).get("AIHints") or {}).get("common") or {}
        _body_nld = _sanitize_natural_language_description(_db_ai_common.get('natural_language_description', ''))
    if not _body_nld:
        _sf = common.get('silhouette_features') or []
        if _sf:
            _body_nld = "Visual features: " + ", ".join(str(s) for s in _sf[:6] if s)

    return (
        "このキャラクターを描いてください。\n\n"
        f"{IMAGE_TEXT_POLICY}\n"
        f"{revision_section}"
        "[参照画像]\n"
        f"- 可能であれば以下の既存画像も参照してください。\n"
        f"- URL: {ref_urls or '(なし)'}\n"
        "- ローカル画像は添付される前提です。\n\n"
        f"[素体特徴]\n{_body_nld}\n\n"
        f"[今回の姿]\n{current_form_description}\n\n"
        f"{number_print_section}"
        f"{build_appearance_detail_block(record, form)}"
        f"[形態固定ルール]\n{form_lock}\n\n"
        f"[識別記号 (必ず満たしてください)]\n"
        f"- {identity_tags}\n"
        f"- {immutable_traits}\n"
        f"- {form_tags}\n\n"
        f"{color_palette_section}"
        f"{current_focus_block}"
        f"{form_common_block}\n\n"
        f"[混入禁止 (別形態由来)]\n{cross_form_block}\n\n"
        f"[避けるべき要素]\n{negative_visuals}"
        f"{art_style_block}"
        f"{scene_block}\n\n"
        f"{IMAGE_TEXT_POLICY}"
    )


def build_gemini_prompt(
    record: dict[str, Any],
    form: str = "corefolder",
    scene: str = "",
    style: str = "",
    composition: str = "",
    background: str = "",
    revisions: list[str] | tuple[str, ...] | None = None,
    field_overrides: dict[str, str] | None = None,
    resolve_llm: bool = True,
) -> dict[str, Any]:
    """Gemini / Imagen 用のプロンプトと参照画像 URL を返す。"""
    hints = generation_ai_hints(record)
    common = hints.get("common") or {}
    form_data = (hints.get("forms") or {}).get(form) or {}
    references = collect_reference_images(record, form=form)

    color_palette_block = _build_color_palette_block(record, form)
    color_palette_section = (color_palette_block + "\n") if color_palette_block else ""
    identity_tags = ", ".join(common.get("identity_tags") or [])
    form_tags = ", ".join(form_data.get("form_tags") or [])
    form_silhouette_body, form_silhouette_attached = _extract_silhouette_notes_for_prompt(
        form_data, form
    )
    form_immutable_constraints = [
        str(x).strip() for x in (form_data.get("immutable_constraints") or []) if str(x).strip()
    ]
    form_negative_keywords = [
        str(x).strip() for x in (form_data.get("negative_keywords") or []) if str(x).strip()
    ]
    current_outfit_features = form_data.get("outfit_features") or []
    if form == "corefolder":
        current_outfit_features = _filter_corefolder_outfit_features(
            list(current_outfit_features)
        )
    current_outfit = ", ".join(current_outfit_features)
    extra_negative_items: list[str] = []
    if form == "corefolder":
        extra_negative_items.extend(
            [
                "full humanoid body",
                "human arms",
                "human legs",
            ]
        )
    else:
        extra_negative_items.extend(body_negatives(record))
    current_negative = ", ".join(
        [
            *(form_data.get("negative_visuals") or []),
            *form_negative_keywords,
            *extra_negative_items,
        ]
    )
    from src.utils import reference_allowlist

    approved_urls = [url for url in references["urls"] if reference_allowlist.allowed_url(url)]
    ref_urls = "\n".join(f"- {url}" for url in approved_urls)
    if form == "corefolder" and not form_data.get("ai_tags"):
        current_form_description = _sanitize_corefolder_form_description(
            form_data.get("natural_language_description", "")
        )
    else:
        current_form_description = _sanitize_natural_language_description(
            form_data.get("natural_language_description", "")
        )
    if "TODO:" in current_form_description:
        _num_val = (record.get("data") or {}).get("Num")
        _num_tok = str(_num_val).strip() if _num_val is not None else ""
        _num_clause = f" with the number '{_num_tok}' marked" if _num_tok else ""
        if form == "corefolder":
            current_form_description = f"Corefolder form: a spherical cushion-like body{_num_clause}."
        else:
            current_form_description = f"Humanoid form: a humanoid character{_num_clause}."
    if form == "corefolder":
        current_form_description += (
            " Keep a compact spherical corefolder silhouette,"
            " with no humanoid torso and no human limbs."
        )
    form_common_block = _build_form_common_dataset_block(
        form, record, scene=scene, field_overrides=field_overrides, resolve_llm=resolve_llm,
    )

    if form == "corefolder":
        identity_items = ("固有アクセサリ" if form_without_number(record, form)
                          else "番号マーキング・固有アクセサリ")
        form_lock = (
            "- 必ず corefolder 形態として描くこと\n"
            f"- 球体シルエットと識別要素（{identity_items}）を明確に保持すること\n"
            "- humanoid 形態由来の要素に一切寄せないこと\n"
            "- 人型の腕・手・脚・足を描かないこと（非人型シルエットを維持）"
        )
        cross_form_block = "- 対象形態の AIHints にない humanoid 衣装・人型体型を混入しない"
    else:
        form_lock = (
            "- 必ず humanoid 形態として描くこと\n"
            "- corefolder 装備（harness/hoodie）を混入させないこと\n"
            "- 私服寄りの humanoid 表現を優先すること\n"
            "- 腕は 2 本、手は 2 つで固定し、余分な腕を描かないこと"
        )
        cross_form_block = "- corefolder 形態由来の球体コア・ハーネス・フードを一切混入しない"
    if form_immutable_constraints:
        form_lock += "\n" + "\n".join(
            f"- {item}" for item in form_immutable_constraints
        )
    if not _is_numbertales(record):
        form_lock, cross_form_block = other_work_form_lock(record), "- (なし)"

    # corefolder では「[シルエット特徴]」ブロック (共通 silhouette 由来の髪型・ポニーテール) を出さない。
    # ただし瞳色・耳・尾など「顔/種別記号」は corefolder でも保持したいため、抽出して別ブロックに記載しわも衡とる。
    silhouette_raw = common.get("silhouette_features", []) or []
    if form == "humanoid":
        silhouette_block = (
            "[シルエット特徴 (形態によらず固定)]\n"
            f"- {', '.join(silhouette_raw) or '(なし)'}\n\n"
        )
    else:
        face_features = _extract_face_features_for_corefolder(list(silhouette_raw))
        if face_features:
            silhouette_block = (
                "[顔/種別記号 (corefolder でも保持)]\n"
                f"- {', '.join(face_features)}\n\n"
            )
        else:
            silhouette_block = ""

    # 現在形態の重点要素 ブロックは、フィルタ後の要素が有る場合のみ出す。
    focus_lines: list[str] = []
    if current_outfit:
        focus_lines.append(current_outfit)
    if form_silhouette_body:
        focus_lines.append(
            "形状補足 (body): " + "; ".join(form_silhouette_body)
        )
    if form_silhouette_attached:
        focus_lines.append(
            "装着アクセサリ (attached): " + "; ".join(form_silhouette_attached)
        )
    if focus_lines:
        current_focus_block = "[現在形態の重点要素]\n" + "\n".join(
            f"- {line}" for line in focus_lines
        ) + "\n\n"
    else:
        current_focus_block = ""

    # シーン指定・作風ヒントを末尾に付け足す。
    variation_block_text = _build_variation_block(
        scene=scene, style=style, composition=composition, background=background
    )
    scene_block = ("\n" + variation_block_text + "\n") if variation_block_text else ""
    art_style_block = _build_preferred_art_style_block(record)
    number_print_block = _build_number_print_block(record, form)
    number_print_section = (number_print_block + "\n\n") if number_print_block else ""
    revision_block_text = _build_revision_block(revisions)
    revision_section = (revision_block_text + "\n\n") if revision_block_text else ""

    # [素体特徴] — manifest が空なら db_record["AIHints"] → silhouette_features の順でフォールバック
    _body_nld = _sanitize_natural_language_description(common.get('natural_language_description', ''))
    if not _body_nld and not form_data.get("ai_tags"):
        _db_ai_common = ((record.get("db_record") or {}).get("AIHints") or {}).get("common") or {}
        _body_nld = _sanitize_natural_language_description(_db_ai_common.get('natural_language_description', ''))
    if not _body_nld:
        _sf = common.get('silhouette_features') or []
        if _sf:
            _body_nld = "Visual features: " + ", ".join(str(s) for s in _sf[:6] if s)

    prompt = (
        "以下の参照画像と同じキャラクターを、別のポーズで描いてください。\n\n"
        f"{IMAGE_TEXT_POLICY}\n"
        f"{revision_section}"
        f"[参照画像URL]\n{ref_urls or '- (なし)'}\n\n"
        "[参照画像ローカル]\n- ローカル画像はAPIリクエスト時に添付されます。\n\n"
        f"[素体特徴]\n{_body_nld}\n\n"
        f"[今回の姿]\n{current_form_description}\n\n"
        f"{number_print_section}"
        f"{build_appearance_detail_block(record, form)}"
        f"[形態固定ルール]\n{form_lock}\n\n"
        f"[識別記号 (必ず満たしてください)]\n"
        f"- {identity_tags}\n"
        f"- 不変属性: {', '.join(_filter_immutable_traits_by_form(common.get('immutable_traits') or [], form)) or '(なし)'}\n"
        f"- {form_tags}\n\n"
        f"{color_palette_section}"
        f"{silhouette_block}"
        f"{form_common_block}\n\n"
        f"{current_focus_block}"
        f"[混入禁止 (別形態由来)]\n{cross_form_block}\n\n"
        f"[避けるべき要素]\n{current_negative}\n\n"
        f"{art_style_block}"
        f"{scene_block}\n\n"
        f"{IMAGE_TEXT_POLICY}"
    )

    return {
        "prompt": prompt,
        "reference_image_url": approved_urls[0] if approved_urls else "",
        "reference_image_urls": approved_urls,
        "reference_local_paths": references["local_paths"],
    }


def get_local_image_paths(
    work_key: str = "#Works_NumberTales",
    image_index_path: str | None = None,
    creations_db_base: str | None = None,
    large_only: bool = False,
) -> list[str]:
    """image-index.json からローカル画像パスの一覧を返す。

    ``large_only=True`` で原寸相当 (``is_large_original_candidate`` = 長辺 1024px 以上) に絞る。
    LoRA 再学習の素材選別用 (GeneratorsAI#20 依頼4): 拡大学習を招く小サイズ素材
    (``arts/chattingArt/`` ・ ``attr/tailsUnit`` ・960px の ``design`` 等) をここで落とす。
    """
    # 2026-08-29: cwd 非依存化 (collect_reference_images と同じ理由)。
    if not creations_db_base:
        creations_db_base = str(_creations_db_repo_root())
    path = image_index_path or _image_index_path()
    with open(path, encoding="utf-8") as f:
        idx = json.load(f)

    entries = (idx.get("works") or {}).get(work_key, {}).get("images") or []
    paths: list[str] = []
    for entry in entries:
        rel = _index_entry_path(entry)
        if not rel:
            continue
        if large_only and not (
            isinstance(entry, dict) and entry.get("is_large_original_candidate")
        ):
            continue
        paths.append(str(Path(creations_db_base) / rel))
    return paths
