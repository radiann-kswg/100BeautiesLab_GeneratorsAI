# サブモジュール同期ログ (20261206)

| サブモジュール | 追跡先 | 旧 | 新 | 判定 |
|---|---|---|---|---|
| _creations-ai | origin/master | e3db0bd | 13db8c4 | UPDATED |
| _creations-ai/creations-db (ネスト) | addon-ai-tag | 6ca7f0c | 5db76b2 | 親の記録に追従 |

## 取り込み範囲

### _creations-ai (e3db0bd..13db8c4)

```
13db8c4 chore: sync ai-dataset (creations-db@5db76b2a) — ai_training allowed: 190 -> 202 [skip ci]
39aa251 Merge pull request #13 from radiann-kswg/claude/project-thread-0jt08k
4850419 chore: sync ai-dataset (creations-db@6ca7f0c0) — ai_training allowed: 190 [skip ci]
f00f32e Merge pull request #12 from radiann-kswg/claude/project-thread-8n90to
e96d14b カテゴリの非推奨を 3 軸マッチャの選択結果だけで決める
5657c23 docs: CLAUDE.md を @import しない薄い入口にする
2e4360c Images 以外で宣言した持ち主画像にも非推奨を登録する
a041c2c 条件付きカテゴリの AI_Optout: null をタイトル単独マップへ集約しない
6f99058 作品・DB・カテゴリの AI_Optout: null を非推奨として扱う
```

 25 files changed, 536 insertions(+), 294 deletions(-)

### _creations-ai/creations-db (6ca7f0c..5db76b2)

```
5db76b2a ワークフロー改善
eda85858 データセット・テスト回路周り整備
b7abfd4c 進捗ログ・ドキュメント更新 続き
9161de78 Merge branch 'develop' into addon-ai-tag
f061cc62 AGNETS設定周り・データセットポリシー周り整備
d5df93ad AIオプトアウト設定整備
df8c0327 進捗ログ更新
```

 37 files changed, 496 insertions(+), 516 deletions(-)

## 最適化メモ

- 差分把握: 上流は作品・DB・二次創作カテゴリの `AI_Optout: null` を「非推奨」として扱うようになった。該当レコードは `ai_training.allowed: true` のまま `ai_training.discouraged: true` が付き、非推奨の画像は `preferred_reference_images` と derived AIHints の `reference_images` から外れる。運命線探偵 (FLInvestigator78) の各 DB が `AI_Optout: null` になり、許可キャラクターは 190 -> 202 件。
- 影響判定: 生成ゲートは `ai_training.allowed` を読むだけなので、非推奨レコードは従来どおり許可扱い。代表参照は上流が選んだ `preferred_reference_images` を使っており、非推奨画像の除外は上流側で済んでいる。スキーマの破壊的変更・フィールド名の変更・参照パスの変更は無い。
- 観察（未対応・要判断）: 運命線探偵のカード (#DB_Primary 32 / 33) と持ち主 (#DB_PrimaryDealer 10 / 11: 錦野 舞・錦野 歌嫁) が同じ索引 Card (Dealer 79 / 80) を持ち、バッジ `FLI-D79` / `FLI-D80` が重なる。`resolve_target("FLI-D79")` は識別子 `Dealer` を返し、`_find_character` は manifest の先頭（カードのレコード）を選ぶため、持ち主はバッジで指せない。持ち主の DB は今回新たに許可された（Progress は unreleased）。仕様の判断が要るため今回は変更しない。
- 実施した変更: なし（最適化不要）。
- テスト: 課金 API キーを空にして `python -m pytest tests -q` → 405 passed。VisionReview は requirements.txt の固定 SHA (f897a76) をローカル clone からインストールして実行（archive の URL は 403 で取得できなかったため）。
