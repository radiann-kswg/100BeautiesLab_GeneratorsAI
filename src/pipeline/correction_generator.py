"""
pipeline/correction_generator.py — Stage 4: 違反特徴の除去 + 構図修正
Copyright © RadianN_kswg — CC BY-NC 4.0

Stage 3 のラフ5案を入力に、以下の2ステップで修正を行う:

  1. 分析 (OpenAI Vision / GENERATORS_VISION_MODEL):
     各ラフ画像をキャラクタースペックと照合し、
     「形態として存在しない特徴」「構図の破綻」を列挙する。
     検査できないラフは未確認として記録し、清書から除外する。

  2. 修正:
     - 軽度違反 (< _SEVERE_VIOLATION_THRESHOLD): gpt-image-1 images.edit で外科的 i2i 修正。
       OPENAI_CORRECTION_MODEL が gpt-image 以外か、失敗時は Gemini i2i にフォールバック（未設定は gpt-image）。
     - 重度違反 (≥ _SEVERE_VIOLATION_THRESHOLD): Gemini T2I でフル再生成 (形態リセット)。
     - 違反なし: pass-through。

出力: stage4_correct/ に修正済み画像を保存。
Stage 5 はここで生成された画像 (最大 5 枚) を受け取り、3 枚を仕上げる。
"""

from __future__ import annotations

import base64
import json
import os
import re
import sys
import time
from pathlib import Path

# 違反件数がこの値以上なら i2i ではなく T2I（フル再生成）に切り替える。
# i2i は元画像の構造を維持するため、全身humanoidのような根本的な形態誤りを
# 1回では修正しきれない。T2I にすることで形態をリセットする。
_SEVERE_VIOLATION_THRESHOLD = 3

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from beauty_review import laterality
from beauty_review.measure import measure
from beauty_review.mixing import mixed_issues, mixing_prompt
from src.utils.image_io import load_reference_bytes
from src.utils.dataset import (  # noqa: E402
    extract_color_palette,
    generation_ai_hints,
    IMAGE_TEXT_POLICY,
    _build_number_print_block,
    _format_color_palette_lines,
    form_number_marks,
    form_without_number,
    record_num,
)

_NUMBER_FIX_RE = re.compile(r"番号|数字|字形|number|digit|glyph|font", re.IGNORECASE)


def _number_block_if_targeted(record: dict, form: str, fixes: str) -> str:
    """i2i 最小修正は「それ以外は起点画像に忠実」が主眼。番号が修正対象のときだけ
    字形ブロックを足し、無関係な修正で番号を描き直させない。"""
    return _build_number_print_block(record, form) if _NUMBER_FIX_RE.search(fixes or "") else ""


def _identity_tags(record: dict, form: str, limit: int = 8) -> str:
    """維持させる識別要素の一覧。common だけでは種族の 1 語しか無いレコードがあるので
    (髪・瞳が形態別にだけ書かれている。CreationsDB #67)、その形態の体の特徴と付属物も足す。"""
    hints = generation_ai_hints(record)
    common = hints.get("common") or {}
    form_hints = (hints.get("forms") or {}).get(form) or {}
    if form_hints.get("ai_tags"):
        tags = [*(common.get("identity_tags") or []), *(common.get("immutable_traits") or []),
                *(form_hints.get("ai_tags") or [])]
    else:
        # ai_tags が未収録の旧レコードだけ、旧 silhouette_notes をフォールバックに使う。
        notes = form_hints.get("silhouette_notes") or {}
        tags = [*(common.get("identity_tags") or []), *(common.get("immutable_traits") or []),
                *(notes.get("body_description") or []), *(notes.get("attached_items") or [])]
    return ", ".join(list(dict.fromkeys(tag for tag in tags if isinstance(tag, str) and tag.strip()))[:limit])


_SIDE_PREFIXES = (*laterality.PREFIXES, "左右:", "左右：")
_NON_SHAPE_PREFIXES = (*_SIDE_PREFIXES, "左右：", "配色", "重複", "蛇足", "禁止事項", "番号")

# 尾の本数の食い違いを述べた指摘。当てるのは「尾の本数」、数に続く過不足（「1 本足りない」「3 本しかない」）、
# 原典の本数で言い切った比較（「設定は 8 本」）だけ。色・形・装飾の指摘（「尾の先端が 1 本しかオレンジでない」
# 「尾の丸みが足りない」「正典は 8 本とも白」）と、本数は合っていると述べた指摘は当てない。
# 当て損ねても従来どおり描き直すだけなので、迷う書き方は当てない側に倒す。
_TAIL_COUNT_RE = re.compile(
    r"(?:尾|しっぽ)(?:"
    r"[のは:：\s]{0,3}本数"
    r"|[^。]*?\d+\s*本\s*(?:しか\s*(?:ない|無い|なく|見え|描かれ|確認でき)|足りな|不足|余分|多い|少ない)"
    r"|[^。]*?(?:設定|原典|正典|公式)[^。、]*?\d+\s*本\s*(?:だが|ですが|なのに|に対し|のところ|のはず|[。、）)]|$)"
    r")")
# 尾の本数は合っていると述べた指摘（「尾の本数は 8 本で合っているが、先端の色が違う」）。
# 打ち消し（「合っていない」「一致しておらず」「一致しません」「設定どおりではない」）は除く
_NOT = r"(?:は|も)?(?:な|あり)"
_TAIL_COUNT_AGREES_RE = re.compile(
    r"(?:尾|しっぽ)[のは:：\s]{0,3}本数[^。]*?(?:"
    r"合って(?!(?:は|も)?(?:い|お)?(?:な|らず|りませ|ませ))"
    rf"|正し(?!く{_NOT})"
    r"|一致(?!(?:し(?:て(?:は|も)?(?:い|お)?)?|せ)?(?:な|らず|りませ|ませ|ず))"
    rf"|同じ(?!で{_NOT})"
    rf"|(?:設定|原典|正典|公式)(?:どおり|通り)(?!で{_NOT}))")
# 検査が本数以外の種類として書いた指摘（先頭か、人物名の直後の区分。final_review._category と同じ区分名）
_OTHER_CATEGORY_RE = re.compile(r"(?:^|[:：]\s*)(?:配色|蛇足|禁止事項|重複|取り違え|体数|番号|左右)\s*[:：]")
# 本数と一緒に色・形・位置や、尾以外の部位・小物・体数も述べた指摘（「尾の本数と形: 9 本あり、原典にある枝分かれがない」
# 「尾が 9 本で 1 本多い。指が 6 本ある」）。描き直しの対象に残す
_TAIL_OTHER_ASPECT_RE = re.compile(
    r"形(?!態)|色|模様|先端|枝分かれ|太さ|長さ|丸[みい]|位置|向き|左|右"
    r"|耳|髪|瞳|目|顔|口|鼻|眉|表情|衣装|服|番号|数字|ラベル|タグ"
    r"|手|指|腕|脚|(?<!不)足(?!り)|胴|翼|羽|角|爪|牙|ひげ|髭|首輪|リボン|帽子|靴|装飾|小物|アクセサリ|持ち物"
    r"|体数|\d\s*[体人]|背景|ポーズ")
# 指摘を句に分ける区切り。本数の話は句ごとに数の言葉（「9 本」「2 束」「本数」）を伴うので、数の言葉の無い句
# （「左耳も欠けている」「また首輪がない」）が 1 つでもあれば、本数だけの指摘ではないとみなす
_CLAUSE_SPLIT_RE = re.compile(r"[。、，,；;\n]|また|さらに|加えて|および|及び|ほか(?:に|、)|他に")
_COUNT_WORD_RE = re.compile(r"\d\s*[本束]|本数")
# 別の対象を足す言い回し（「ベルトも無い」「袖も足りない」）
_ALSO_RE = re.compile(r"も\s*(?:欠|無|な[いくかし]|違|異|足り|多|少|余)")
# 尾の本数の話に出てくる語。これ以外の漢字・カタカナ・英字の語（「ベルトが 1 本余分」の「ベルト」）が残る指摘は、
# 数の言葉があっても本数だけの指摘に数えない
_COUNT_VOCAB_RE = re.compile(
    r"尻尾|検査対象|過不足|本数|構成|上段|中段|下段|正典|原典|設定|公式|資料|対象|検査|清書|生成|画像|実際"
    r"|合計|全部|不足|余分|余計|過剰|超過|一致|確認|通り|[尾本束段計上下多少足合違異誤見描無欠]")
_OTHER_WORD_RE = re.compile(r"[A-Za-zＡ-Ｚａ-ｚァ-ヺー㐀-鿿々]")
# ひらがなの並びは、上の語や数字に続く助詞・活用として読めるものだけを通す。ひらがなで書いた別の物
# （「ひもが 1 本多い」「…しかなくひもがない」）を読み飛ばさないため。が・は・を・も は語や数字の直後だけ、
# 句の頭のひらがなは「この」「その」だけ
_KANA_RUN_RE = re.compile(r"[ぁ-ゖ]+")
_KANA_AFTER_RE = re.compile(r"[0-9０-９㐀-鿿々)）」』]")
_KANA_GRAMMAR_RE = re.compile(
    r"(?:かった|って|った|けて|[いうくきしりなえわ])?[がはをも]?"
    r"(?:には|では|とは|のは|のが|のに|ので|にも|でも|とも|ても|かは|かが|より|から|まで|しか|だけ|ほど|など|ずつ|のみ|うち|として|どおり"
    r"|だが|たが|ですが|ますが|けれど|ものの|です|である|だった|でした"
    r"|ありません|あった|ある|あり|なかった|ない|なく|なし|いない|いません|います|いる|いた|おらず|おり"
    r"|ていない|ています|ている|ていた|ており|ました|ません|ます"
    r"|されて|される|され|られる|られ|れる|れて|れた|かれ|えない|える|えた|えて|えず|なって|なった|なる|なり|する|して|した|ず"
    r"|[にでとのかだてた])*")


def _kana_is_grammar(clause: str) -> bool:
    """句の中のひらがなが、どれも本数の話の助詞・活用として読めるなら True。"""
    clause = re.sub(r"\s+", "", clause).replace("しっぽ", "尻尾")
    for run in _KANA_RUN_RE.finditer(clause):
        kana = run.group()
        if run.start() == 0 or not _KANA_AFTER_RE.match(clause[run.start() - 1]):
            if kana not in ("この", "その"):
                return False
            continue
        if run.end() == len(clause) and len(kana) > 1 and kana.endswith("が"):
            kana = kana[:-1]  # 句の終わりの接続の「が」（「描かれているが、」）
        if not _KANA_GRAMMAR_RE.fullmatch(kana):
            return False
    return True


def tail_count_issue(issue: str, subjects: tuple[str, ...] = ()) -> bool:
    """尾の本数だけを述べた指摘なら True。清書の検査では結果に残し、これだけでは描き直さない（final_review.review_images）。

    subjects は指摘の先頭に付く人物名（「58(イソヤ): 」）。判定の前に外す。
    当て損ねても従来どおり描き直すだけなので、本数以外も述べていそうな指摘は False に倒す。
    """
    text = str(issue)
    for subject in subjects:
        if subject and text.startswith(f"{subject}: "):
            text = text[len(subject) + 2:]
            break
    if (_OTHER_CATEGORY_RE.search(text) or _TAIL_OTHER_ASPECT_RE.search(text) or _ALSO_RE.search(text)
            or _TAIL_COUNT_AGREES_RE.search(text)):
        return False
    clauses = [clause for clause in _CLAUSE_SPLIT_RE.split(text) if clause.strip()]
    if not all(_COUNT_WORD_RE.search(clause) and _kana_is_grammar(clause) for clause in clauses):
        return False
    if _OTHER_WORD_RE.search(_COUNT_VOCAB_RE.sub("", text)):
        return False
    return bool(_TAIL_COUNT_RE.search(text))


def inspection_model() -> str:
    return os.environ.get("GENERATORS_VISION_MODEL") or "gpt-6.2-sol"


def inspection_references(prompts: dict) -> list[Path]:
    return list(dict.fromkeys(Path(ref) for ref in prompts.get("ref_locals") or [] if Path(ref).is_file()))[:2]


def _ask_openai_json(system: str, content: list[dict], *, max_tokens: int = 400) -> dict:
    from openai import OpenAI

    response = OpenAI(api_key=os.environ["OPENAI_API_KEY"]).chat.completions.create(
        model=inspection_model(),
        messages=[{"role": "system", "content": system}, {"role": "user", "content": content}],
        max_completion_tokens=max_tokens,
        response_format={"type": "json_object"},
    )
    choice = response.choices[0]
    if choice.finish_reason != "stop" or choice.message.refusal:
        raise ValueError(f"合同検査の応答が未完了です ({choice.finish_reason})")
    return json.loads(choice.message.content or "null")


def _one_sided_lines(record: dict, form: str) -> list[str]:
    """部位の仕様のうち、本人の片側だけにある特徴（番号・腕章など）の行。"""
    from src.utils.dataset import _format_appearance_detail_entry, appearance_details_for_form

    return [_format_appearance_detail_entry(entry) for entry in appearance_details_for_form(record, form)
            if str(entry.get("Laterality") or "").endswith(("Left", "Right"))]


def check_joint_identity_mixing(image_path: "Path | str", characters: "list[tuple[dict, str]]", ask=None,
                                renders: "list[Path | str | None] | None" = None,
                                *, official_basis: "list[Path | None] | None" = None,
                                laterality: bool = False) -> dict:
    """合同の絵 (構図ラフ・完成画像) で、体数が合っているか、識別要素が持ち主以外のキャラクターに
    描かれていないかを OpenAI Vision で見る。

    characters は (レコード, 形態) の並び。``{"mixed": [指摘...], "skipped": bool}`` を返す。直しはしない。
    ``renders`` は characters と同じ順の、検査を通った単体レンダー。渡すと配色の基準として添付し、
    髪・尾・首輪などの色相が明らかに違う部位も指摘させる (合成で尾や首輪の色が変わることがある)。
    ``official_basis`` は、検査済みレンダーが読めない人物の公式設定画。使用したファイル名を記録する。
    ``laterality=True`` は、片側だけの特徴が本人の正しい側にあるかも見て「左右反転: 〜」を挙げさせる（構図ガイド用。
    清書の左右は人物別の検査が見る）。2026-12-02 の合同では、25 だけが反転した構図ガイドを清書がそのまま写した。
    ``ask`` はテスト用の差し替え口 (system と content を受け、JSON の dict を返す)。
    """
    from src.utils.dataset import LATERALITY_RULE, extract_char_name

    loaded = load_reference_bytes(Path(image_path)) if Path(image_path).is_file() else None
    if loaded is None or (ask is None and not os.environ.get("OPENAI_API_KEY")):
        return {"mixed": [], "skipped": True}
    raw, mime = loaded
    listed = "\n".join(     # 番号を添えるのは数字だけのとき。"2-alt" や "2B" は識別子で、絵に描く表記ではない
        f"- {extract_char_name(record)} ({form}): "
        + (f"番号 {record_num(record)}; "
           if str(record_num(record)).isdigit() and not form_without_number(record, form) else "")
        + _identity_tags(record, form)
        for record, form in characters
    )
    basis = []
    unchecked_colours = []
    used_official = {}
    if renders is not None or official_basis is not None:
        renders = renders or []
        for i, (record, form) in enumerate(characters):
            name = extract_char_name(record)
            path = renders[i] if i < len(renders) else None
            render = load_reference_bytes(Path(path)) if path and Path(path).is_file() else None
            label = f"{name} の単体レンダー (配色の基準。検査対象ではない):"
            if render is None and official_basis is not None and i < len(official_basis) and official_basis[i]:
                official = official_basis[i]
                render = load_reference_bytes(official)
                if render is not None:
                    used_official[name] = Path(official).name
                    label = f"{name} ({form}) の公式設定画。対象形態だけを配色の基準にする:"
            if render is None:
                unchecked_colours.append(name)
            else:
                basis.append((label, render))
    system = (
        "あなたは複数のキャラクターが描かれたイラストの検査AIです。**JSONのみ**を返してください: "
        '{"mixed": ["指摘1", ...]}'
    )
    user = mixing_prompt(listed, len(characters), has_colour_basis=bool(basis))
    if used_official:
        user += "\n公式設定画を配色の基準にするときは、同じ設定画に別形態が描かれていても、ラベルに示す対象形態だけを比較する。"
    sided = [f"- {extract_char_name(record)}: {line[2:]}" for record, form in characters
             for line in _one_sided_lines(record, form)] if laterality else []
    if sided:
        user += ("\n\n[片側の特徴の左右]\n" + LATERALITY_RULE + "\n".join(sided)
                 + "\n各キャラクターの片側の特徴が本人の正しい側にあるかも見る。逆なら mixed に「左右反転: <名前> の <部位>、"
                 "本人の正しい側、この絵での向き、現在の画面位置→正しい画面位置」を入れる。"
                 "向きが判別できないもの、隠れて見えないものは挙げない。")
    content = [{"type": "text", "text": user}, {"type": "image_url", "image_url": {
        "url": f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"}}]
    for label, (render_raw, render_mime) in basis:
        content.append({"type": "text", "text": label})
        content.append({"type": "image_url", "image_url": {
            "url": f"data:{render_mime};base64,{base64.b64encode(render_raw).decode('ascii')}"}})
    try:
        # 推論するモデル（gpt-6.2-sol）は考える分も上限に数える。400 では 25・52 の清書で 315 まで使い、
        # 途中で切れると清書全体が未完了になって、描き直しも左右の部分修正も走らなかった（2026-12-02）
        found = mixed_issues(ask(system, content) if ask else _ask_openai_json(system, content, max_tokens=1500))
    except Exception as err:
        print(f"[WARN] Stage5 識別要素の取り違えの検査に失敗: {err}")
        return {"mixed": [], "skipped": True, "error": f"{type(err).__name__}: {err}"}
    result = {"mixed": found, "skipped": False}
    if unchecked_colours:
        result["unchecked_colours"] = unchecked_colours
    if used_official:
        result["official_colour_basis"] = used_official
    return result


def _palette_lines(spec: dict, limit: int = 6) -> str:
    """spec の `color_palette` (Stage 2 で DB から収集) をプロンプト用の行へ整形。"""
    entries = spec.get("color_palette") or []
    if not entries:
        return ""
    return "\n".join(_format_color_palette_lines(entries[:limit]))


def _record_palette_summary(record: dict, form: str, limit: int = 4) -> str:
    """i2i 修正プロンプト用に配色を 1 行へ圧縮する (例: `主色 #FF8682 (chest, hair)`)。"""
    entries = extract_color_palette(record, form)[:limit]
    if not entries:
        return ""
    parts: list[str] = []
    for entry in entries:
        text = f"{entry['role_ja']} {entry['hex']}"
        if entry["applies_to"]:
            text += f" ({', '.join(entry['applies_to'])})"
        parts.append(text)
    return " / ".join(parts)


# ──────────────────────────────────────────
# OpenAI Vision による違反分析
# ──────────────────────────────────────────

def rough_order(findings: dict) -> "Callable[[Path | str], tuple[bool, int]]":
    """清書の参照にするラフの並べ方。左右の反転が残るラフを後ろへ回し、そのうえで指摘の少ない順。

    左右の反転はラフから清書へそのまま写り、描き直しでも直りにくい（2026-12-02 の 25・52 の合同で、
    番号が本人の反対の側にあるラフが 2 回とも参照に選ばれ、清書にも残った）。
    """
    def key(path: "Path | str") -> tuple[bool, int]:
        issues = findings.get(path) or findings.get(str(path)) or ()
        return any(str(issue).startswith(_SIDE_PREFIXES) for issue in issues), len(issues)
    return key


def inspection_findings(result: dict) -> list[str]:
    return [issue for category in ("violations", "missing", "composition_issues") for issue in result.get(category, [])]


def _vision(prompt: str, images: list[tuple[str, Path]]) -> dict:
    content = [{"type": "text", "text": prompt}]
    for label, path in images:
        loaded = load_reference_bytes(path)
        if loaded is None:
            raise ValueError(f"検査画像を読み込めません: {path.name}")
        raw, mime = loaded
        content.extend([
            {"type": "text", "text": label},
            {"type": "image_url", "image_url": {
                "url": f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"}},
        ])
    return _ask_openai_json("イラストの検査を行い JSON で答えてください。", content, max_tokens=1500)


def check_side_edit(original: Path, candidate: Path, issues: list[str]) -> dict:
    return laterality.check_edit(original, candidate, issues, _vision, allow_mirror=False)


_NUMBER_PLACE_PROMPT = (
    "この画像に描かれた次の数字が、それぞれ何に描かれているかを、見えているとおりに答えてください。"
    "推測や、キャラクターの設定についての知識は使わないでください。\n"
    "- character: 画面の主役として描かれたキャラクター本人の体、着ている衣装、身に着けている物に描かれている\n"
    "- reflection: 鏡・水面・窓ガラスなどに映った、主役のキャラクターの像に描かれている\n"
    "- background: 背景や、置かれた物・手に持った物（時計、暦、看板、本、札など）に描かれている。"
    "ポスター・写真・画面・人形などに描かれた姿や、奥に小さく描かれた別の人物に付いた数字もここに入れる\n"
    "- unclear: どれとも見分けられない\n"
    "対象の数字:\n{rows}\n"
    '次の JSON だけを返してください: {{"numbers": [{{"index": 1, "on": "character"}}]}}'
)
_NUMBER_PLACES = ("character", "reflection", "background", "unclear")


def _own_number(item: object, marking: str) -> bool:
    return isinstance(item, dict) and str(item.get("text", "")).strip() == marking


def place_own_numbers(image: Path, measured: dict, record: dict, form: str) -> dict:
    """数えた数字のうち本人の番号と同じ字が、本人に描かれているか背景の物に描かれているかを確かめて書き足す。

    数え上げは背景の時計や暦の数字も挙げる。字が同じというだけで本人の印字と決めると、番号を隠す形態の絵が
    背景の数字で修正に回る（PR #76 のレビュー）。設定は渡さず、描かれている場所だけを聞く。
    聞くのは判定が変わりうるときだけ（隠れる形態で 1 件以上、原典の指定が無い形態で 2 件以上）。
    確かめられなかったときは ``number_place_error`` に理由を残し、どの数字も本人のものとは扱わない。
    """
    marking = str(record_num(record))
    if "error" in measured or not marking.isdigit():
        return measured
    numbers = measured.get("numbers") or []
    own = [item for item in numbers if _own_number(item, marking)]
    if form_without_number(record, form):
        needed = 1
    elif not form_number_marks(record, form):
        needed = 2
    else:
        return measured
    if len(own) < needed:
        return measured
    rows = "\n".join(
        f"{index}. 「{marking}」 位置: {item.get('position') or '不明'} 大きさ: {item.get('size') or '不明'}"
        for index, item in enumerate(own, 1))
    try:
        answer = _vision(_NUMBER_PLACE_PROMPT.format(rows=rows), [("数字を確かめる画像", image)])
        entries = answer.get("numbers") if isinstance(answer, dict) else None
        answers = [(int(entry["index"]), entry.get("on")) for entry in entries or [] if isinstance(entry, dict)]
        places = dict(answers)
        # 同じ数字に答えが 2 つあるときは、どちらを採るか決められないので確かめられなかった扱いにする
        if (len(answers) != len(places) or set(places) != set(range(1, len(own) + 1))
                or not set(places.values()) <= set(_NUMBER_PLACES)):
            raise ValueError("数字の描かれている場所の答えが欠けているか、重なっているか、形が違います")
    except Exception as err:
        return {**measured, "number_place_error": str(err)}
    order = iter(range(1, len(own) + 1))
    return {**measured, "numbers": [{**item, "on": places[next(order)]} if _own_number(item, marking) else item
                                    for item in numbers]}


def counted_number_issues(measured: dict, record: dict, form: str) -> list[str]:
    """設定を知らせずに数えさせた番号（``measure``）を、1 体だけを描く絵の設定と照合する。

    設定を知っている検査は、隠れているはずの番号が描かれていても見逃すことがある。数えた結果で決める。
    見るのは、本人の番号の字で、本人に描かれていると確かめた数字（``place_own_numbers`` の ``on``）だけ。
    場面にある時計やカードの数字は、本人の番号と同じ字でも指摘しない。
    鏡や水面に映った像の番号（``reflection``）は、隠れているはずの番号が見えているかどうかには数え、
    重複には数えない（同じ印字が映っているだけなので。PR #76 のレビュー）。
    """
    marking = str(record_num(record))
    if "error" in measured or not marking.isdigit():
        return []
    own = [item for item in measured.get("numbers") or [] if _own_number(item, marking)]
    if form_without_number(record, form):
        shown = any(item.get("on") in ("character", "reflection") for item in own)
        return [f"番号: この形態では隠れている番号 {marking} が見える"] if shown else []
    positions = [str(item.get("position") or "位置不明") for item in own if item.get("on") == "character"]
    # 原典が表示箇所を指定するキャラクター（666 の光輪・ブローチ・翼など）は複数箇所がありうるので、
    # 数え上げでは重複を判定せず、原典の指定を受け取る人物別の検査に任せる
    if len(positions) > 1 and not form_number_marks(record, form):
        return [f"番号: {marking} が {'、'.join(positions)} に重複"]
    return []


def unclear_own_numbers(measured: dict, record: dict, form: str) -> list[str]:
    """本人の番号と同じ字のうち、本人に描かれているか見分けられなかった数字の位置。

    返すのは、本人に描かれていたなら指摘になっていた場合だけ（すでに指摘が出ている絵と、
    見分けがついても判定が変わらない絵では空）。清書の検査はこれを未確認として残す（PR #76 のレビュー）。
    """
    marking = str(record_num(record))
    if "error" in measured or not marking.isdigit() or counted_number_issues(measured, record, form):
        return []
    numbers = measured.get("numbers") or []
    unclear = [str(item.get("position") or "位置不明") for item in numbers
               if _own_number(item, marking) and item.get("on") == "unclear"]
    assumed = {**measured, "numbers": [{**item, "on": "character"} if _own_number(item, marking)
                                       and item.get("on") == "unclear" else item for item in numbers]}
    return unclear if counted_number_issues(assumed, record, form) else []


def _inspect_rough(path: Path, record: dict, form: str, char_spec: dict, **kwargs) -> dict:
    """ラフ 1 枚の検査。設定と照らす検査が済んだ絵に、数え上げで見つけた番号の指摘を足す。

    数え上げにも、数字の場所の確認にも、失敗しても検査は未確認にしない（設定と照らす検査は済んでいる）。
    失敗は ``measurements`` に残す。
    尾の先端と体数は記録だけで、指摘にはしない（体数は、映り込みを除ける設定つきの検査が見る）。
    """
    analysis = _analyze_rough_with_openai(path, char_spec, **kwargs)
    if analysis.get("skipped"):
        return analysis
    measured = place_own_numbers(path, measure(path, _vision), record, form)
    counted = counted_number_issues(measured, record, form)
    analysis = {**analysis, "measurements": measured}
    for key, label in (("error", "数え上げ"), ("number_place_error", "数字の描かれている場所の確認")):
        if measured.get(key):
            print(f"[WARN] Stage4 {Path(path).name}: {label}ができませんでした（{measured[key]}）")
    if counted:
        analysis["violations"] = [*(analysis.get("violations") or []), *counted]
        analysis["overall_ok"] = False
    return analysis


def _unverified(reason: str) -> dict:
    return {"violations": [], "missing": [], "composition_issues": [], "overall_ok": False,
            "skipped": True, "reason": reason}


def _analyze_rough_with_openai(
    image_path: Path, spec: dict, ref_image_path: Path | None = None,
    markup_path: Path | None = None, scene: str = "",
) -> dict:
    """OpenAI Vision でラフ画像の違反特徴・構図問題を分析する。

    ref_image_path が指定されている場合は公式 DB 参照画像を 2 枚目として添付し、
    左右の向き・非対称要素の配置が原典と反転していないかも検査する
    （i2i 起点画像由来の左右反転を Stage 4 で検出・修正するため）。

    markup_path が指定されている場合は、依頼者の赤入れ画像を添付し、指示した場所が直っているか、
    赤い印や指示の文字が絵に残っていないかを composition_issues に数える。

    Returns
    -------
    {
        "violations": list[str],         — 存在すべきでない特徴
        "composition_issues": list[str], — 構図の破綻
        "overall_ok": bool,
        "skipped": bool,
    }
    """
    try:
        from openai import OpenAI
    except ImportError:
        return _unverified("OpenAI SDK がありません")

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        return _unverified("OpenAI API キーが未設定です")

    if not image_path.exists():
        return _unverified("検査画像が見つかりません")

    gpt_model = inspection_model()
    form = spec.get("form", "corefolder")
    violation_list = "\n".join(f"- {v}" for v in spec.get("violation_features", []))
    immutable = ", ".join(spec.get("immutable_traits") or [])
    palette_lines = _palette_lines(spec)

    # 配色は DB の実測値 (設定画のカラーチップ由来)。明らかな色相ズレのみ違反として拾わせる。
    # 陰影・ハイライト・照明差による濃淡は許容しないと、正常な絵まで違反判定されてしまう。
    palette_section = (
        "\n[配色仕様 (DB実測値)]\n"
        f"{palette_lines}\n"
        "指定部位の色相が明らかに異なる場合のみ violations に追加してください"
        "（陰影・ハイライト・照明による濃淡差は違反ではありません）。\n"
        if palette_lines
        else ""
    )

    # ── 原典照合 (公式 DB 参照画像がある場合のみ): 左右整合 + 欠落/蛇足 ──
    has_ref = bool(ref_image_path and ref_image_path.exists())
    chirality_section = (
        "\n[原典照合]\n"
        "2枚目の画像は公式 DB 参照 (原典) です。1枚目 (検査対象) と比較してください。\n"
        "- 左右の向き・非対称要素の配置 (尻尾の束構成・マーキング位置・髪の分け目など) が"
        "原典と左右反転している場合は、violations に「左右反転: <要素>」の形式で追加。\n"
        "- 原典に無い装飾・模様・アクセサリ・付属物が描き足されている場合は、"
        "violations に「蛇足: <要素>」の形式で追加。\n"
        "- 原典にある識別要素 (耳・尻尾の本数/形・髪型・アクセサリ・番号バッジ・模様) が"
        "欠けている/形が違う/数が違う場合は、missing に「<要素>: <原典ではどうか>」の形式で追加。\n"
        "- 首輪・札・髪飾りなどのアクセサリや、髪・耳・尾の色相が、原典と明らかに違う場合 (例: 橙の首輪が黒) は、"
        "violations に「配色: <要素> が <検査対象での色> (原典は <色>)」の形式で追加。"
        "陰影・照明による濃淡や、明るさだけの差は入れない。\n"
        "追加の公式部位図と番号の字形・線幅・間隔・切れ目・装飾を比較し、汎用フォントへの置換も missing に追加。\n"
        "部位図を全身と比較しないこと。指定位置は全体図とDB部位別仕様で確認。\n"
        "ポーズや構図の違いによる自然な差・左右対称な要素は違反ではありません。\n"
        if has_ref
        else ""
    )

    system = (
        f"あなたは{spec.get('work_title', 'ナンバーテールズ')}の創作キャラクターの{form}形態イラストの品質検査AIです。\n"
        "画像に対して以下を確認し、**JSONのみ**を返してください（説明文・マークダウン不要）:\n"
        '{"violations": ["違反内容1", ...], "missing": ["欠落要素1", ...], '
        '"composition_issues": ["構図問題1", ...], "overall_ok": true}'
    )
    subject_scope = spec.get("inspection_subject")
    if subject_scope:
        figure_rule = ""
    elif spec.get("inspection_final"):
        figure_rule = "主役の重複や別人への識別要素の混入を指摘してください。場面に必要な背景人物は許容します。\n"
    else:
        figure_rule = (
            "この絵は対象のキャラクター 1 体だけを描くものです。同じキャラクターが 2 体以上いる、または別のキャラクターが"
            "一緒に描かれている場合は、composition_issues に「体数: <何体いるか>。1 体だけを描く」と追加してください"
            "（鏡や水面への映り込みは数えません）。\n"
        )
    user = (
        f"このイラストを検査してください。\n"
        + (f"検査対象は {subject_scope} の 1 体だけ。ほかの人物・背景の特徴は本人の指摘に含めない。\n"
           if subject_scope else "")
        + ("番号、耳、尾、固有の装飾が別人にも写った場合は取り違えとして指摘する。\n"
           if spec.get("inspection_final") and not subject_scope else "")
        + f"形態: {form}\n"
        f"不変特徴 (必ず存在するべき・違反扱い禁止): {immutable}\n"
        f"対象形態の特徴 (AIHints ai_tags): {', '.join(spec.get('ai_tags') or [])}\n"
        "上記の不変特徴が画像に無い・数や形が違う場合は missing に追加してください。\n"
        f"以下の要素が存在する場合は violations に追加してください"
        f"（ただし上記の不変特徴として期待されるものは violations に含めないこと）:\n{violation_list}\n"
        f"{palette_section}"
        f"{spec.get('number_print_spec', '')}\n"
        f"{spec.get('appearance_detail_spec', '')}\n"
        f"{chirality_section}\n"
        "構図として明らかに破綻している点があれば composition_issues に追加してください。\n"
        f"{figure_rule}"
        "同じ番号・ラベル・タグが 2 か所以上に描かれている場合は、violations に「重複: <要素> が <何か所>」と追加してください"
        "（設定で複数あるものは除きます）。\n"
        "問題がなければ overall_ok: true として violations / missing / composition_issues は空リストにしてください。"
    )
    if spec.get("content_policy_line"):
        user += "\n" + spec["content_policy_line"]
    if scene:
        user += f"\n[場面の参考]\n{scene}\n場面に沿った背景・家具・小物はキャラクターへの描き足しに数えません。"
        if spec.get("inspection_joint_rough"):
            user += ("このラフで検査するのはキャラクター1体だけ。ほかのキャラクターや、合同の清書で加える"
                     "背景・小物が描かれていないことは指摘しないでください。")
    user += (
        "\n閉眼で見えない虹彩や、重なりで数えられない尾は欠落に数えません。"
        "見えている部位の色違い、確かに多い・少ないと判別できる本数の違いは指摘してください。"
        "同じ問題は一度だけ、日本語の短い一文で報告してください。"
    )
    user += "\n" + laterality.INSPECT

    has_markup = bool(markup_path and Path(markup_path).is_file())
    if has_markup:
        user += (
            "\n\n[赤入れの確認]\n"
            "最後に添付した「赤入れ画像」は、描き直す前の絵に依頼者が赤で指示を描き込んだものです"
            "（検査対象の絵ではありません）。\n"
            "- 赤い線・丸・矢印・短い書き込みが指す場所が、検査対象の絵で指示のとおりに直っていなければ、"
            "composition_issues に「赤入れ未反映: <場所と内容>」の形式で追加。\n"
            "- 赤い印や指示の文字そのものが検査対象の絵に残っていれば、"
            "composition_issues に「赤入れの印が残っている: <場所>」の形式で追加。\n"
            "- 赤入れ画像の中のキャラクターの外見は、違反・欠落の判定に使わないこと。"
        )

    if spec.get("design_reference"):
        from src.pipeline.design_reference import design_reference_block
        user = design_reference_block(spec["design_reference"]) + user

    def _encode_image(path: Path) -> tuple[str, str]:
        ext = path.suffix.lstrip(".").lower()
        mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}.get(ext, "image/png")
        return mime, base64.b64encode(path.read_bytes()).decode("utf-8")

    try:
        mime, img_b64 = _encode_image(image_path)
        if has_ref:
            ref_mime, ref_b64 = _encode_image(ref_image_path)  # type: ignore[arg-type]
    except OSError as err:
        return _unverified(f"検査画像を読み込めません ({type(err).__name__})")
    content: list[dict] = [
        {"type": "text", "text": user},
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{img_b64}"}},
    ]
    if has_ref:
        content.append(
            {"type": "image_url", "image_url": {"url": f"data:{ref_mime};base64,{ref_b64}"}}
        )

    for official_path in spec.get("inspection_reference_paths") or []:
        path = Path(official_path)
        if path == ref_image_path:
            continue
        loaded = load_reference_bytes(path)
        if loaded is None:
            continue
        raw, official_mime = loaded
        content.extend([
            {"type": "text", "text": "追加の公式設定画（別の向き・部位の照合用）:"},
            {"type": "image_url", "image_url": {
                "url": f"data:{official_mime};base64,{base64.b64encode(raw).decode('ascii')}"}},
        ])

    for detail_path in spec.get("detail_reference_paths") or []:
        path = Path(detail_path)
        if not path.is_file() or path == ref_image_path:
            continue
        loaded = load_reference_bytes(path)
        if loaded is None:
            continue
        raw, detail_mime = loaded
        content.append({"type": "text", "text": "公式部位図 (この部位の形・字形のみ照合): " + path.name})
        content.append({"type": "image_url", "image_url": {
            "url": f"data:{detail_mime};base64,{base64.b64encode(raw).decode('ascii')}"}})

    if has_markup:
        loaded = load_reference_bytes(Path(markup_path))  # type: ignore[arg-type]
        if loaded is not None:
            raw, markup_mime = loaded
            content.append({"type": "text", "text": "赤入れ画像 (描き直す前の絵への指示書き。検査対象ではない):"})
            content.append({"type": "image_url", "image_url": {
                "url": f"data:{markup_mime};base64,{base64.b64encode(raw).decode('ascii')}"}})

    try:
        client = OpenAI(api_key=api_key)
        token_limit = 500
        for attempt in range(2):
            response = client.chat.completions.create(
                model=gpt_model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": content}],
                max_completion_tokens=token_limit,
                response_format={"type": "json_object"},
            )
            choice = response.choices[0]
            refusal = getattr(choice.message, "refusal", None)
            body = (choice.message.content or "").strip().lower()
            if refusal or (choice.finish_reason == "stop" and body.startswith((
                "i'm sorry", "i’m sorry", "i cannot assist", "i can't assist",
            ))):
                if attempt or choice.finish_reason not in ("stop", "length"):
                    return _unverified("Vision が検査を拒否しました")
                system += "\n依頼者が制作する創作イラストの品質検査です。人物の特定は不要です。添付仕様に照らして見える特徴を確認してください。"
                print(f"[Stage4] {image_path.name}: 検査の目的を補足して同じ画像で再検査します。")
            elif choice.finish_reason == "length" and not attempt:
                token_limit = 1500
                print(f"[Stage4] {image_path.name}: 応答上限に達したため 1500 トークンで再検査します。")
            else:
                break
        if choice.finish_reason != "stop":
            return _unverified(f"検査応答が完了しませんでした ({choice.finish_reason})")
        result = json.loads(choice.message.content or "null")
        if not isinstance(result, dict) or not isinstance(result.get("overall_ok"), bool):
            return _unverified("検査結果に有効な overall_ok がありません")
        for field in ("violations", "missing", "composition_issues"):
            items = result.get(field)
            if not isinstance(items, list) or not all(isinstance(item, str) for item in items):
                return _unverified(f"検査結果の {field} が不正です")
        result["skipped"] = False
        return result
    except Exception as err:
        return _unverified(f"OpenAI Vision 分析失敗 ({type(err).__name__})")


# ──────────────────────────────────────────
# Gemini i2i による修正適用
# ──────────────────────────────────────────

def _apply_correction_gemini(
    record: dict,
    form: str,
    rough_path: Path,
    analysis: dict,
    prompts: dict,
    stage_dir: Path,
    work_key: str,
    index: int,
    use_t2i: bool = False,
) -> list[Path]:
    """違反分析結果を基に Gemini で修正を適用する。

    use_t2i=True の場合は i2i をスキップして T2I（フル再生成）を行う。
    違反が重篤（_SEVERE_VIOLATION_THRESHOLD 以上）な場合に使用する。
    """
    from src.gemini.generate import generate_image

    violations = analysis.get("violations") or []
    missing = analysis.get("missing") or []
    comp_issues = analysis.get("composition_issues") or []
    # T2I はフル再生成なので全仕様を含む base_gemini を使う。
    # i2i はソース画像がスタイルアンカーになるため、修正ターゲットのみに絞った短いプロンプトを使う。
    # base_gemini を i2i に使うと「別のポーズで描いてください」という再生成指示が競合し作風が崩れる。
    base_prompt = prompts.get("base_gemini", "") or prompts.get("gemini", "")

    if use_t2i:
        avoid_note = ""
        if violations:
            avoid_items = "; ".join(violations[:4])
            avoid_note = f"\n\n[特に避けること (前回生成で検出された違反)]\n- {avoid_items}"
        if missing:
            avoid_note += "\n\n[必ず描くこと (前回生成で欠落)]\n- " + "; ".join(missing[:4])
        if comp_issues:              # 赤入れの未反映もここに入る。再生成でも赤入れの要件を引き継ぐ
            avoid_note += "\n\n[直すこと (構図と赤入れ)]\n- " + "; ".join(comp_issues[:4])
        correction_prompt = base_prompt + avoid_note
        iterate_path = None
        print(f"[Stage4] rough_{index:02d}: 違反 {len(violations)} 件 → T2I (フル再生成)")
    else:
        # i2i 専用: 最小限の修正指示のみ。ソース画像の作風・構図を最大限維持させる。
        identity_tags = _identity_tags(record, form)
        num_val = record_num(record)
        palette_summary = _record_palette_summary(record, form)
        palette_line = f"- 配色 (DB実測値): {palette_summary}\n" if palette_summary else ""

        fix_lines = "\n".join(f"- {v} を除去または修正" for v in violations)
        fix_lines += "".join(f"\n- {m} — 公式原典どおりに描き足す/直す" for m in missing)
        comp_lines = (
            "\n[構図修正]\n" + "\n".join(f"- {c}" for c in comp_issues) if comp_issues else ""
        )
        correction_prompt = (
            "[i2i 最小修正 — 起点画像の作風・構図・フォルムを最大限維持すること]\n"
            "以下の項目のみを修正し、それ以外は起点画像に忠実に保つこと。"
            "識別要素の形・数・色は添付の公式原典を正とし、原典に無い要素は足さないこと。\n\n"
            f"[修正対象]\n{fix_lines}{comp_lines}\n\n"
            "[維持すること]\n"
            f"- 形態: {form}\n"
            f"- 識別要素: {identity_tags}\n"
            f"{palette_line}"
            + (f"- キャラクター番号: #{num_val}\n"
               if str(num_val).isdigit() and not form_without_number(record, form) else "") +
            "- 作風（線の太さ・塗りスタイル）は入力画像に合わせること\n"
            f"{IMAGE_TEXT_POLICY}"
            f"{_number_block_if_targeted(record, form, fix_lines)}"
        )
        iterate_path = str(rough_path)
        if any(issue.lstrip().startswith(_SIDE_PREFIXES) for issue in violations):
            correction_prompt += "\n" + laterality.EDIT

    correct_subdir = stage_dir / f"rough_{index:02d}_corrected"
    correct_subdir.mkdir(parents=True, exist_ok=True)

    try:
        return generate_image(
            num=record_num(record),
            form=form,
            work_key=work_key,
            out_dir=str(correct_subdir),
            count=1,
            iterate_from=iterate_path,
            prompt_override=correction_prompt,
            # i2i 修正でも DB 原典を添付する。以前は「原典に引っ張られて要素を足す」ため外して
            # いたが、原因は参照画像が無名で役割不明だったこと。generate_image が起点画像/原典の
            # 役割ラベルを各画像に付けるようになったので、原典なしで欠落特徴を直す方が害が大きい。
        )
    except SystemExit as err:
        print(f"[WARN] Stage4 Gemini 修正 (rough_{index:02d}): {err}")
        return []
    except Exception as err:
        print(f"[WARN] Stage4 Gemini 修正に失敗 (rough_{index:02d}): {type(err).__name__}: {err}")
        return []


# ──────────────────────────────────────────
#: Stage 4 の部分修正の既定モデル。未設定・空欄でも GPT Image で直し、Gemini の呼び出しを清書に回す（2026-12-03）。
#: Gemini で直すときは OPENAI_CORRECTION_MODEL に gpt-image 以外の値（例: gemini）を入れる
DEFAULT_CORRECTION_MODEL = "gpt-image-2.6-sunburst"


def correction_model() -> str:
    return os.environ.get("OPENAI_CORRECTION_MODEL", "").strip() or DEFAULT_CORRECTION_MODEL


# gpt-image-1 images.edit による外科的修正
# ──────────────────────────────────────────

def _apply_correction_openai(
    record: dict,
    form: str,
    rough_path: Path,
    analysis: dict,
    stage_dir: Path,
    work_key: str,
    index: int,
) -> list[Path]:
    """gpt-image-1 images.edit で軽度違反を外科的修正する。

    OPENAI_CORRECTION_MODEL が gpt-image-* 系、かつ OPENAI_API_KEY が設定されている
    場合のみ動作する。修正は英語の最小化プロンプトで行い、元画像の作風・構図を最大限維持する。
    失敗時は空リストを返し、呼び出し元が Gemini i2i にフォールバックする。
    """
    model = correction_model()
    if not model.startswith("gpt-image"):
        return []
    if not os.environ.get("OPENAI_API_KEY"):
        return []

    from src.openai.generate import generate_image_dalle

    violations = analysis.get("violations") or []
    comp_issues = analysis.get("composition_issues") or []
    identity_tags = _identity_tags(record, form)
    num_val = record_num(record)
    palette_summary = _record_palette_summary(record, form)
    palette_line = f"Color palette (from DB, keep): {palette_summary}\n" if palette_summary else ""

    fix_parts = ["; ".join(violations)] if violations else []
    missing = analysis.get("missing") or []
    if missing:
        fix_parts.append("restore/add as in the official design: " + "; ".join(missing))
    if comp_issues:
        fix_parts.append("; ".join(comp_issues) + " (composition fix)")
    all_fixes = "; ".join(fix_parts)

    correction_prompt = (
        "[Surgical i2i correction — preserve all visual style, form, and composition from input image]\n"
        f"Form: {form}, Character #{num_val}, Identity: {identity_tags}\n"
        f"{palette_line}"
        f"ONLY correct: {all_fixes}\n"
        "Keep EVERYTHING else identical to the input image.\n"
        f"{IMAGE_TEXT_POLICY}"
        f"{_number_block_if_targeted(record, form, all_fixes)}"
    )
    if any(issue.lstrip().startswith(_SIDE_PREFIXES) for issue in violations):
        correction_prompt += "\n" + laterality.EDIT

    correct_subdir = stage_dir / f"rough_{index:02d}_corrected"
    correct_subdir.mkdir(parents=True, exist_ok=True)

    inter_sleep = float(os.environ.get("OPENAI_IMAGE_SLEEP", "6"))
    try:
        print(f"[Stage4-OpenAI] rough_{index:02d}: {model} images.edit で修正中 ({inter_sleep:.0f}秒待機後)...")
        time.sleep(inter_sleep)
        path = generate_image_dalle(
            num=num_val,
            form=form,
            work_key=work_key,
            out_dir=str(correct_subdir),
            prompt_override=correction_prompt,
            iterate_from=str(rough_path),
            model=model,
        )
        return [path] if path else []
    except SystemExit as err:
        print(f"[WARN] Stage4 OpenAI 修正 (rough_{index:02d}): {err}")
        return []
    except Exception as err:
        print(f"[WARN] Stage4 OpenAI 修正に失敗 (rough_{index:02d}): {type(err).__name__}: {err}")
        return []


# ──────────────────────────────────────────
# メイン関数
# ──────────────────────────────────────────

def correct_rough_images(
    record: dict,
    form: str,
    rough_results: dict[str, list[Path]],
    char_spec: dict,
    prompts: dict,
    pipeline_dir: Path,
    work_key: str = "#Works_NumberTales",
    correction_mode: str = "t2i",
    inputs: list[dict] | None = None,
    scene: str = "",
) -> dict[str, list[Path]]:
    """Stage 4: ラフ画像の違反特徴を修正し、形態として違和感のない状態にする。

    Parameters
    ----------
    record:          キャラクターレコード
    form:            形態
    rough_results:   Stage 3 の結果 (generate_rough_images の返却値)
    char_spec:       Stage 2 で構築したキャラクタースペック
    prompts:         Stage 1 の精錬プロンプト dict
    pipeline_dir:    パイプライン出力ルートディレクトリ
    work_key:        作品キー
    correction_mode: 重度違反時の対処モード
                     "t2i"    — Stage 4 内で T2I フル再生成 (デフォルト)
                     "stage3" — Stage 3 で再生成し、再検査に合格した画像を使用
    inputs:          依頼者が渡した入力画像 (src/pipeline/input_images.py)。検査に渡すのは赤入れだけ。

    Returns
    -------
    {
        "corrected":   list[Path]  — 修正が適用された画像
        "passed":      list[Path]  — 検査済みで元ラフを使う画像
        "unverified":  list[Path]  — 初回または修正後の検査が未完了の元ラフ
        "needs_regen": list[Path]  — Stage 3 差し戻し対象 (stage3 モード時のみ)
        "all":         list[Path]  — corrected + passed (Stage 5 への入力)
    }
    """
    stage_dir = pipeline_dir / "stage4_correct"
    stage_dir.mkdir(parents=True, exist_ok=True)

    # Gemini ラフ + OpenAI ラフ（gpt-image-1 ハイブリッド生成分）を補正対象に合算する。
    # SDXL アタリ ("sdxl_guide") と Adobe 構図ガイド ("adobe_guide") は「Gemini への構図参照(下敷き)」で
    # あり個体正確な最終画ではないため、Stage4 の補正ベースには含めない（"all" も使わない）。
    rough_paths: list[Path] = (
        list(rough_results.get("gemini") or []) +
        list(rough_results.get("openai") or [])
    )
    if not rough_paths:
        print("[Stage4] ラフ画像がありません。Stage 4 をスキップします。")
        return {"corrected": [], "passed": [], "inspected_passed": [], "unverified": [], "needs_regen": [], "all": []}

    corrected: list[Path] = []
    passed: list[Path] = []
    inspected_passed: list[Path] = []
    unverified: list[Path] = []
    needs_regen: list[Path] = []
    regenerated: list[Path] = []
    analysis_log: list[dict] = []

    official = inspection_references(prompts)
    char_spec = {**char_spec, "inspection_reference_paths": official[1:]}
    ref_image_path = official[0] if official else None
    findings: dict[Path, list[str]] = {}
    if ref_image_path:
        print(f"[Stage4] 左右整合チェック用の原典参照: {ref_image_path.name}")

    from src.pipeline import input_images
    markup_path: Path | None = next(
        (Path(image["path"]) for image in input_images.for_stage(inputs, 4) if image["kind"] == "markup"), None)
    if markup_path:
        print(f"[Stage4] 赤入れの確認あり: {markup_path.name}")

    for i, rough_path in enumerate(rough_paths, 1):
        print(f"[Stage4] ({i}/{len(rough_paths)}) {rough_path.name} を分析中...")
        analysis = _inspect_rough(
            rough_path, record, form, char_spec,
            ref_image_path=ref_image_path, markup_path=markup_path, scene=scene)

        violations = analysis.get("violations") or []
        missing = analysis.get("missing") or []
        comp_issues = analysis.get("composition_issues") or []
        overall_ok = analysis.get("overall_ok", True)
        skipped = analysis.get("skipped", False)
        corrected_paths: list[Path] = []
        is_stage3_regen = False

        if skipped:
            print(f"[WARN] Stage4 rough_{i:02d}: 未確認 → 清書候補から除外 ({analysis.get('reason')})")
            unverified.append(rough_path)
        elif overall_ok and not violations and not missing and not comp_issues:
            print(f"[Stage4] rough_{i:02d}: 違反なし → pass-through")
            passed.append(rough_path)
            inspected_passed.append(rough_path)
        else:
            issues = violations + [f"欠落: {m}" for m in missing] + comp_issues
            shape_violations = [issue for issue in violations if not issue.lstrip().startswith(_NON_SHAPE_PREFIXES)]
            sides_only = not missing and not comp_issues and all(
                issue.lstrip().startswith(_SIDE_PREFIXES) for issue in violations
            ) and bool(violations)
            is_severe = len(shape_violations) >= _SEVERE_VIOLATION_THRESHOLD
            is_stage3_regen = is_severe and correction_mode == "stage3"
            use_t2i = is_severe and correction_mode == "t2i"

            if is_stage3_regen:
                print(
                    f"[Stage4] rough_{i:02d}: 違反 {len(violations)} 件"
                    f" → Stage 3 で再生成 (correction_mode=stage3)"
                )
                from src.pipeline.rough_generator import retry_rough_images
                corrected_paths = retry_rough_images(
                    record, form, prompts=prompts, pipeline_dir=pipeline_dir,
                    count=1, work_key=work_key, scene=scene,
                )
                regenerated.extend(corrected_paths)
            else:
                openai_correction_ready = (
                    correction_model().startswith("gpt-image")
                    and bool(os.environ.get("OPENAI_API_KEY"))
                )
                if use_t2i:
                    mode_label = "T2I/Gemini (形態リセット)"
                elif openai_correction_ready:
                    mode_label = "i2i/OpenAI (外科的修正) → Gemini fallback"
                else:
                    mode_label = "i2i/Gemini (部分修正)"
                print(
                    f"[Stage4] rough_{i:02d}: 違反 {len(violations)}件・欠落 {len(missing)}件"
                    f"・構図問題 {len(comp_issues)}件 → {mode_label}"
                )
                for issue in issues[:5]:
                    print(f"           - {issue}")

                if use_t2i:
                    corrected_paths = _apply_correction_gemini(
                        record, form, rough_path=rough_path, analysis=analysis,
                        prompts=prompts, stage_dir=stage_dir, work_key=work_key,
                        index=i, use_t2i=True,
                    )
                else:
                    corrected_paths = _apply_correction_openai(
                        record, form, rough_path=rough_path, analysis=analysis,
                        stage_dir=stage_dir, work_key=work_key, index=i,
                    )
                    if not corrected_paths:
                        print(f"[INFO] Stage4 rough_{i:02d}: OpenAI 修正なし → Gemini i2i にフォールバック")
                        corrected_paths = _apply_correction_gemini(
                            record, form, rough_path=rough_path, analysis=analysis,
                            prompts=prompts, stage_dir=stage_dir, work_key=work_key,
                            index=i, use_t2i=False,
                        )

            if corrected_paths:
                for corrected_path in corrected_paths:
                    recheck = _inspect_rough(
                        corrected_path, record, form, char_spec,
                        ref_image_path=ref_image_path, markup_path=markup_path, scene=scene)
                    logged_path = corrected_path.relative_to(stage_dir) if corrected_path.is_relative_to(stage_dir) else corrected_path
                    analysis_log.append({
                        "file": str(logged_path), "source": rough_path.name, "rough_index": i,
                        "recheck": True, **recheck,
                    })
                    if recheck.get("skipped"):
                        if rough_path not in unverified:
                            unverified.append(rough_path)
                        print(f"[WARN] Stage4 {corrected_path.name}: 再検査できず清書候補から除外")
                        continue
                    recheck_ok = (
                        recheck.get("overall_ok", False)
                        and not recheck.get("violations")
                        and not recheck.get("missing")
                        and not recheck.get("composition_issues")
                    )
                    if is_stage3_regen and not recheck_ok:
                        needs_regen.append(rough_path)
                        continue
                    if sides_only:
                        comparison = (
                            check_side_edit(rough_path, corrected_path, issues)
                            if recheck_ok else {"accepted": False}
                        )
                        analysis_log[-1]["side_edit_check"] = comparison
                        if not comparison["accepted"]:
                            if rough_path not in needs_regen:
                                needs_regen.append(rough_path)
                            continue
                    corrected.append(corrected_path)
                    findings[corrected_path] = inspection_findings(recheck)
                    if recheck_ok:
                        inspected_passed.append(corrected_path)
                        print(f"[Stage4] {corrected_path.name}: 修正後再検査通過")
                    else:
                        print(f"[Stage4] {corrected_path.name}: 修正後再検査で未通過")
            elif is_stage3_regen:
                needs_regen.append(rough_path)
                print(f"[WARN] Stage4 rough_{i:02d}: 差し戻し再生成に失敗。清書候補から除外")
            else:
                needs_regen.append(rough_path)
                print(f"[WARN] Stage4 rough_{i:02d}: 修正失敗 → 清書候補から除外")

        analysis_log.append({
            "rough_index": i,
            "file": rough_path.name,
            "violations": violations,
            "missing": missing,
            "composition_issues": comp_issues,
            "overall_ok": overall_ok,
            "skipped": skipped,
            **({"reason": analysis.get("reason")} if skipped else {}),
            "corrected": bool(corrected_paths),
            "stage3_regen": is_stage3_regen,
            **({"measurements": analysis["measurements"]} if "measurements" in analysis else {}),
        })

    _save_analysis_log(stage_dir, analysis_log)

    all_paths = sorted([*passed, *corrected], key=rough_order(findings))
    regen_count = len(needs_regen)
    print(
        f"[Stage4] done - 修正: {len(corrected)} / 通過: {len(passed)}"
        + (f" / Stage3差し戻し: {regen_count}" if regen_count else "")
        + f" / 未確認の元ラフ: {len(unverified)} / total: {len(all_paths)}"
    )
    return {
        "corrected": corrected,
        "passed": passed,
        "inspected_passed": inspected_passed,
        "unverified": unverified,
        "needs_regen": needs_regen,
        "regenerated": regenerated,
        "findings": {str(path): issues for path, issues in findings.items() if issues},
        "all": all_paths,
    }


def _save_analysis_log(stage_dir: Path, log: list[dict]) -> None:
    (stage_dir / "analysis_log.json").write_text(
        json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8"
    )
