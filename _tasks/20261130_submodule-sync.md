# 2026-11-30 サブモジュール同期（ガイドラインの禁止事項）

上流の CreationsAI PR #8（`policy.json` へ `content_policy` を出力）のマージと、その後のデータ同期を取り込み、`src/` を適応した。作業ブランチ `feature/content-policy`。

## 判定表

| サブモジュール | 追跡先 | 旧 | 新 | 判定 |
|---|---|---|---|---|
| `_creations-ai` | origin/master | f14a6fb | 44a5cbd | UPDATED |
| `_creations-ai/creations-db`（ネスト） | CreationsAI の記録に追従 | 70c4159 | 1e96741 | UPDATED |

## 取り込み範囲

```
44a5cbd chore: sync ai-dataset (creations-db@1e967419) — ai_training allowed: 187 [skip ci]
7142ff1 chore: sync ai-dataset (creations-db@58a6edfb) — ai_training allowed: 187 [skip ci]
fbb0271 chore: sync ai-dataset (creations-db@83095b03) — ai_training allowed: 187 [skip ci]
bbed6bc Merge pull request #8 from radiann-kswg/claude/goofy-mendeleev-fe07c5
d5d10db fix(policy): 解釈できない段階・AI_Content で内容ポリシーのビルドを止める
4079eb2 chore: sync ai-dataset (creations-db@83095b03) — ai_training allowed: 187 [skip ci]
83dfff7 feat(policy): 上流の内容ポリシー（違反行為・OK/NG リスト）を policy.json へ出力
```

CreationsDB 側の主な変更は `00e49ea`（ガイドラインの違反行為・OK/NG リストの機械可読化）と `929cd9f`（日英で食い違っていた 2 セルを厳しい側へそろえる）。

## 最適化メモ

- 差分把握: `policy.json` に `content_policy`（違反行為 5 件、10 作品の `prohibited` / `permit_required` / `see_notes`、注釈 12 件）が加わった。manifest のレコードは追加・削除・内容の変更とも 0 件で、`ai_training` の判定は変わらない。
- 機能適応（ShapeChangerAI の PR #37 と同じ考え方）:
  - `src/utils/content_policy.py` を追加。作品ごとの制限の引き当て、`--permit` の確認、プロンプトと検査の行、生成前の判定。依頼者の許可は入口が `permits_scope`（`ContextVar`）で置き、画像の生成関数まで引数で通さない。
  - プロンプト: `gemini.generate_image` と `openai.generate_image_dalle` に `[原著作者のガイドライン]` を足す（パイプラインの全段がここを通る）。
  - 生成前の判定: パイプラインの単体・合同・軽い加筆で、場面が決まった直後（自動の場面も含む）、画像の生成より前に 1 回。当たる・判定できなければ `failed`。
  - 検査: Stage 2 の spec に `content_policy_line` を足し、Stage 4 の検査で「禁止事項: 〜」を違反に数えさせる。
  - 記録: `pipeline_summary.json` の `content_screening`、生成ごとの `run_meta.json` の `content_restrictions`、dry_run の `characters[].content_restrictions`。
  - CLI `--permit`、MCP の `permits`（生成・合同・自然文・改稿のすべて）。
  - 未対応: `adobe` / `sdxl` のプロンプト、テキスト生成（`text_pipeline`）。
- テスト: `tests/conftest.py` で、既存のテストは上流に宣言が無い版として流す。`tests/test_content_policy.py`（9 件）を追加。
- ドライラン（生成なし・課金なし）: 57 corefolder で、ナンバーテールズ列の制限が出る。`--permit 特殊な恋愛に関わる表現` で外れ、`--permit 排泄表現`（禁止）はエラーで止まる。実際の LLM による判定と実生成は未検証。
