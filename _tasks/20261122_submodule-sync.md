# サブモジュール同期ログ 2026-11-22

| サブモジュール | 追跡先 | 旧 | 新 | 判定 |
|---|---|---|---|---|
| `_creations-ai` | origin/master | 68a873a | 7dbd599 | UPDATED |

## 取り込み範囲

### `_creations-ai` 68a873a..7dbd599

```
7dbd599 chore: sync ai-dataset (creations-db@d6ca65e8) — ai_training allowed: 187 [skip ci]
64cc1e7 chore: sync ai-dataset (creations-db@a1c017ab) — ai_training allowed: 187 [skip ci]
2461188 chore: sync ai-dataset (creations-db@d9d0ce96) — ai_training allowed: 187 [skip ci]
```

```
 ai-dataset/build-info.json                         |    22 +-
 ai-dataset/image-index.json                        |     7 +-
 ai-dataset/index.json                              |     8 +-
 ai-dataset/manifest-training.jsonl                 |    62 +-
 ai-dataset/manifest.jsonl                          |   844 +-
 ai-dataset/policy.json                             |     2 +-
 ai-dataset/works/Works_CommonReferences.json       |     2 +-
 ai-dataset/works/Works_DestinyFoxRecords.json      |     2 +-
 ai-dataset/works/Works_FLInvestigator78.json       |     2 +-
 ai-dataset/works/Works_NumberTales.json            | 15328 ++++++++++++++++++-
 ai-dataset/works/Works_PastDivers.json             |     2 +-
 ai-dataset/works/Works_ShauErRiders.json           |     2 +-
 ai-dataset/works/Works_SinisterChangingGirls.json  |     2 +-
 ai-dataset/works/Works_StardustVsKaleidoscope.json |     2 +-
 ai-dataset/works/Works_UnauthedLogica.json         |     2 +-
 ai-dataset/works/Works_UnibyteLive.json            |     2 +-
 ai-dataset/works/Works_VirtuesUs.json              |     2 +-
 creations-db                                       |     2 +-
 18 files changed, 15946 insertions(+), 349 deletions(-)
```

### `_creations-ai/creations-db` 09b475e..d6ca65e（ネスト）

```
d6ca65e8 Merge pull request #68 from radiann-kswg/auto/aihints-structural-resync
1763f484 AIHints: 構造的再同期（自動生成）
a1c017ab Merge remote-tracking branch 'origin/develop' into addon-ai-tag
388d9a8e AIHints更新
5ac70a09 DB進捗更新(ナンバーテールズ)
90eb1583 Merge branch 'develop' into addon-ai-tag
8a5b2ad7 NumberTales の設定画に合わせて瞳・髪の共通外見を補完 (#67)
d9d0ce96 AIHintsの非公開DB判定とマージ後の回帰テストを修正
b4f63dc8 Merge branch 'develop' into addon-ai-tag
30792d7e AIオプトアウト機能強化など
```

```
 .github/copilot-instructions.md                    |    2 +
 AGENTS.md                                          |    2 +
 CHANGELOG.md                                       |   14 +
 .../2026-11-21_progress_issue67-aihints-common.md  |   33 +
 ...26-11-21_progress_review-next-implementation.md |   62 +
 data/Works_NumberTales/DataBases/db_Primary.json   | 1523 +++++++++++++++-----
 .../DataBases/db_SelfSecondary.json                |  139 +-
 .../DataBases/db_SemiPrimary.json                  |  249 ++++
 data/Works_NumberTales/DataBases/db_meta.json      |   46 +-
 .../Images/DB_Primary/concept/cnsp_imgNTS-95.png   |  Bin 0 -> 34248 bytes
 docs/ai-hints-usage.md                             |    7 +-
 docs/api-sw-spec.md                                |    8 +-
 docs/deploy-howto.md                               |    8 +
 docs/third-party-policy.md                         |    2 +
 pkg/cloudflare/scripts/migrate-common.mjs          |   47 +-
 pkg/cloudflare/scripts/migrate.mjs                 |   10 +-
 tests/data.shape.test.js                           |    4 +-
 tests/migrate-common.test.js                       |   37 +-
 tests/patch-aihints.gates.test.js                  |   37 +-
 tests/patch-aihints.optout-images.test.js          |   10 +-
 tests/patch-aihints.resync.test.js                 |   16 +
 tests/patch-appearance-detail.test.js              |    7 +
 tests/pkg.nodejs.test.js                           |    2 +-
 tools/patch-aihints.mjs                            |   35 +-
 24 files changed, 1848 insertions(+), 452 deletions(-)
```

## 最適化メモ

- 差分把握: CreationsAI の ai-dataset 再生成 3 回分。CreationsDB 側は NumberTales のキャラクター DB 拡充（db_Primary / db_SemiPrimary / db_SelfSecondary）、AIHints の構造的再同期、AI オプトアウト判定まわりのツール・テスト修正。
- 影響判定: `manifest.jsonl` の `character` レコードが 732 → 1511 件、`work_type_definitions` が 28 → 29 件に増加。レコードのフィールド名集合、`manifest-training.jsonl`・`image-index.json`・`index.json`・works JSON のキー構造は旧版と同一（キーパスの差分なし）。参照パスと API の変更なし。
- 実施した変更: なし（最適化不要。スキーマ・フィールド名・参照パスに変化がなく、データ件数の増加のみのため）。
- テスト結果: `GEMINI_API_KEY= OPENAI_API_KEY= NOVELAI_API_KEY= python -m pytest tests -q` → 176 passed

## 追加同期（11:50・手動。CreationsDB Issue #28 のクローズを受けて）

| サブモジュール | 追跡先 | 旧 | 新 | 結果 |
|---|---|---|---|---|
| `_creations-ai` | origin/master | 7dbd599 | 0100f30 | FF で取り込み |
| `_creations-ai/creations-db` | origin/addon-ai-tag | d6ca65e | a2d3a3f | FF で取り込み（CreationsAI 0100f30 が固定する版と一致） |

### 取り込んだ更新の内容

- CreationsDB #28（corefolder 完成イラストの収録拡充と characters タグ整備）の対応。NumberTales の完成絵ごとに、確認済みの登場人物と形態を記録した（`tools/sync-numbertales-art.mjs` ほか）。
- CreationsAI は、それを `images.arts[].characters` に投影する（本人が単一形態なら `form`、複数形態なら `form: null` と `forms`、未確認なら `form: null`）。`image-index.json`・`manifest.jsonl`・works JSON を再生成。

### 最適化メモ

- 本体の変更: なし。`images.arts[]` の既存の項目にキーが足されただけで、パスと既存キーは変わらない。
- テスト: `PYTHONUTF8=1` で `pytest` 186 passed（API キーは空）。
- 今後の候補（未着手）: コアフォルダの参照選びで `images.arts[].characters[].form` を使えば、その子が corefolder で描かれている完成絵だけを全体図に選べる。いまはパス（`/arts/corefolders/`）で判定している。

## 追加同期（19:50・手動。CreationsAI Issue #5 の対応を受けて）

| サブモジュール | 追跡先 | 旧 | 新 | 結果 |
|---|---|---|---|---|
| `_creations-ai` | origin/master | 0100f30 | d6c7070 | FF で取り込み（`scripts/daily-submodule-sync.ps1`） |
| `_creations-ai/creations-db` | origin/addon-ai-tag | a2d3a3f | 6491824 | `_creations-ai` の取り込みで追従（CreationsAI d6c7070 が固定する版と一致） |

### 取り込んだ更新の内容

- CreationsAI #5: 制作途中（`AI_Unready`）のレコードからの `_DBCrossLinkPath` 参照が、持ち主レコードの許可画像を索引から外していた件の修正（`scripts/build-dataset.js`・`scripts/lib/image-policy.test.js`）と `ai-dataset/` の再生成。
- CreationsDB `a2d3a3f..6491824`: NumberTales の DB 構想更新（`db_SemiPrimary.json` / `db_SelfSecondary.json` / `dict_Class.json` / `lot.md`）。データの追記だけ。

### 最適化メモ

- 確認: manifest の錦野歌嫁の `Images.concept_PNGName` が `cnsp_imgSCG-SSW`、錦野舞が `cnsp_imgSCG-NNE` に戻り、`image-index.json` にも 2 件載った。NumberTales `SemiPrimary` の `∞`・`%` の `conceptAlt_PNGName` は空のまま。
- `python -m src.pipeline.image_pipeline --nums SCG-SSW,SCG-S --form humanoid --dry-run --skip-canva` で、歌嫁の `official_references` が `cnsp_imgSCG-SSW.png` になることを確認。
- 本体の変更: なし（型・フィールド名・参照パス・API の変更なし）。
- テスト: `PYTHONUTF8=1` で `pytest` 186 passed。
- 気づいた点: `scripts/daily-submodule-sync.ps1` の本実行は、当日のログが既にあると上書きする。今回は朝の分を戻してから、この節を追記した。
