# サブモジュール更新ログ (20261128)

## 判定表

| サブモジュール | 追跡先 | 旧 | 新 | 判定 |
|---|---|---|---|---|
| `_creations-ai` | origin/master | 7404f01 | 9de1627 | UPDATED |
| `_creations-ai/creations-db`（ネスト） | CreationsAI の記録に追従 | 56c0c82 | 6fc55c7 | UPDATED |

## 取り込み範囲

### `_creations-ai` 7404f01..9de1627

```
9de1627 chore: sync ai-dataset (creations-db@6fc55c78) — ai_training allowed: 187 [skip ci]
```

```
 ai-dataset/build-info.json                         |  4 ++--
 ai-dataset/image-index.json                        |  2 +-
 ai-dataset/index.json                              |  4 ++--
 ai-dataset/manifest-training.jsonl                 |  4 ++--
 ai-dataset/manifest.jsonl                          |  8 ++++----
 ai-dataset/policy.json                             |  2 +-
 ai-dataset/works/Works_CommonReferences.json       |  2 +-
 ai-dataset/works/Works_DestinyFoxRecords.json      |  2 +-
 ai-dataset/works/Works_FLInvestigator78.json       |  2 +-
 ai-dataset/works/Works_NumberTales.json            |  2 +-
 ai-dataset/works/Works_PastDivers.json             |  2 +-
 ai-dataset/works/Works_ShauErRiders.json           |  2 +-
 ai-dataset/works/Works_SinisterChangingGirls.json  | 14 +++++++-------
 ai-dataset/works/Works_StardustVsKaleidoscope.json |  2 +-
 ai-dataset/works/Works_UnauthedLogica.json         |  2 +-
 ai-dataset/works/Works_UnibyteLive.json            |  2 +-
 ai-dataset/works/Works_VirtuesUs.json              |  2 +-
 creations-db                                       |  2 +-
 18 files changed, 30 insertions(+), 30 deletions(-)
```

### `_creations-ai/creations-db` 56c0c82..6fc55c7

```
6fc55c78 Merge branch 'develop' into addon-ai-tag
4a0534ae DB構想追加(豹変系女子)
```

```
 data/Dictionaries/dict_RaceType.json               |  6 ++++
 .../DataBases/db_SemiPrimary.json                  | 40 ++++++++++++++++++++--
 2 files changed, 44 insertions(+), 2 deletions(-)
```

## 最適化メモ

- 差分把握: CreationsDB は「DB構想追加(豹変系女子)」で `dict_RaceType.json` に `Half-Humanoid`（basis: Human / Humanoid）を追加し、豹変系女子 `db_SemiPrimary.json` の 2 レコード（旧 id `2` / `7`）に名前を付与。CreationsAI はそれに合わせて ai-dataset を再生成（`ai_training allowed: 187` は据え置き）。
- 影響判定: `manifest-training.jsonl` の character は 187 件で旧版と同数・同じ id 集合（変わったのは header の生成時刻と `dict_RaceType` 辞書行だけ）。id が変わった豹変系女子 SemiPrimary の 2 件は `isPrivate: true` で `ai_training.allowed: false` のまま、学習・生成の対象外。RaceType は辞書駆動で読み、値の固定リストを持たないので、辞書への追加でコードの変更は要らない。スキーマ・フィールド名・API・参照パスの変更なし。
- 実施した変更: 最適化不要（gitlink の追従とこのログのみ）。
- テスト結果: 課金 API キーを空にして `python -m pytest tests -q` → 223 passed。

---

## 追加同期 (_creations-ai 9de1627..0deec4f)

上流でナンバーテールズの DB 構造が大きく変わったため、同日に追加で同期した。

### 判定表

| サブモジュール | 追跡先 | 旧 | 新 | 判定 |
|---|---|---|---|---|
| `_creations-ai` | origin/master | 9de1627 | 0deec4f | UPDATED |
| `_creations-ai/creations-db`（ネスト） | CreationsAI の記録に追従 | 6fc55c7 | 92e9753 | UPDATED |

### `_creations-ai` 9de1627..0deec4f

```
0deec4f chore: sync ai-dataset (creations-db@92e97536) — ai_training allowed: 187 [skip ci]
766eab9 chore: sync ai-dataset (creations-db@8f2a9770) — ai_training allowed: 187 [skip ci]
79e3a7f chore: sync ai-dataset (creations-db@9212b3d9) — ai_training allowed: 187 [skip ci]
ed06921 chore: sync ai-dataset (creations-db@14bd1dfb) — ai_training allowed: 187 [skip ci]
f798fe5 chore: sync ai-dataset (creations-db@ba600515) — ai_training allowed: 187 [skip ci]
b28073c chore: sync ai-dataset (creations-db@b659304e) — ai_training allowed: 187 [skip ci]
7a0f0d2 chore: sync ai-dataset (creations-db@93b179b5) — ai_training allowed: 187 [skip ci]
```

18 files changed, 254 insertions(+), 198 deletions(-)（`manifest.jsonl`・`image-index.json`・`works/Works_NumberTales.json` が主。ほかの作品の `works/*.json` は生成時刻のみ）

### `_creations-ai/creations-db` 6fc55c7..92e9753

```
92e9753 data(addon): 80・333 の形態別 reference_images を補完
13914cb test(addon): AIHints の切れた参照画像 URL を全作品で検出し、777 系の 6 本を修正
483b1c5 DB情報更新＆構造変更(ナンバーテールズ) その３
65f3d7d DB構造変更(ナンバーテールズ) その２
861a9a5 DB構造変更(ナンバーテールズ) その１
0185679 DB進捗更新(ナンバーテールズ周辺)
6deee06 DB進捗更新(ナンバーテールズ)
5c89908 クレジット用文章更新
aa4bbe6 参考資料更新(ナンバーテールズ)
（マージコミット、AIHints の自動再同期、docs / CI の変更は省略。計 21 コミット、46 ファイル）
```

### 最適化メモ

- 差分把握: 種族が人間（コアフォルダを持たない）の 4 レコードが新しい DB へ移った。`Primary` の `0`・`00` → `#DB_PrimaryHuman`、`SemiPrimary` の `%`・`∞` → `#DB_SemiPrimaryHuman`。`000` は `Primary` に残る。`PrimaryHuman` に `any`（乃木 希）が新規追加。画像は `Images/DB_PrimaryHuman/`・`DB_SemiPrimaryHuman/` へ移動。ほかに 777 系 4 レコードの参照 URL 修正、80・333 の形態別 `reference_images` の補完、辞書 3 件の追加。
- 影響判定:
  - 許可されたキャラクターは 187 件（`get_characters()` は 138 件）で同数。レコードの構造に変更なし。移動した 5 レコードはどれも `Num_Badge` を持ち（`0`・`00`・`ANY`・`DIV`・`INF`）、バッジは `$IndexDef` の宣言から解決する。
  - 同期の前後で同じ引数のドライランを比べた。57（両形態）・80・333・777・85・34 は一致。変わったのは `000`（チトセ）だけ。
  - `000` が変わった理由: 同期前は、`--badge 000` で引いたチトセのレコードに、原典 DB パッケージが `Primary` から `Num` の文字列一致で取った `0`（零 零）のレコードが `db_record` として付き、チトセのプロンプトに零 零の番号マーク（'0'）・髪と瞳・マフラー・配色が入っていた。`0` が `Primary` から抜けたので、同期後はチトセ自身の記述と番号マークの部位図（`attr_numberMarkNTS-000.png`）が使われる。
  - 既知の制限は残る: `0`・`00`・`000` はどれも数値の 0 に変換され、manifest で先に出る `000`（チトセ）に解決される（`tests/test_badge_arg.py` と `tests/test_other_works.py` が「既存仕様」として扱っている）。零 零・零 百は番号でもバッジでも指定できない。MCP は整数 1 未満を受け付けない。今回は変えていない。
  - `any`・`%`・`∞` は制作途中の扱い（`axis: fill`）で、ドライランの判定は従来の `%` と同じ `decision: warn`。
  - 原典 DB パッケージの取得先は `Primary` 固定（`_fetch_db_record_via_creations_db_pkg`）。`PrimaryHuman` のレコードには `db_record` が付かず、manifest の `data` だけで組み立てる（`SemiPrimary` の 333 などと同じ経路）。現在のデータでは、NumberTales の DB をまたいで文字列として同じ `Num` は無い。
- 実施した変更: `src/utils/dataset.py` の `_get_db_priority` の DB 並びに `db_primaryhuman`・`db_semiprimaryhuman` を追加（参照画像の並べ替えで、新しい DB の画像が最下位の格に落ちないようにする）。57・333・777・34・000 のドライランは変更の前後で一致。
- `ponytail-review`（削れる箇所の点検。適用はしていない）:
  - `src/utils/dataset.py` の旧形式の画像ループ（`DB_Primary` などのキーを読む `else` 側、14 行）: manifest の 1513 レコードはすべて新形式で、該当キーは 0 件。削除できる。
  - `src/pipeline/natural_parser.py` の `db_Primary.json` 直読みフォールバック（`_DB_PRIMARY_PATH` と読み込み部、約 13 行）: manifest と原典 DB は同じサブモジュールの中にあり、manifest だけが無い環境は無い。分離後は `PrimaryHuman` の名前も拾えない。削除できる。
  - `src/pipeline/image_pipeline.py` の `_resolve_num_arg` と `src/roleplay/export.py` の数値化（計 8 行ほど）: `resolve_badge` が同じ変換を持つ。まとめられる。
- テスト結果: 課金 API キーを空にして `python -m pytest tests -q` → 223 passed（変更の前後とも）。`scripts\sync-agent-skills.ps1 -Check` は一致。
- ドライラン（生成なし・課金なし）: 上記のほか `--badge any`・`--badge %`・`--badge SAR-EZ6`・`--badge SCG-N` で計画の出力を確認。実生成と稼働中の MCP サーバーは未検証。

---

## 追加同期 2 (_creations-ai 0deec4f..f14a6fb)

上流の対応完了を受けて、同日にもう一度同期し、最終確認をした。

### 判定表

| サブモジュール | 追跡先 | 旧 | 新 | 判定 |
|---|---|---|---|---|
| `_creations-ai` | origin/master | 0deec4f | f14a6fb | UPDATED |
| `_creations-ai/creations-db`（ネスト） | CreationsAI の記録に追従 | 92e9753 | 70c4159 | UPDATED |

### 取り込み範囲

```
f14a6fb chore: sync ai-dataset (creations-db@70c4159b) — ai_training allowed: 187 [skip ci]
```

```
70c4159b docs(wip): 人間 DB 分離の addon 取り込みログを .completed へ退避
7db27b53 docs(wip): 人間 DB 分離の addon 取り込みログへ本番反映と関連 Issue の結果を追記
```

### 最適化メモ

- 差分把握: CreationsDB は作業ログ（`_work_in_progress/`）の整理だけで、`data/` の変更なし。CreationsAI は ai-dataset の生成時刻とコミット記録だけが変わった（18 ファイル、20 行）。
- 影響判定: manifest を 0deec4f と f14a6fb でレコード単位に突き合わせ、レコード 1567 件・許可 187 件とも同じで、追加・削除・内容の変更は 0 件。
- 実施した変更: 最適化不要（gitlink の追従とこのログのみ）。
- 同日の別コミット: Issue #53（状態別に指定された年賀絵が画像観察から除外される）を `d3d7cf6` で修正した。観察する状態の代表として上流が指定した画像（`preferred_reference_images.forms.<状態>`）を、種別によらず観察に通す。
- テスト結果（最終確認）: 課金 API キーを空にして `python -m pytest tests -q` → 227 passed（#53 のテスト 4 件を含む）。`scripts\sync-agent-skills.ps1 -Check` は一致。
- ドライラン（生成なし・課金なし）: 57（両形態）・80・333・777・85・34・`000`（両形態）は、前回の同期後と計画の出力が一致。`SAR-EZ6` は指定なし・`--state normal`・`--state beasted` とも計画を出力。
- 残っている点: `SAR-EZ6 --state beasted` の生成プロンプトの `[参照画像URL]` には、獣化絵 B のあとに通常絵 A の URL が残る（#53 の本文にある既知の点。観察には渡らない）。今回は変えていない。実生成と稼働中の MCP サーバーは未検証。

### 追記: 参照解決を ShapeChangerAI の規則に揃えた（同日、`9b13866`）

- 上の「既知の制限」と「残っている点」は解消した。バッジは文字列の完全一致で引き、`0` は零 零、`00` は零 百、`000` はチトセに届く。状態を名前で選んだときは、別の状態の印（`form`）が付いた画像を参照から外す（`SAR-EZ6 --state beasted` の参照は、ローカルも URL も B だけ）。
- コネクタが 1 未満の整数を受け付けない仕様は変えていない（`0` は文字列で渡す）。原典 DB パッケージの取得先（`Primary` 固定）も変えていない。
- テスト: `python -m pytest tests -q` → 228 passed。57（両形態）・333・777・34 のドライランは変更の前後で一致。`000` は計画の `num` が `0` から `"000"` に変わっただけで、プロンプトは同じ。実生成と稼働中の MCP サーバーは未検証。
