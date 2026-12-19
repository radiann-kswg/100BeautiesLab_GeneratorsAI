# サブモジュール同期ログ（2026-12-20）

| サブモジュール | 更新前 | 確認・反映後 |
| --- | --- | --- |
| `_creations-ai` | `f4bb110` | `c20f142`（`origin/master`） |
| `_creations-ai/creations-db` | `627c884` | `fb0566d`（CreationsAI の固定先・`origin/addon-ai-tag` と一致） |

## 影響と検証

- gitlink の更新は User のローカルコミット `74bcaf5`（Update _creations-ai）。本ログはその確認として追記。
- CreationsAI の差分は `ai-dataset/` の再生成のみ（manifest・policy・works の生成日時と原典コミット、アンオースドロジカのモブ等の reason 文の更新）。AI 利用許可のキャラクターは 206 件のまま。CreationsDB 側の差分はアンオースドロジカの mechaWip 収録・Service Worker・テスト・ドキュメントで、GA の読み取り経路（manifest・policy・`data/`）の形式は変わらない。GA 本体の追従は不要と判断。
- オフラインの `pytest tests` は **541 件通過**（依存関係の非推奨警告 2 件）。`python -m src.batch_generate --nums 57 --forms both --provider both --dry-run` も 4 件とも DRY-RUN で完走（API 呼び出しなし）。
