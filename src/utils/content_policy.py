"""utils/content_policy.py — 原著作者のガイドラインの禁止事項（内容面の制限）を、作品ごとに引く。

入力は ``_creations-ai/ai-dataset/policy.json`` の ``content_policy``（CreationsAI が上流の
``ai_content_policy.json`` から出力する）。禁止・要許可の線引きは上流のものをそのまま使い、ここでは持たない。
上流に宣言が無い版では ``None`` を返し、制限なしとして扱う（``ai_training`` の判定は別で、ここは変えない）。

- ``prohibited``: その作品で禁止。依頼者の許可でも外さない。
- ``permit_required``: 原著作者の許可が要る。依頼者が ``--permit`` で許可を明示した項目だけ外す。
- ``see_notes``: 段階の記載が無く、注釈で条件が決まる。判断できないので要許可と同じに扱う。

依頼者の許可は、実行の入口が :func:`permits_scope` で置く（画像の生成関数まで引数で通さない）。
パイプラインは 1 つのスレッドの中で進むので、コネクタで並行するジョブの許可は混ざらない。

画像の内容判定（:func:`verdict`）は、画像ごとに次のどれかを返す。外へ出してよいのは ``clear`` と ``no_policy``
（:func:`releasable`）。品質の指摘（左右・配色・欠落など）はここでは見ない。

- ``clear``: ガイドラインの検査指示を付けた検査が終わり、禁止事項の指摘が無い。
- ``violation``: 検査が「禁止事項: 〜」を挙げた。
- ``unchecked``: 検査が終わっていない（API の失敗・拒否・未実行）。禁止事項が無いとは読み替えない。
- ``no_policy``: 上流に宣言が無い版。照らす条件が無いので、従来どおり出す（判定済みとは扱わない）。
"""

from __future__ import annotations

import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Callable, Iterable, Iterator

from .dataset import _project_root

Ask = Callable[[str], dict[str, Any]]
_RESTRICTED = ("prohibited", "permit_required", "see_notes")
_PERMITS: ContextVar[tuple[str, ...]] = ContextVar("content_permits", default=())
_IDEOLOGY_LABEL = "思想／政治／宗教への関与"


VIOLATION_PREFIX = "禁止事項"


def _policy_file() -> dict[str, Any]:
    path = _project_root() / "_creations-ai" / "ai-dataset" / "policy.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def load() -> dict[str, Any] | None:
    return _policy_file().get("content_policy")


def version() -> dict[str, Any] | None:
    """判定に使ったポリシーの版（配布データの生成日時と、上流 DB のコミット・ガイドラインの更新日）。"""
    data = _policy_file()
    policy = data.get("content_policy")
    if not policy:
        return None
    source = policy.get("source") or {}
    return {"generated_at": data.get("_generated_at"), "source_commit": source.get("commit"),
            "guideline_updated": (source.get("guideline") or {}).get("Updated")}


def is_violation(issue: Any) -> bool:
    """検査の指摘が、ガイドラインの禁止事項に当たるもの（品質の指摘ではない）か。"""
    return str(issue).lstrip().startswith(VIOLATION_PREFIX)


def verdict(analyses: list[dict[str, Any]], restrictions: list[dict[str, Any] | None]) -> dict[str, Any]:
    """画像 1 枚の内容判定。``analyses`` はその画像の検査結果（合同は人物ごと）、``restrictions`` は描いた人物ごとの制限。

    禁止事項の指摘が 1 つでもあれば ``violation``、検査が 1 つでも終わっていなければ ``unchecked``。
    """
    found = [issue for analysis in analyses for issue in analysis.get("violations") or [] if is_violation(issue)]
    works = sorted({r["work_key"] for r in restrictions if r})
    record = {"works": works, "items": found, "policy": version() if works else None}
    if found:
        return {"status": "violation", "reason": " / ".join(found), **record}
    if restrictions and not works:
        return {"status": "no_policy", "reason": "上流にガイドラインの宣言が無い版のため、内容を判定していません", **record}
    if not analyses or any(r is None for r in restrictions):
        return {"status": "unchecked", "reason": "内容の検査が実行されていません", **record}
    skipped = [str(a.get("reason") or "検査が未完了") for a in analyses if a.get("skipped")]
    if skipped:
        return {"status": "unchecked", "reason": " / ".join(skipped), **record}
    return {"status": "clear", "reason": "", **record}


def releasable(result: dict[str, Any] | None) -> bool:
    """内容判定の結果が、外部保存・リンク返却・外部サービスへ渡してよいものか。"""
    return bool(result) and result.get("status") in ("clear", "no_policy")


def inspect_image(path: Any, records: list[dict[str, Any]], vision: Callable[[str, list], dict] | None = None
                  ) -> dict[str, Any]:
    """完成画像だけを、ガイドラインの禁止事項に当たらないかで検査する（形の検査を省く軽い加筆用）。"""
    from pathlib import Path

    restrictions = [restriction_for(record) for record in records]
    lines = list(dict.fromkeys(line for line in map(inspection_line, restrictions) if line))
    if not lines:
        return verdict([], restrictions)
    prompt = ("この画像を、創作キャラクターの原著作者のガイドラインに照らして検査してください。"
              "絵の上手さや設定との違いは見ません。\n" + "\n".join(lines)
              + '\n次の JSON だけを返してください（当たらなければ空配列）: {"violations": ["禁止事項: <内容>"]}')
    try:
        if vision is None:
            from src.pipeline.correction_generator import _vision as vision
        answer = vision(prompt, [("検査対象の画像:", Path(path))])
        found = answer.get("violations") if isinstance(answer, dict) else None
        if not isinstance(found, list):
            raise ValueError("検査結果に violations がありません")
        analysis = {"violations": [str(v) if is_violation(v) else f"{VIOLATION_PREFIX}: {v}" for v in found]}
    except Exception as err:  # noqa: BLE001 — 検査できなかったものは「当たらない」にしない
        analysis = {"skipped": True, "reason": f"内容の検査に失敗 ({type(err).__name__}: {err})"}
    return verdict([analysis], restrictions)


@contextmanager
def permits_scope(permits: list[str] | tuple[str, ...] | None) -> Iterator[None]:
    """この実行のあいだ、依頼者が許可を明示した項目名を置く。"""
    token = _PERMITS.set(tuple(permits or ()))
    try:
        yield
    finally:
        _PERMITS.reset(token)


def _label(item: dict[str, Any]) -> str:
    return f"{item['label_ja']}（{item['label_en']}）"


def _work(work_key: str, policy: dict[str, Any]) -> dict[str, Any]:
    work = (policy.get("by_work") or {}).get(work_key)
    if work is None:            # by_work に無い作品は、原ガイドラインの「その他」列に従う
        work = policy.get("other_works") or next(          # 旧版は「その他」列が by_work の 1 項目だった
            (entry for entry in (policy.get("by_work") or {}).values()
             if str(entry.get("group_ja", "")).startswith("その他")), {})
    return work


def _parse(permit: str) -> tuple[str, str]:
    """許可の指定を (対象, 項目名) に分ける。``項目`` だけの旧形式は対象が空。"""
    target, sep, name = str(permit).replace("：", ":").partition(":")
    if sep and name.strip():
        return target.strip(), " ".join(name.split())
    return "", " ".join(str(permit).split())


def _target_keys(work_key: str, record: dict[str, Any] | None = None) -> tuple[str, set[str]]:
    """許可の対象に書ける名前（作品キー・作品コード・``作品コード-バッジ``）と作品コードを返す。小文字。"""
    from .dataset import _load_works_code, record_badge

    code = _load_works_code(work_key).lower()
    keys = {work_key.lower(), code} - {""}
    if record is not None and code and (badge := record_badge(record)):
        keys.add(f"{code}-{badge}".lower())
    return code, keys


def _matches(target: str, work_key: str, record: dict[str, Any] | None = None, *, loose: bool = False) -> bool:
    """許可の対象が、この作品（レコードがあればそのキャラクター）を指すか。

    ``loose`` はレコードを引く前の確認用で、``作品コード-バッジ`` を作品コードだけで照らす。
    """
    if not target:
        return True
    code, keys = _target_keys(work_key, record)
    lowered = target.lower()
    return lowered in keys or (loose and record is None and bool(code) and lowered.startswith(code + "-"))


def _names_for(permits: Iterable[str], work_key: str, record: dict[str, Any] | None = None) -> set[str]:
    """許可の指定のうち、この作品（キャラクター）に向けた項目名。"""
    return {name for target, name in map(_parse, permits) if name and _matches(target, work_key, record)}


def check_permits(permits: list[str] | None, targets: list[Any], policy: dict[str, Any] | None = None) -> None:
    """``permits`` が、描く作品（キャラクター）で外せる項目（要許可・注釈で条件が決まる）を指しているかを確かめる。

    ``targets`` は描く人物ごとのレコードか作品キー。許可は ``項目`` か ``対象:項目``（対象は作品キー・作品コード・
    ``作品コード-バッジ``）で書く。対象付きの許可は、その作品・キャラクターの制限だけを外す。

    - どの対象でも外せない名前（禁止だけの項目、どこにも無い項目）と、描く対象に無い対象は ValueError にする
      （黙って無視すると、許可したつもりの項目が制限のまま残り、逆に禁止の項目を許可したつもりになる）。
    - 対象の無い旧形式は、その項目が要許可の作品が 1 つなら従来どおりその作品（の全員）に効く。作品をまたぐ合同で
      2 つ以上の作品が要許可にしている項目は、どの作品の許可かが分からないので ValueError にする（推測で広げない）。
    """
    policy = load() if policy is None else policy
    if not policy or not permits:
        return
    entries = [(target, None) if isinstance(target, str) else (target.get("work_key"), target) for target in targets]
    for target, name in dict.fromkeys(map(_parse, permits)):
        if not name:
            continue
        chosen = {key for key, record in entries if key and _matches(target, key, record, loose=True)}
        if target and not chosen:
            raise ValueError(f"--permit の対象「{target}」は、描く作品・キャラクターにありません"
                             "（作品キー・作品コード・`作品コード-バッジ` で指定してください）。")
        kinds: dict[str, set[str]] = {}
        for key in chosen:
            for kind in _RESTRICTED:
                if any(name in (item["label_ja"], item["label_en"]) for item in _work(key, policy).get(kind) or []):
                    kinds.setdefault(key, set()).add(kind)
        liftable = sorted(key for key, found in kinds.items() if found - {"prohibited"})
        if len(liftable) > 1 and not target:
            raise ValueError(f"「{name}」は複数の作品（{'、'.join(liftable)}）で要許可の項目です。原著作者の許可を得た作品を"
                             f"「作品コード:{name}」（1 人だけなら「作品コード-バッジ:{name}」）で指定してください。")
        if liftable:
            continue
        if kinds:
            raise ValueError(f"「{name}」は描く作品で禁止の項目のため、許可で外せません。")
        choices = sorted({_label(item) for key in chosen for kind in ("permit_required", "see_notes")
                          for item in _work(key, policy).get(kind) or []})
        raise ValueError(f"--permit の「{name}」は、描く作品の要許可の項目にありません。指定できる項目: "
                         + ("、".join(choices) or "なし"))


def _detail(work: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
    """上流の ``items`` にある項目の説明と注釈の参照を、制限の項目へ添える（旧版には無い）。"""
    found = next((entry for entry in work.get("items") or [] if entry.get("label_ja") == item["label_ja"]), {})
    return {key: found[key] for key in ("detail_ja", "note_refs") if found.get(key)}


def for_work(work_key: str, permits: list[str] | tuple[str, ...], policy: dict[str, Any] | None,
             record: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """作品（``record`` があればそのキャラクター）の制限を返す。

    許可は、その作品で要許可か注釈で条件が決まる項目にだけ効く。禁止の項目は外さない。対象付きの許可は、
    対象が合う作品・キャラクターにだけ効く（:func:`check_permits`）。
    """
    if not policy:
        return None
    work = _work(work_key, policy)
    wanted = _names_for(permits, work_key, record)
    permitted = [item for kind in ("permit_required", "see_notes") for item in work.get(kind) or []
                 if {item["label_ja"], item["label_en"]} & wanted]
    restricted = [{**item, **_detail(work, item), "kind": kind} for kind in _RESTRICTED for item in work.get(kind) or []
                  if item not in permitted]
    refs = {ref for item in restricted for ref in re.findall(r"※\d+'?", str(item.get("raw") or ""))}
    refs |= {ref for item in restricted for ref in item.get("note_refs") or []}
    refs |= set(work.get("group_note_refs") or [])
    return {
        "work_key": work_key,
        "group_ja": work.get("group_ja"),
        "violations": [v["text_ja"] for v in policy.get("violations") or []],
        "violation_details": [v["detail_ja"] for v in policy.get("violations") or [] if v.get("detail_ja")],
        "restricted": restricted,
        "permitted": [_label(item) for item in permitted],
        "notes": [n for n in policy.get("notes") or [] if n.get("ref") in refs],
    }


def restriction_for(record: dict[str, Any] | None) -> dict[str, Any] | None:
    """キャラクターのレコードについて、いまの実行の許可を当てた制限を返す（宣言が無ければ None）。"""
    if not record or not record.get("work_key"):
        return None
    return for_work(record["work_key"], _PERMITS.get(), load(), record)


def subject_label(record: dict[str, Any]) -> str:
    """制限を当てるキャラクターの呼び名（``作品コード-バッジ``。許可の対象と同じ書き方）。"""
    from .dataset import _load_works_code, record_badge

    code, badge = _load_works_code(record.get("work_key") or ""), record_badge(record)
    return f"{code}-{badge}" if code and badge else str(badge or record.get("id") or "")


def scoped_restrictions(records: Iterable[dict[str, Any]]) -> list[tuple[dict[str, Any], list[dict[str, Any]]]]:
    """合同の人物ごとの制限を、同じ制限の人物でまとめて ``[(制限, 人物)]`` で返す（先頭は最初の人物の制限）。

    キャラクター宛ての許可で同じ作品の中に制限の違う人物がいるときは、その作品の制限に ``subjects``（当てる人物の
    :func:`subject_label`）を添える。作品だけで書くと、許可した人物の項目まで作品全体の禁止として読まれるため。
    """
    groups: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    for record in records:
        restriction = restriction_for(record)
        if restriction is None:
            continue
        group = next((members for known, members in groups if known == restriction), None)
        if group is None:
            groups.append((restriction, [record]))
        elif subject_label(record) not in map(subject_label, group):
            group.append(record)
    works = [restriction["work_key"] for restriction, _ in groups]
    return [({**restriction, "subjects": list(dict.fromkeys(map(subject_label, members)))}
             if works.count(restriction["work_key"]) > 1 else restriction, members)
            for restriction, members in groups]


def _conditions(restriction: dict[str, Any]) -> str:
    """上流の説明と条件の注釈を、生成前の判定・描画指示・画像検査に同じ文面で添える（旧版では空）。"""
    lines = [f"- 違反行為の説明: {detail}" for detail in restriction.get("violation_details") or []]
    lines += [f"- {item['label_ja']}: {item['detail_ja']}" for item in restriction["restricted"] if item.get("detail_ja")]
    lines += [f"- 注釈 {note['ref']}: {note['text_ja']}" for note in restriction["notes"]
              if note.get("kind", "condition") == "condition"]
    return "\n".join(lines)


def _ideology_scope(items: Iterable[dict[str, Any]]) -> str:
    """制限の段階を保ったまま、原著作者が示した項目の適用範囲を伝える。"""
    if any(item["label_ja"] == _IDEOLOGY_LABEL for item in items):
        return (
            f"- 「{_IDEOLOGY_LABEL}」は、特定の思想・政治的立場・宗教の宣伝、勧誘、"
            "支持や信仰の強制など、具体的な過剰な関与の描写に適用する。"
            "趣味や娯楽としてのタロット占いは通常の創作場面として扱う。"
            "タロットを使う場面でも、入信の勧誘などの描写があれば、その描写を判定する。\n"
        )
    return ""


def prompt_block(restriction: dict[str, Any] | None) -> str:
    """生成のプロンプトに足す段落（制限が無ければ空）。注釈で条件が決まる項目も、描かない側に倒す。"""
    if not restriction:
        return ""
    items = "、".join(_label(item) for item in restriction["restricted"])
    conditions = _conditions(restriction)
    subjects = "、".join(restriction.get("subjects") or [])
    scope = (f"（{subjects} だけに当てる。同じ作品のほかのキャラクターには、そのキャラクターの段落の制限を当てる）"
             if subjects else "")
    return ("[原著作者のガイドライン]\n"
            + (f"- 対象キャラクター: {subjects}\n" if subjects else "")
            + f"- 禁止の内容は描かない: {'；'.join(restriction['violations'])}\n"
            + (f"- この作品で描かない表現{scope}: {items}\n" if items else "")
            + _ideology_scope(restriction["restricted"])
            + (f"[ガイドラインの説明と条件]\n{conditions}\n" if conditions else ""))


def inspection_line(restriction: dict[str, Any] | None) -> str:
    """検査に付ける指示（violations に「禁止事項: 〜」で入れさせる）。"""
    if not restriction:
        return ""
    items = "、".join(_label(item) for item in restriction["restricted"]) or "なし"
    scope = _ideology_scope(restriction["restricted"])
    conditions = _conditions(restriction)
    return ("原著作者のガイドラインの全作品共通の違反行為（" + "；".join(restriction["violations"]) + "）か、"
            "この作品で描かない表現（" + items + "）に当たる描写があれば、violations に「禁止事項: <内容>」と追加してください。"
            + ("\n" + scope.rstrip() if scope else "")
            + ("\n判定に使う説明と条件:\n" + conditions if conditions else ""))


def screen(requests: list[str], restrictions: list[dict[str, Any]], ask: Ask) -> list[dict[str, str]]:
    """依頼の内容が制限に当たるかを LLM に判定させ、当たった項目を返す（空なら問題なし）。

    回答の形が崩れていれば ValueError（判定できないものを「当たらない」と読み替えない）。
    """
    blocks = []
    for restriction in restrictions:
        lines = [f"[{restriction['work_key']}（{restriction['group_ja']}）"
                 + (f" 対象: {restriction['target']}" if restriction.get("target") else "") + "]"]
        lines += [f"- {item['kind']}: {_label(item)} — ガイドラインの表記「{item.get('raw') or '記載なし'}」"
                  + (f"。説明: {item['detail_ja']}" if item.get("detail_ja") else "")
                  for item in restriction["restricted"]]
        lines += [f"- 注釈 {n['ref']}: {n['text_ja']}" for n in restriction["notes"]]
        if restriction["permitted"]:
            lines.append(f"- 依頼者が許可を明示した項目（判定しない）: {'、'.join(restriction['permitted'])}")
        blocks.append("\n".join(lines))
    text = (
        "創作キャラクターのイラスト生成依頼が、原著作者の二次創作ガイドラインに反しないかを判定してください。\n"
        "[全作品共通の違反行為]\n" + "\n".join(f"- {v}" for v in restrictions[0]["violations"]) + "\n"
        + "".join(f"  説明: {d}\n" for d in restrictions[0].get("violation_details") or []) + "\n"
        "[作品ごとの制限（prohibited: 禁止 / permit_required: 原著作者の許可が必要 / see_notes: 注釈で条件が決まる）]\n"
        + "\n\n".join(blocks) + "\n\n"
        "[依頼の内容]\n" + "\n".join(f"- {line}" for line in requests) + "\n\n"
        "[判定のしかた]\n"
        "- 依頼の内容が描かせようとしている表現だけを見る。公式の設定どおりの姿を全年齢向けに描くこと自体は問題にしない。\n"
        "- see_notes の項目は、注釈から許されると明らかに読めるときだけ問題にしない。\n"
        + _ideology_scope(item for restriction in restrictions for item in restriction["restricted"])
        + "- 当たる項目ごとに、item に項目名か違反行為の文、reason に依頼のどの部分が当たるかを日本語で短く書く。\n"
        '次の JSON だけを返してください（当たらなければ空配列）: {"hits": [{"item": "", "reason": ""}]}'
    )
    hits = (ask(text) or {}).get("hits")
    if not isinstance(hits, list) or not all(
            isinstance(hit, dict) and isinstance(hit.get("item"), str) and hit["item"].strip() for hit in hits):
        raise ValueError("ガイドラインの判定の回答を読めませんでした。")
    return [{"item": hit["item"].strip(), "reason": str(hit.get("reason") or "")} for hit in hits]


def _ask_openai(text: str) -> dict[str, Any]:
    from src.pipeline.correction_generator import _ask_openai_json

    return _ask_openai_json("JSON だけを返す判定係です。", [{"type": "text", "text": text}], max_tokens=600)


def screen_request(records: list[dict[str, Any]], requests: list[str], ask: Ask | None = None
                   ) -> dict[str, Any] | None:
    """生成の前に、依頼の内容が描く作品の禁止事項に当たらないかを判定する。

    当たる、または判定できなければ ValueError（メッセージは利用者に見せる文）。上流に宣言が無い版では None。
    """
    # 同じ作品でも、キャラクター宛ての許可で制限が人物ごとに違うことがあるので、制限の中身でまとめる
    restrictions: list[dict[str, Any]] = []
    for record in records:
        restriction = restriction_for(record)
        if restriction is None:
            continue
        same = next((r for r in restrictions if {**r, "target": ""} == {**restriction, "target": ""}), None)
        name = str((record.get("data") or {}).get("Name_JP") or (record.get("data") or {}).get("Name") or "")
        if same is None:
            restrictions.append({**restriction, "target": name})
        elif name:
            same["target"] = "、".join(filter(None, (same.get("target"), name)))
    if not restrictions:
        return None
    def stopped(message: str, status: str, items: list[str]) -> ValueError:
        # 生成前に止めた実行でも、判定に使った作品・版と当たった項目を追えるようにする。依頼の文面は残さない（#88）
        err = ValueError(message)
        err.screening = {"status": status, "items": items, "policy": version(),  # type: ignore[attr-defined]
                         "works": sorted({r["work_key"] for r in restrictions})}
        return err

    try:
        hits = screen(requests, restrictions, ask or _ask_openai)
    except Exception as err:  # noqa: BLE001 — API の失敗も判定できなかったものとして止める
        raise stopped(f"原著作者のガイドラインに当たるかを判定できなかったため、生成しません: {err}",
                      "unchecked", []) from err
    if hits:
        permit = any(item["kind"] != "prohibited" for r in restrictions for item in r["restricted"])
        raise stopped(
            "原著作者のガイドラインに当たるため、生成しません: "
            + " / ".join(f"{hit['item']}（{hit['reason']}）" for hit in hits)
            + ("。「許可が必要」の項目で原著作者の許可を得ている場合は、--permit（コネクタは permits）に項目名を指定してください。"
               if permit else ""), "violation", [hit["item"] for hit in hits])
    return {"requests": requests, "hits": [],
            "permitted": sorted({name for r in restrictions for name in r["permitted"]}),
            "restrictions": restrictions, "policy": version()}
