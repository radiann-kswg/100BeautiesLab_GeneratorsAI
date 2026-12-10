import pytest
import json
from argparse import Namespace

from src.mcp_server import server
from src.pipeline import correction_generator as correction, final_generator, final_review, image_pipeline


_CLEAN = dict(violations=[], missing=[], composition_issues=[], overall_ok=True, skipped=False)
_COUNTED = dict(tail_tips=[], numbers=[], figure_count=1)


@pytest.mark.parametrize("joint", [False, True])
def test_stage5_records_visible_and_unclear_tail_tips(tmp_path, monkeypatch, joint):
    original = tmp_path / "final.png"
    members = [final_review.Member({"data": {"Num": 25}}, "corefolder", {}, {})]
    left, right = {"position": "左端"}, {"position": "右端"}
    measured = {**_COUNTED, "tail_tips": [left],
                "unclear_tails": [{"position": "奥", "reason": "胴体で隠れる"}]}
    if joint:
        members.append(final_review.Member({"data": {"Num": 52}}, "corefolder", {}, {}))
        measured.update(figure_count=2, tail_tips=[left, right],
                        members=[{"position": "画面左", "tail_tips": [left]},
                                 {"position": "画面右", "tail_tips": [right]}])

    def vision(_prompt, images):
        assert images == [("数える対象の画像", original)]
        return measured

    monkeypatch.setattr(correction, "_vision", vision)
    monkeypatch.setattr(correction, "_analyze_rough_with_openai", lambda *_, **_kw: dict(_CLEAN))
    monkeypatch.setattr(correction, "check_joint_identity_mixing", lambda *_, **_kw: {"mixed": [], "skipped": False})
    log = {}
    selected = final_review.review_images([original], members, tmp_path, log, lambda *_: pytest.fail("unexpected retry"))
    assert selected == [original]
    inspection = log["stage5_inspection"]["final.png"]
    assert inspection["measurements"] == measured
    assert inspection["tail_counts"] == (
        ["画面左: 見える尾の先端 1 本（左端）", "画面右: 見える尾の先端 1 本（右端）"]
        if joint else ["見える尾の先端 1 本（左端）"]
    )
    assert inspection["unverified"] == []


@pytest.mark.parametrize("joint", [False, True])
@pytest.mark.parametrize("outcome", ["same", "new_issue", "incomplete", "clean"])
def test_stage5_keeps_only_a_completed_improvement(tmp_path, monkeypatch, joint, outcome):
    original, candidate = tmp_path / "first.png", tmp_path / "retry.png"
    members = [final_review.Member({"data": {"Num": 25}}, "corefolder", {}, {})]
    if joint:
        members.append(final_review.Member({"data": {"Num": 52}}, "corefolder", {}, {}))
    initial = dict(_CLEAN, missing=["耳: 設定の狐耳"], violations=["番号: 大きすぎる"])
    next_result = {
        "same": initial,
        "new_issue": dict(_CLEAN, violations=["配色: 袖の色が違う"]),
        "incomplete": correction._unverified("応答なし"),
        "clean": _CLEAN,
    }[outcome]
    seen = []

    def inspect(image, spec, **_):
        seen.append(spec["inspection_subject"])
        if len(seen) in (1, len(members) + 1):
            return initial if image == original else next_result
        return _CLEAN

    def redraw(image, method, prompt):
        assert image == original and method == "redraw" and "設定の狐耳" in prompt
        return [candidate]

    monkeypatch.setattr(correction, "_analyze_rough_with_openai", inspect)
    monkeypatch.setattr(final_review, "measure", lambda *_, **_kw: _COUNTED)
    monkeypatch.setattr(correction, "check_joint_identity_mixing", lambda *_, **_kw: {"mixed": [], "skipped": False})
    log = {}
    kept = final_review.review_images([original], members, tmp_path, log, redraw)
    assert kept == [candidate if outcome == "clean" else original]
    retry, = log["stage5_retries"]
    assert retry["accepted"] is (outcome == "clean")
    assert len(log["stage5_inspection"]) == 2
    assert len(log["stage5_inspection"]["first.png"]["members"]) == len(members)
    assert all(bool(name) is joint for name in seen)


@pytest.mark.parametrize("first_accepted", [False, True])
def test_stage5_stops_redrawing_after_a_rejected_redraw(tmp_path, monkeypatch, first_accepted):
    # 描き直しが 1 回採用されなかった実行では、残りの清書を描き直さない（指摘は残す）。採用が続く間は描き直す
    finals = [tmp_path / "a.png", tmp_path / "b.png", tmp_path / "c.png"]
    flawed = dict(_CLEAN, missing=["耳: 設定の狐耳"])
    redrawn = []

    def inspect(image, spec, **_):
        return _CLEAN if first_accepted and image.name.startswith("retry_") else flawed

    def redraw(image, method, prompt):
        redrawn.append(image.name)
        return [tmp_path / f"retry_{image.name}"]

    monkeypatch.setattr(correction, "_analyze_rough_with_openai", inspect)
    monkeypatch.setattr(final_review, "measure", lambda *_, **_kw: _COUNTED)
    log = {}
    member = final_review.Member({"data": {"Num": 25}}, "corefolder", {}, {})
    kept = final_review.review_images(finals, [member], tmp_path, log, redraw)
    assert redrawn == (["a.png", "b.png", "c.png"] if first_accepted else ["a.png"])
    assert [path.name for path in kept] == ([f"retry_{name}" for name in redrawn] if first_accepted
                                            else ["a.png", "b.png", "c.png"])
    assert ["skipped" in entry for entry in log["stage5_retries"]] == [False, not first_accepted, not first_accepted]
    assert set(log.get("stage5_checks", {})) == (set() if first_accepted else {"a.png", "b.png", "c.png"})
    # 合同は構図ごとに入り直す。同じログなら、次の呼び出しでも打ち切りが続く
    final_review.review_images([tmp_path / "d.png"], [member], tmp_path, log, redraw)
    assert ("d.png" in redrawn) == first_accepted


_TAIL_COUNT = "尾の本数と束構成: 正典は上段が2束で計5本、下段が1束で3本の計8本だが、検査対象は上段6本、下段3本の計9本。"


@pytest.mark.parametrize("issue, counted", [
    (_TAIL_COUNT, True),
    ("#058: 尻尾の本数: 設定より多い", True),
    ("尾が 9 本ある（設定は 8 本）", True),
    ("尾: 1 本足りない", True),
    ("しっぽが 3 本しか見えない", True),
    # 数や「足りない」を含んでいても、色・形・配置の指摘は本数の指摘に数えない（描き直しの対象に残す）
    ("尾の先端が 1 本だけオレンジ", False),
    ("尾の先端が 1 本しかオレンジでない（原典では全てオレンジ）", False),
    ("尾の形: 原典より丸みが足りない", False),
    ("尾の毛量が多い", False),
    ("尾の配色: 原典では 3 本が橙だが、検査対象は 1 本だけ", False),
    ("尾の本数は合っているが、先端の色が違う", False),
    ("尾の本数は8本で合っているが、先端の色が違う", False),
    ("尾の本数は設定どおり 8 本だが、先端の色が違う", False),
    ("配色: 尾の先端が白い（原典は8本すべて橙）", False),
    ("尾の本数は合っていない", True),
    ("尾の本数は 9 本で、設定の 8 本と一致しない", True),
    ("尾の本数は 9 本で、設定の 8 本と一致していない", True),
    ("尾の本数は 9 本で、設定の 8 本と一致しておらず、1 本多い", True),
    ("尾の本数が設定と一致しません", True),
    ("尾の本数は合っていません", True),
    ("尾の本数は設定どおりではない", True),
    ("尾の本数は設定と同じで、束の分かれ方だけが違う", False),
    # 本数と一緒に形も述べた指摘は、形を直すために描き直しの対象に残す
    ("尾の形: 原典は8本だが、検査対象は先端が丸い", False),
    ("尾の本数と形: 9本あり、原典にある枝分かれがない", False),
    # 本数と一緒に尾以外の部位も述べた指摘は、その部位を直すために描き直しの対象に残す
    ("尾の本数が9本で設定より1本多く、左耳も欠けている", False),
    ("尾が 7 本しかない。また耳が無い", False),
    ("尾の本数が 1 本足りない", True),
    # 区分が体数の指摘と、手指・翼・小物も述べた指摘は、本数の話を含んでいても描き直しの対象に残す
    ("#058: 体数: 同じキャラクターが2体おり、どちらも尾が9本（設定は8本）", False),
    ("同じキャラクターが2体おり、どちらも尾が9本（設定は8本）", False),
    ("尾の本数が9本で設定より1本多く、右手の指も欠けている", False),
    ("尾が7本しかない。また翼が無い", False),
    ("尾の本数が1本足りず、首輪がない", False),
    ("尾が9本で1本多い。指が6本ある", False),
    # 一覧に無い部位でも、数の言葉の無い句や「〜も無い」があれば本数だけの指摘に数えない
    ("尾が7本しかない、ベルトが見当たらない", False),
    ("尾が7本しかなくベルトも無い", False),
    ("番号: 尾の本数が違う", False),
    # 数の言葉があっても、尾の本数の話に出てこない語（ベルト）が残る指摘は本数だけの指摘に数えない
    ("尾が7本しかない。ベルトが1本余分に付いている", False),
    ("尾が7本しかなくベルトが無い", False),
    # ひらがなで書いた別の物も同じ（句を分けた例と、分けない例）
    ("尾が7本しかない。ひもが1本多い", False),
    ("尾が7本しかなくひもがない", False),
    ("尾が7本しかなくひもが1本多い", False),
    ("尾が7本しかない。ひもの本数が違う", False),
    # 数と尾の話の語だけでできていても、形・配置を述べた句は本数だけの指摘に数えない
    ("尾が7本しかない。1本だけたれている", False),
    ("尾の本数が9本で1本多く、9本とも設定の上段ではなく下段に描かれている", False),
    ("尾が9本あり、上段に描かれている", False),
    ("尾が7本しかない。1本が折れている", False),
    ("尾が7本しかない。上段の1本が下段に描かれている", False),
    ("尾が7本しかない。上段の1本が下段にある", False),
    ("尾が9本あり、9本が下段に描かれている", False),
    ("尾が 9 本で 1 本多い", True),
    ("正典は上段に 5 本、下段に 3 本だが、検査対象は尾が下段に 9 本描かれている", False),
    ("尾の本数: 正典は上段に 5 本、下段に 3 本だが、検査対象は下段に 9 本描かれている", True),
    ("尾が 9 本描かれているが、設定は 8 本", True),
    ("しっぽが 9 本あり、設定より 1 本多い", True),
    ("尾が 7 本しかない。Tシャツの線が 2 本多い", False),
    ("尾は実際には 9 本描かれており、設定の 8 本より 1 本多い", True),
    ("尾の本数が 1 本不足している", True),
    ("配色: 尾の先端が 1 本しかオレンジになっておらず、残りが白い", False),
    ("蛇足: 尾の付け根に余分なリボンがある", False),
    ("配色: 尾の先端が 1 本だけオレンジ（正典は 8 本とも白）", False),
    ("尾の先端が 1 本だけオレンジ（正典は 8 本とも白）", False),
    ("#058: 配色: 尾の本数ぶんの先端が白い（正典は 8 本）", False),
    ("耳: 設定の狐耳", False),
])
def test_tail_count_issue_matches_only_count_discrepancies(issue, counted):
    assert correction.tail_count_issue(issue) is counted


def test_tail_count_issue_reads_past_the_subject_name():
    # 検査の指摘は「人物名: 指摘」で届く。人物名を渡せば外して判定し、渡さなければ知らない語として False に倒す
    reason = f"58(イソヤ): {_TAIL_COUNT}"
    assert correction.tail_count_issue(reason, ("85(ハッコ)", "58(イソヤ)")) is True
    assert correction.tail_count_issue(reason) is False
    assert correction.tail_count_issue("58(イソヤ): 耳と尾: 尾が 7 本しかない", ("58(イソヤ)",)) is False


@pytest.mark.parametrize("extra, redrawn", [
    ([], []),                                     # 尾の本数だけ: 指摘は残し、描き直さない
    (["尾の先端が 1 本だけオレンジ"], ["redraw"]),   # 色の指摘は本数の指摘に数えない
    (["尾の形: 原典より丸みが足りない"], ["redraw"]),  # 形の指摘も同じ
    (["左右反転: 番号"], ["side_edit"]),            # 左右の反転は部分修正だけ行う
])
def test_stage5_does_not_redraw_for_a_tail_count_alone(tmp_path, monkeypatch, extra, redrawn):
    # 2026-12-03 の 58: 検査・数え上げ・Tripo が 9 本で一致し、描き直しても 9 本のままで不採用だった
    finals = [tmp_path / "a.png", tmp_path / "b.png"]
    flawed = dict(_CLEAN, violations=[_TAIL_COUNT, *extra])
    methods = []

    def redraw(image, method, prompt):
        methods.append(method)
        assert "計9本" in prompt or method == "side_edit"
        return [tmp_path / f"retry_{image.name}"]

    monkeypatch.setattr(correction, "_analyze_rough_with_openai", lambda *_, **_kw: flawed)
    monkeypatch.setattr(final_review, "measure", lambda *_, **_kw: _COUNTED)
    log = {}
    member = final_review.Member({"data": {"Num": 58}}, "corefolder", {}, {})
    assert final_review.review_images(finals[:1], [member], tmp_path, log, redraw) == finals[:1]
    assert methods == redrawn
    assert log["stage5_checks"]["a.png"][0].endswith(_TAIL_COUNT)
    skipped = [entry.get("skipped") for entry in log["stage5_retries"] if entry["method"] == "redraw"]
    assert skipped == ([None] if redrawn == ["redraw"] else ["尾の本数の指摘だけのため、描き直しを省略"])
    if not redrawn:
        # 省いた描き直しは「不採用」に数えない。次の清書に別の指摘があれば描き直す
        monkeypatch.setattr(correction, "_analyze_rough_with_openai",
                            lambda *_, **_kw: dict(_CLEAN, missing=["耳: 設定の狐耳"]))
        final_review.review_images(finals[1:], [member], tmp_path, log, redraw)
        assert methods == ["redraw"]


def test_stage5_rejects_side_edit_when_composition_changes(tmp_path, monkeypatch):
    original, candidate = tmp_path / "original.png", tmp_path / "changed.png"
    spec = final_review.Member({}, "corefolder", {}, {})
    verdicts = iter([dict(_CLEAN, violations=["左右反転: 番号"]), _CLEAN])
    monkeypatch.setattr(correction, "_analyze_rough_with_openai", lambda *_, **_kw: next(verdicts))
    monkeypatch.setattr(final_review, "measure", lambda *_, **_kw: _COUNTED)
    monkeypatch.setattr(correction, "check_side_edit",
                        lambda *_: {"accepted": False, "rest_preserved": False})

    def redraw(image, method, text):
        assert image == original and method == "side_edit" and "画面全体" in text
        return [candidate]

    log = {}
    assert final_review.review_images([original], [spec], tmp_path, log, redraw) == [original]
    assert log["stage5_retries"][0]["side_edit_check"]["rest_preserved"] is False


def test_failed_stage4_repair_is_not_a_final_reference(tmp_path, monkeypatch):
    rough, clean = tmp_path / "first.png", tmp_path / "second.png"
    rough.touch()
    clean.touch()
    bad = dict(_CLEAN, overall_ok=False, violations=["左右反転: 番号"])
    monkeypatch.setattr(correction, "_analyze_rough_with_openai",
                        lambda image, *_, **_kw: bad if image == rough else _CLEAN)
    monkeypatch.setattr(correction, "_apply_correction_openai", lambda *_, **_kw: [])
    monkeypatch.setattr(correction, "_apply_correction_gemini", lambda *_, **_kw: [])
    result = correction.correct_rough_images({}, "corefolder", {"gemini": [rough, clean]}, {}, {}, tmp_path)
    assert result["passed"] == result["all"] == [clean]
    assert result["needs_regen"] == [rough]

    def synth(_record, _form, rough_paths, **_):
        assert rough_paths == [clean]
        return [clean]

    monkeypatch.setattr(final_generator, "_synthesize_with_gemini", synth)
    assert final_generator.generate_final_images({}, "corefolder", result, tmp_path, skip_canva=True)["all"] == [clean]


def test_mcp_reports_joint_stage4_and_stage5_details(tmp_path, monkeypatch):
    monkeypatch.setattr(server.output_sink, "publish", lambda *_, **_kw: [])
    monkeypatch.setattr(server.output_sink, "publish_intermediate", lambda *_, **_kw: [])
    monkeypatch.setattr(server.output_sink, "current_sink", lambda: "local")
    result = image_pipeline.MultiCharPipelineResult([25, 52], ["corefolder", "corefolder"], "work", str(tmp_path))
    result.stage4_paths = {"char_025": ["25.png"], "char_052": ["52.png"], "best_per_char": ["25.png", "52.png"]}
    result.stage5_inspection = {"final.png": {"members": {"25": _CLEAN, "52": _CLEAN}}}
    result.stage5_retries = [{"accepted": False}]
    result.style_gate = {"25.png": {"score": 2, "colour": False}}
    result.stage5_canva_skipped = ["1 枚目: Canva の API が HTTP 401 を返しました。元画像のまま"]
    response = server._run_and_publish(result)
    assert response["stage_summary"]["stage4"]["count"] == 2
    assert response["stage5_inspection"] == result.stage5_inspection
    assert response["stage5_retries"] == result.stage5_retries
    assert response["style_gate"] == result.style_gate
    assert response["stage5_canva_skipped"] == result.stage5_canva_skipped


@pytest.mark.parametrize("official_marks", [[], [{"MarkPosition_EN": "halo, brooch, and wings"}]])
def test_counted_duplicate_numbers_respect_official_locations(tmp_path, monkeypatch, official_marks):
    original = tmp_path / "first.png"
    member = final_review.Member({"data": {"Num": 666}}, "corefolder", {}, {})
    counted = dict(_COUNTED, numbers=[{"text": "666", "position": "光輪"}, {"text": "666", "position": "翼"}])
    monkeypatch.setattr(correction, "_analyze_rough_with_openai", lambda *_, **_kw: dict(_CLEAN))
    monkeypatch.setattr(final_review, "measure", lambda *_, **_kw: counted)
    monkeypatch.setattr(correction, "_vision",
                        lambda *_: {"numbers": [{"index": 1, "on": "character"}, {"index": 2, "on": "character"}]})
    monkeypatch.setattr(correction, "form_number_marks", lambda *_: official_marks)
    log = {}
    final_review.review_images([original], [member], tmp_path, log, lambda *_: [])
    # 原典が複数箇所を指定するなら重複とせず、描き直しも走らせない
    assert bool(log.get("stage5_retries")) is not official_marks


@pytest.mark.parametrize("answer, unverified", [
    ({"numbers": [{"index": 1, "on": "character"}, {"index": 2, "on": "background"}]}, None),
    (RuntimeError("refused"), "数えた番号が本人のものか未確認: refused"),
    # 見分けられないという答えも、本人のものなら重複になるので未確認として残す
    ({"numbers": [{"index": 1, "on": "character"}, {"index": 2, "on": "unclear"}]},
     "数えた番号が本人のものか見分けられない: 壁の時計"),
    ({"numbers": [{"index": 1, "on": "background"}, {"index": 2, "on": "unclear"}]}, None),
    # 鏡や水面に映った同じ印字は、2 か所目として数えない
    ({"numbers": [{"index": 1, "on": "character"}, {"index": 2, "on": "reflection"}]}, None),
])
def test_counted_numbers_off_the_character_are_not_duplicates(tmp_path, monkeypatch, answer, unverified):
    original = tmp_path / "first.png"
    member = final_review.Member({"data": {"Num": 12}}, "humanoid", {}, {})
    counted = dict(_COUNTED, numbers=[{"text": "12", "position": "胸"}, {"text": "12", "position": "壁の時計"}])

    def vision(*_):
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(correction, "_analyze_rough_with_openai", lambda *_, **_kw: dict(_CLEAN))
    monkeypatch.setattr(final_review, "measure", lambda *_, **_kw: counted)
    monkeypatch.setattr(correction, "_vision", vision)
    monkeypatch.setattr(correction, "form_number_marks", lambda *_: [])
    log = {}
    final_review.review_images([original], [member], tmp_path, log, lambda *_: [])
    # 背景の時計が本人と同じ番号でも重複にしない。場所を確かめられなければ、指摘せず未確認として残す
    assert not log.get("stage5_retries")
    assert log.get("stage5_unverified", {}).get(original.name) == unverified
    assert log["stage5_inspection"][original.name]["members"]["#012"]["violations"] == []


def test_an_unclear_hidden_number_is_reported_only_when_it_could_be_a_finding(monkeypatch):
    record = {"data": {"Num": 58}}
    monkeypatch.setattr(correction, "form_without_number", lambda *_: True)
    unclear = {"numbers": [{"text": "58", "position": "窓の札", "on": "unclear"}]}
    assert correction.unclear_own_numbers(unclear, record, "corefolder") == ["窓の札"]
    # 本人に見えている番号がすでに指摘になっていれば、見分けられない数字を重ねて残さない
    shown = {"numbers": [*unclear["numbers"], {"text": "58", "position": "胸", "on": "character"}]}
    assert correction.unclear_own_numbers(shown, record, "corefolder") == []
    assert correction.unclear_own_numbers({"numbers": [{"text": "58", "on": "background"}]}, record, "corefolder") == []


def test_a_reflected_number_shows_a_hidden_number_but_is_not_a_second_print(monkeypatch):
    record = {"data": {"Num": 58}}
    chest = {"text": "58", "position": "胸", "on": "character"}
    mirror = {"text": "58", "position": "鏡の中の胸", "on": "reflection"}
    monkeypatch.setattr(correction, "form_number_marks", lambda *_: [])
    monkeypatch.setattr(correction, "form_without_number", lambda *_: False)
    assert correction.counted_number_issues({"numbers": [chest, mirror]}, record, "humanoid") == []
    assert correction.counted_number_issues({"numbers": [chest, chest]}, record, "humanoid") == ["番号: 58 が 胸、胸 に重複"]
    # 番号の隠れる形態では、映った像に見えている番号も「見えている」と数える
    monkeypatch.setattr(correction, "form_without_number", lambda *_: True)
    assert correction.counted_number_issues({"numbers": [mirror]}, record, "corefolder") == [
        "番号: この形態では隠れている番号 58 が見える"]


def test_joint_redraw_puts_the_final_first_and_uses_the_matching_prompt(tmp_path, monkeypatch):
    from src.pipeline import stage_cli
    original, render = tmp_path / "joint.png", tmp_path / "render.png"
    members = [final_review.Member({"data": {"Num": n}}, "corefolder", {}, {}) for n in (25, 52)]
    calls = []
    monkeypatch.setattr(image_pipeline, "_compose_multi_char",
                        lambda _rec, _form, refs, prompt, *_a, **_kw: calls.append((refs, prompt)) or [])
    monkeypatch.setattr(final_review, "review_images",
                        lambda images, _m, _d, _log, redraw, **_kw: redraw(images[0], "redraw", "直す") and [])
    image_pipeline._review_joint_finals([original], members, [None, None], [render], tmp_path,
                                        "#Works_NumberTales", "RETRY", {})
    (refs, prompt), = calls
    assert refs == [original, render] and prompt.endswith("RETRY")

    # 分割 CLI は構図ガイド無しで合成するが、描き直しには清書を参照1にしたプロンプトを渡す
    chars = {str(n): {"record": {"data": {"Num": n}}, "best": [str(render)], "spec": {}} for n in (25, 52)}
    state = {"mode": "combined", "nums": [25, 52], "form": "corefolder",
             "work_key": "#Works_NumberTales", "chars": chars, "stages_done": []}
    (tmp_path / "pipeline_state.json").write_text(json.dumps(state), encoding="utf-8")
    seen = {}
    monkeypatch.setattr(stage_cli, "_compose_multi_char",
                        lambda *_a, **kw: seen.update(first=kw["composition_prompt"]) or [original])
    monkeypatch.setattr(stage_cli, "_review_joint_finals",
                        lambda synth, *args, **_kw: seen.update(retry=args[5]) or [])
    monkeypatch.setattr(stage_cli, "finish_canva", lambda *_a, **_kw: {})
    stage_cli.cmd_stage5(Namespace(run_dir=str(tmp_path), count=1))
    assert "構図ガイド" not in seen["first"]
    assert "参照1 (構図ガイド)" in seen["retry"] and "- 参照2: #025 " in seen["retry"]


def test_side_edit_follows_a_rejected_redraw_when_laterality_remains(tmp_path, monkeypatch):
    # 2026-12-02: 25 の番号の左右反転が配色などと一緒に出ると描き直しだけで終わり、反転が残り続けた
    original, redrawn, fixed = tmp_path / "first.png", tmp_path / "retry.png", tmp_path / "side.png"
    member = final_review.Member({}, "corefolder", {}, {})
    mixed = dict(_CLEAN, violations=["左右反転: 番号「25」、本人の左胸、画面左→画面右", "配色: 耳の内側"])
    verdicts = {original: mixed, redrawn: dict(mixed, missing=["耳: 狐耳"]), fixed: dict(_CLEAN, violations=["配色: 耳の内側"])}
    monkeypatch.setattr(correction, "_analyze_rough_with_openai", lambda image, *_, **_kw: verdicts[image])
    monkeypatch.setattr(final_review, "measure", lambda *_, **_kw: _COUNTED)
    monkeypatch.setattr(correction, "check_side_edit", lambda *_: {"accepted": True})
    calls = []

    def redraw(image, method, text):
        calls.append((image, method))
        return [redrawn if method == "redraw" else fixed]

    log = {}
    assert final_review.review_images([original], [member], tmp_path, log, redraw) == [fixed]
    assert calls == [(original, "redraw"), (original, "side_edit")]       # 描き直しは悪化して棄却、元の清書を部分修正
    redo, side = log["stage5_retries"]
    assert not redo["accepted"] and side["accepted"]
    assert len(side["reason"]) == 1 and side["reason"][0].endswith(mixed["violations"][0])   # 左右の指摘だけを渡す


def test_rough_order_puts_laterality_findings_last():
    order = correction.rough_order({"a": ["左右反転: 番号"], "b": ["配色: 袖", "番号: 大きい"], "c": []})
    assert sorted(["a", "b", "c"], key=order) == ["c", "b", "a"]


def test_split_cli_stage4_batch_puts_laterality_findings_last():
    # 分割 CLI も通しの実行と同じ並べ方にする。先頭が合同の清書の参照（best）になる（PR #66 のレビュー）
    from src.pipeline import stage_cli
    s4 = {}
    stage_cli._record_stage4_batch(s4, {
        "passed": [], "corrected": ["flip.png", "two.png"],
        "findings": {"flip.png": ["左右反転: 番号"], "two.png": ["配色: 袖", "番号: 大きい"]},
    }, ["flip.png", "two.png"])
    assert s4["all"] == ["two.png", "flip.png"]


def test_side_edit_keeps_the_rest_and_the_number_on_its_ground(tmp_path, monkeypatch):
    # 2026-12-07 の 16+61: 部分修正で番号は正しい側に直ったが、色が変わり紋章が写って採用されなかった
    original, fixed = tmp_path / "first.png", tmp_path / "side.png"
    member = final_review.Member({}, "humanoid", {}, {})
    flipped = dict(_CLEAN, violations=["左右反転: フードの「61」、本人の左側、斜め前向き、画面左→画面右"])
    monkeypatch.setattr(correction, "_analyze_rough_with_openai",
                        lambda image, *_, **_kw: flipped if image == original else _CLEAN)
    monkeypatch.setattr(final_review, "measure", lambda *_, **_kw: _COUNTED)
    monkeypatch.setattr(correction, "check_side_edit", lambda *_: {"accepted": True})
    prompts = []
    final_review.review_images([original], [member], tmp_path, {},
                               lambda _image, method, text: prompts.append((method, text)) or [fixed])
    (method, text), = prompts
    assert method == "side_edit"
    assert all(line in text for line in final_review.SIDE_EDIT_KEEP)


def test_side_edit_subjects_are_the_members_named_in_the_findings():
    names = ["16(ソロク)", "61(ロクイチ)"]
    text = "直す\n- 61(ロクイチ): 左右反転: フードの番号"
    assert final_review.side_edit_subjects(text, names) == ["61(ロクイチ)"]
    assert final_review.side_edit_subjects("- 25（1体目）: 左右反転: 番号", ["25", "52"]) == ["25"]
    assert final_review.side_edit_subjects("直す", names) == names        # 名前が無ければ全員分を渡す


def test_joint_side_edit_attaches_only_the_flagged_members_references(tmp_path, monkeypatch):
    original = tmp_path / "joint.png"
    members = [final_review.Member({"data": {"Num": n}}, "humanoid", {"detail_reference_paths": [f"part{n}.png"]}, {})
               for n in (16, 61)]
    monkeypatch.setattr(image_pipeline, "official_style_refs", lambda prompts: [])
    monkeypatch.setattr(image_pipeline, "extract_char_name",
                        lambda record, fallback="": {16: "16(ソロク)", 61: "61(ロクイチ)"}[record["data"]["Num"]])
    seen = {}
    monkeypatch.setattr(image_pipeline, "_compose_multi_char",
                        lambda *_a, **kw: seen.update(kw) or [])
    monkeypatch.setattr(final_review, "review_images",
                        lambda images, _m, _d, _log, redraw, **_kw: redraw(
                            images[0], "side_edit", "直す\n- 61(ロクイチ): 左右反転: フードの番号") and [])
    image_pipeline._review_joint_finals([original], members, [None, None], [], tmp_path,
                                        "#Works_NumberTales", "RETRY", {})
    assert seen["detail_refs"] == ["part61.png"] and seen["edit_from"] == original


def test_joint_prompt_warns_against_mirroring_paired_characters(monkeypatch):
    from src.pipeline import correction_generator
    records = [{"data": {"Num": 16}}, {"data": {"Num": 61}}]
    monkeypatch.setattr(correction_generator, "_one_sided_lines", lambda record, form: ["- 番号 / character's Left"])
    assert "左右対称にそろえない" in "\n".join(image_pipeline._mirror_pair_lines(records, ["humanoid"] * 2))
    assert image_pipeline._mirror_pair_lines(records[:1], ["humanoid"]) == []
    monkeypatch.setattr(correction_generator, "_one_sided_lines", lambda record, form: [])
    assert image_pipeline._mirror_pair_lines(records, ["humanoid"] * 2) == []
