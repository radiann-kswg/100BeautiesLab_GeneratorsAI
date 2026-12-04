# 2026-12-04 サブモジュール同期

UnauthedLogica のメカデザインラフ生成（CreationsDB #98・#102 の反映）に向けた同期。作業ブランチ `claude/project-thread-ckn86d`（develop から）で実施。

## 判定表

| サブモジュール | 追跡先 | 旧 | 新 | 判定 |
|---|---|---|---|---|
| `_creations-ai` | origin/master | 59e7464 | e59bccf | UPDATED |
| `_creations-ai/creations-db`（ネスト） | CreationsAI の記録に追従 | 935ae0f | fb4988b | UPDATED |

## 取り込み範囲

`_creations-ai`（59e7464..e59bccf）:

```
e59bccf chore: sync ai-dataset (creations-db@fb4988bf) — ai_training allowed: 187 -> 190 [skip ci]
```

変更は `ai-dataset/`（manifest.jsonl・policy.json・works/*.json 等）と `creations-db` のリンクだけ（18 files, +375 -298）。

ネスト `_creations-ai/creations-db`（935ae0f..fb4988b、85 files, +4561 -602）: 次の PR のマージ分。

- #98 モブ種族 DB の AI オプトアウト解除と、AI 生成物の指定（`isAIGeneration` / `Images_AIGeneration` / `VRMs_AIGeneration`）
- #99・#103・#104 データと文書の更新
- #105 D1 の複合インデックス値（idx_value）
- #102 AI 許可表と AIHints の複合キー対応

## 最適化メモ

- manifest のレコード数 1567 → 1571、キャラクター 1513 → 1516、`ai_training.allowed` 187 → 190。
- 新たに許可されたのは `ref_Race` の用語 3 件（カスタムオートマトン・ポータブルヒューマノイド・汎用オートマトン）。`get_characters()` は References 由来のレコードを型で除外するので、生成の対象には入らない。
- 零零・零百・六花雙葉の 3 件は UnauthedLogica の `db_Primary` から `db_PrimaryHuman` へ移った（許可は false のまま）。
- 7274IS181（アリス）・7274IS182（ルッカ）は `allowed: false` だが、理由は充填軸（Progress の AI_Unready）だけ。生成のゲートでは画像は警告つきで許可される（権利軸の拒否ではない）。
- レコードのキー・`policy.json` の構造・参照パスに変化なし（`policy.json` は生成日時だけ）。→ **機能適応は不要**。
- テスト: 課金 API キーを空にして `python -m pytest -q` → 376 passed / 1 failed。落ちたのは `tests/test_joint_identity.py::test_joint_check_has_room_to_answer_and_records_why_it_failed` で、`OPENAI_API_KEY` が無い環境では検査を省く経路に入るため（サブモジュールの更新とは無関係。12-03 の #63 対応で足されたテスト）。テストでダミーのキーを置くよう直し、同じファイルを再実行して 18 passed。
