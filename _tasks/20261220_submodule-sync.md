# サブモジュール同期ログ（2026-12-20）

| サブモジュール | 更新前 | 確認・反映後 |
| --- | --- | --- |
| `_creations-ai` | `f4bb110` | `c20f142`（`origin/master`） |
| `_creations-ai/creations-db` | `627c884` | `fb0566d`（CreationsAI の固定先・`origin/addon-ai-tag` と一致） |

## 影響と検証

- gitlink の更新は User のローカルコミット `74bcaf5`（Update _creations-ai）。本ログはその確認として追記。
- CreationsAI の差分は `ai-dataset/` の再生成のみ（manifest・policy・works の生成日時と原典コミット、アンオースドロジカのモブ等の reason 文の更新）。AI 利用許可のキャラクターは 206 件のまま。CreationsDB 側の差分はアンオースドロジカの mechaWip 収録・Service Worker・テスト・ドキュメントで、GA の読み取り経路（manifest・policy・`data/`）の形式は変わらない。GA 本体の追従は不要と判断。
- オフラインの `pytest tests` は **541 件通過**（依存関係の非推奨警告 2 件）。`python -m src.batch_generate --nums 57 --forms both --provider both --dry-run` も 4 件とも DRY-RUN で完走（API 呼び出しなし）。

## 最適化メモ（同日2回目）

- `develop` の `4ee8210` から `_creations-ai` を `c20f142` → `64b13e6`、その固定先の CreationsDB を `fb0566d1` → `b9100fb1` へ早送りした。上流のデータセット検証は成功。学習許可206件、原本の AIHints 131件、派生4件を維持した。
- 参照だけを更新すると `load_design_enums()` が外見の身体部位19件・デザイン要素9件のラベルを両方とも0件とした。原典の Python クライアントで `varsDefFile` を展開し、更新前の全ラベルと一致することを確認した。外部辞書とインライン定義が混在する回帰テストを追加した。
- 全テスト542件成功（依存ライブラリの非推奨警告2件）。バッジ57の corefolder を指定したオフラインの `--dry-run` は参照画像・プロンプトを含む出力が更新前と一致した。実生成・本番反映は対象外。
