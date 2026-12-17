# サブモジュール同期ログ（2026-12-17）

| サブモジュール | ローカル | 追跡先 | 判定 |
| --- | --- | --- | --- |
| `_creations-ai` | `f4bb110` | `origin/master` `f4bb110` | 一致 |
| `_creations-ai/creations-db` | `627c884` | `origin/addon-ai-tag` `627c884` | 一致 |

## 影響と検証

- 既存のローカルコミット `dab8461` が CreationsAI を固定済み。CreationsAI に記録された CreationsDB の gitlink と `ai-dataset/build-info.json` も `627c884` で一致。
- 直前の共有版 `fcfa85e` から、キャラクターは 1,521→1,523 件、AI 利用許可のキャラクターは 203→206 件。上流の `node scripts/validate-dataset.js` で現行の許可集計と参照画像 544 件の実在を確認した。利用ポリシーの差分は生成日時と原典コミットの更新。GA 本体の追従は不要。
- ローカル `.venv` を requirements の VisionReview `3ca40d0` と PyYAML 6.0.5 にそろえた。オフラインの `pytest tests` は **489 件通過**（依存関係の非推奨警告 2 件）。CLI のコアフォルダ dry-run も成功。
