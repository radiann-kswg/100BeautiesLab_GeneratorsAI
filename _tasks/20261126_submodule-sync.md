# サブモジュール同期ログ 2026-11-26

| サブモジュール | 追跡先 | 旧 | 新 | 判定 |
|---|---|---|---|---|
| `_creations-ai` | origin/master | cbf732e | 8534de7 | UPDATED |

## 取り込み範囲

### `_creations-ai` cbf732e..8534de7

```
8534de7 chore: sync ai-dataset (creations-db@fdb3b0c3) — ai_training allowed: 187 [skip ci]
```

```
 ai-dataset/build-info.json                         |  4 ++--
 ai-dataset/image-index.json                        |  2 +-
 ai-dataset/index.json                              |  4 ++--
 ai-dataset/manifest-training.jsonl                 | 22 +++++++++++-----------
 ai-dataset/manifest.jsonl                          | 22 +++++++++++-----------
 ai-dataset/policy.json                             |  2 +-
 ai-dataset/works/Works_CommonReferences.json       |  2 +-
 ai-dataset/works/Works_DestinyFoxRecords.json      |  2 +-
 ai-dataset/works/Works_FLInvestigator78.json       |  2 +-
 ai-dataset/works/Works_NumberTales.json            |  2 +-
 ai-dataset/works/Works_PastDivers.json             |  2 +-
 ai-dataset/works/Works_ShauErRiders.json           |  2 +-
 ai-dataset/works/Works_SinisterChangingGirls.json  |  2 +-
 ai-dataset/works/Works_StardustVsKaleidoscope.json |  2 +-
 ai-dataset/works/Works_UnauthedLogica.json         |  2 +-
 ai-dataset/works/Works_UnibyteLive.json            |  2 +-
 ai-dataset/works/Works_VirtuesUs.json              |  2 +-
 creations-db                                       |  2 +-
 18 files changed, 40 insertions(+), 40 deletions(-)
```

### `_creations-ai/creations-db` 6491824..fdb3b0c (ネスト)

```
fdb3b0c3 Merge branch 'develop' into addon-ai-tag
ac47e561 Merge pull request #73 from radiann-kswg/claude/issue63-image-costume-map
874f249a fix(addon): 再同期で arts の手入力行（共通指定・参考用・複数衣装）を消さない (#63)
08061bcc data(addon): #60 B/C の衣装差分画像を参考用として対応表へ反映 (#63)
a2cf4c90 feat(addon): 画像ごとの形態・衣装・参考用区分を Images_Appearance で扱う (#63)
aeb88332 Merge pull request #70 from radiann-kswg/claude/json-db-initial-display-order-5260fd
261f00d0 fix(characters): リンク指定なしの初期表示を db_meta.json の先頭タイトルにする
5c3fe2fe Merge pull request #69 from radiann-kswg/dependabot/npm_and_yarn/dev-minor-patch-cdc78de702
cf0df6a1 chore(deps-dev): bump the dev-minor-patch group with 3 updates
```

```
 .github/copilot-instructions.md                    |   2 +-
 AGENTS.md                                          |   2 +-
 CHANGELOG.md                                       |  12 +
 ...026-11-24_progress_issue63-image-costume-map.md |  60 ++++
 data/Works_NumberTales/DataBases/db_Primary.json   |  66 ++++
 .../DataBases/db_SemiPrimary.json                  |  16 +
 data/db_type.json                                  |   4 +-
 docs/appearance-detail-tools.md                    |  21 +-
 docs/schema-meta-processing.md                     |   2 +-
 package-lock.json                                  | 332 ++++++++++++++-------
 package.json                                       |   6 +-
 pages/characters.html                              |   2 +-
 pages/characters.js                                |   7 +-
 tests/data.images-appearance.test.js               |  98 ++++++
 tests/pages.characters.ui-output.test.js           |  13 +
 tests/sync-numbertales-art.test.js                 |  34 ++-
 tools/sync-numbertales-art.mjs                     |  43 ++-
 17 files changed, 583 insertions(+), 137 deletions(-)
```

## 最適化メモ

### 差分把握

- CreationsAI 本体はデータセットの再生成のみ（`build-info.json` / `index.json` / `policy.json` / 各作品 JSON の生成日時と `submodule_commit`、`manifest*.jsonl` の 11 レコード）。
- manifest の実質的な変化は、NumberTales の 5・25・35・44・66・68・69・85・222A・222B の `images.design_alt[]` の行に `characters`（これまで `null`）と `reference_only: true` が付いたこと。パスの増減は無い。
- 由来は CreationsDB#63（`Images_Appearance` に `designAlt_PNGPath` の参考用区分を追加、`db_type.json` の表示名変更、`characters.js` の初期表示修正、依存更新）。`ReferenceOnly` は「外見設定として収録せず画像参考だけにする」作者判断で、AI 利用可否とは独立（`docs/appearance-detail-tools.md`）。

### 影響判定

- `src/utils/dataset.py` の `collect_reference_images()` は、`design_alt` の行で `characters` が明示されると、ファイル名の判定を飛ばして ID の包含だけで採用する。旧 manifest と新 manifest で該当 10 キャラ × 2 形態の参照画像を比べたところ、44・66・85 の humanoid でハロウィンの集合絵 `art_sphericateDay-halloween2023A/B.png`（3 人が写る参考用の衣装差分、ファイル名にバッジなし）が新たに参照画像の上位へ入り、85 では部位図より前に並んでいた。他キャラの顔・配色の混入源になるため対応が必要と判断。
- その他（5・25・35・68・69・222A・222B）は旧来と同じ結果（ファイル名にバッジがあり、旧来から採用されていた）。
- `reference_only` 自体を全面的に除外すると、これまで採用していた本人の衣装差分（例: 25 の `chart_imgNTS-25,NTS-5-humanoidCoolerSeason.png`）まで落ちて挙動が広く変わるため、今回は採らない。

### 実施した変更

- `src/utils/dataset.py`: `design_alt` / `arts` の行が `reference_only: true` のときは、`characters` に含まれることに加えて、ファイル名の判定（`_looks_like_target_character`）も通ることを条件にした。新 manifest でも 10 キャラ × 2 形態の参照画像が旧 manifest と完全一致することを確認。
- `tests/test_badge_reference_images.py`: 44・66・85 の humanoid 参照にハロウィンの集合絵が入らない回帰テストを追加（修正前のコードで失敗することを確認）。
- docs / README / AGENTS.md: `design_alt` の `characters` の扱いを記述した箇所は無いため変更なし。

### テスト結果

- `GEMINI_API_KEY= OPENAI_API_KEY= NOVELAI_API_KEY= python -m pytest tests -q` → 187 passed（`requirements.txt` と `requirements-mcp.txt` を入れた venv で実行。システムの Python は PIL が壊れていたため使わず）。
