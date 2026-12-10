# サブモジュール同期ログ (20261210)

| サブモジュール | 追跡先 | 旧 | 新 |
| --- | --- | --- | --- |
| `_creations-ai` | `origin/master` | `378f7f5` | `404258e` |
| `_creations-ai/creations-db` | `origin/addon-ai-tag` | `5bdccdb4` | `2d5cb5e1` |

## 最適化メモ

- CreationsAIが固定するCreationsDBを使う。manifestのキャラクター1,521件、AI学習を許可された203件の対象集合は前の版と同じ。フジ（22）のヘイローの外見記述とAIHintsの構造再同期を取り込んだ。
- `build_gemini_prompt(resolve_llm=False)` でフジのコアフォルダ／ヒューマノイドを確認。首・背面のヘイロー、惑星軌道と衛星軌道、満月・月食・日食の変化が両形態のプロンプトに入る。既存の読み取り経路で反映されるため、読み込み処理の追従は不要。
- VisionReview `3ca40d0`、鍵なしで関連16件・全430件通過。関連テストとプロンプト確認の外部通信試行0件。全体の外部DNS試行9件は遮断した。生成・VisionのAPI呼び出し0回。本番dry-runはデプロイ後に確認する。
