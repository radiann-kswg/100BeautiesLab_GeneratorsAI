# サブモジュール同期ログ 2026-11-25

| サブモジュール | 追跡先 | 旧 | 新 | 判定 |
|---|---|---|---|---|
| `_creations-ai` | origin/master | d6c7070 | cbf732e | UPDATED |

## 取り込み範囲

### `_creations-ai` d6c7070..cbf732e

```
cbf732e chore: sync ai-dataset (creations-db@6491824e) — ai_training allowed: 187 [skip ci]
6ebc2f9 Merge pull request #6 from radiann-kswg/claude/angry-vaughan-986d03
01ee292 feat: 画像ごとの形態・衣装・参考用区分を manifest と代表画像選択へ反映 (CreationsDB #63)
```

```
 AGENTS.md                           |  3 +-
 CHANGELOG.md                        |  7 ++++
 ai-dataset/manifest-training.jsonl  |  2 +-
 ai-dataset/manifest.jsonl           |  2 +-
 ai-dataset/policy.json              |  2 +-
 scripts/build-dataset.js            | 80 +++++++++++++++++++++++++------------
 scripts/lib/dataset-helpers.js      | 16 +++++---
 scripts/lib/dataset-helpers.test.js | 13 ++++++
 scripts/lib/image-policy.test.js    | 10 +++--
 9 files changed, 96 insertions(+), 39 deletions(-)
```

ネストの `_creations-ai/creations-db` は 6491824 のまま（変化なし）。

## 最適化メモ

- 差分把握: CreationsAI が CreationsDB #63 に対応し、`Images_Appearance` の `arts_PNGPath` 以外の画像フィールドと `Costume` / `ReferenceOnly` を読むようになった。`images.arts` / `images.design_alt` の各要素に `form_common` / `costume` / `costumes` / `costume_common` / `reference_only` を投影する（いずれも許諾は変えない）。`preferred_reference_images` の形態別代表から、参考用の画像と形態の手がかりが無い未確認の arts を外した。ai-dataset は `policy.json` の説明文と manifest のポリシー見出し行のみ変化。
- 影響判定: 追加はオプションのフィールドのみで、既存キー（`path` / `form` / `forms` / `characters`）の意味・型は不変。現行の `manifest.jsonl`・`manifest-training.jsonl` で新フィールドを持つレコードはまだ無い（出現はポリシー見出し行の説明文のみ）。参照パスと API の変更なし。
  - GeneratorsAI の `src/utils/dataset.py` は arts / design_alt を `path` と `characters`（無ければパス名の同定）で走査し、形態の適合はパスで判定する。新フィールドは読まないので、未知キーで壊れることはない。代表画像の優先付けは上流の `preferred_reference_images` を読むため、#63 の代表選択の変更はそのまま反映される。
  - `reference_only` の画像も参照候補には残るが、上流でも「代表に選ばない」だけで許諾・参照可否は変えない扱いのため、こちらで除外を追加しない。
- 実施した変更: なし（最適化不要。スキーマへの追加はオプションのフィールドだけで、既存フィールド名・参照パス・API に変化がないため）。
- テスト結果: `requirements.txt` と pytest を入れた venv で `GEMINI_API_KEY= OPENAI_API_KEY= NOVELAI_API_KEY= python -m pytest tests -q` → 186 passed
