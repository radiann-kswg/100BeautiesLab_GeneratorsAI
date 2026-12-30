# output-and-logs.md — 出力レイアウト・実行ログ仕様

`output/` 配下の物理レイアウトと、各実行ディレクトリに残るログファイル
(`prompt.txt` / `run_meta.json` / `notes.md`) の役割と書式をまとめたページ。

> 関連: [`docs/README.md`](README.md) / [`AGENTS.md`](../AGENTS.md) / [`tools.md`](tools.md)

---

## 1. 物理レイアウト (2 階層 = 日付フォルダ + 1 実行フォルダ)

```text
output/
└── {YYYYMMDD}/                            # 作業日 (例: 20260616)
    └── {YYYYMMDD_HHMMSS}_{provider}_{form}_num{NNN}[_suffix]/   # 1 実行 = 1 フォルダ
        ├── num057_corefolder_01.png       # 生成画像
        ├── prompt.txt                     # 渡したプロンプト本文
        ├── run_meta.json                  # 構造化メタ
        └── notes.md                       # 手書きレビュー
```

パイプラインの子生成のフォルダ名の `gemini` / `openai` は画像の送り先（`GENERATORS_IMAGE_PROVIDER`。既定は `openai`）。`run_meta.json` には `image_backend` を残し、`openai` のときは添付した画像の一覧 `attached_references`、`quality`、`openai_usage` も残す。`prompt.txt` は実際に送った指示。

NumberTales 以外の作品は `num{NNN}` の位置に作品内の識別子が入る（獣爾騎兵 `SAR-EZ1` → `…_gemini_humanoid_numMouse` / `numMouse_humanoid_01.png`）。形態は常に `humanoid`、作品キーは `run_meta.json` の `work_key` で確認する。

> **旧 3 階層 (`{YYYYMMDD}/{YYYYMMDD_HH}/{run}/`) からの変更点**: 「1 回の実行ごとに
> フォルダを分けて見やすく」という方針に合わせ、時間帯フォルダ `{YYYYMMDD_HH}/` を
> 廃止し **日付フォルダ + 実行フォルダの 2 階層** にした。パイプライン各ステージ配下の
> 子生成は日付フォルダ自体を作らずフラットに置く (§6 参照)。

### 命名要素

| 要素             | 例                          | 備考                                                               |
| ---------------- | --------------------------- | ------------------------------------------------------------------ |
| `{YYYYMMDD}`     | `20260616`                  | 作業日 (この日の実行をすべて束ねる)                               |
| `{ts}`           | `20260616_140532`           | 個別実行のタイムスタンプ (= 実行フォルダ名の先頭)                 |
| `{provider}`     | `gemini` / `openai`         | 使用プロバイダ                                                     |
| `{form}`         | `corefolder` / `humanoid`   | 形態                                                               |
| `{NNN}`          | `057`                       | キャラクター番号 (3 桁ゼロパディング)                              |
| `_suffix` (任意) | `_iter1` / `_prompt-assist` | i2i 改稿時の `iterN`、`prompt-assist` モード時の専用フォルダ識別子 |

### ベースディレクトリの上書き

| 優先順位 | ソース                | 例                                  |
| -------- | --------------------- | ----------------------------------- |
| 1        | CLI `--out <dir>`     | `--out C:\tmp\gen-test`             |
| 2        | env `OUTPUT_BASE_DIR` | `.env` に `OUTPUT_BASE_DIR=output2` |
| 3        | env `OUTPUT_DIR`      | 互換のため残してある旧名            |
| 4        | デフォルト            | `output`                            |

> 標準 (`--out` 省略時) は **配下に `{YYYYMMDD}/{run}/` の 2 階層を切る** ため、過去 run を上書きする事故は起きない。
> `--out <dir>` を明示した単体生成では、その dir 直下に run フォルダを直に置く (日付フォルダは作らない)。

### 実装

ロジックは [`src/utils/paths.py`](../src/utils/paths.py) の `build_run_output_dir()` に集約。
旧フォーマットを新階層へ寄せる移行ツールは [`tools.md`](tools.md#output-レイアウト移行-migrate_output_layout) を参照。

---

## 2. `prompt.txt`

- モデルに渡したプロンプト本文を **そのまま** 保存。
- Gemini multimodal の場合も、テキスト部分だけがこのファイルに入る (添付画像は `run_meta.json` の `reference_local_paths` で追跡)。
- 失敗時も保存される。
- **上書き禁止**。何か追記したくなったら隣の `notes.md` 側に書く。

主要ブロックの構造は [`usage-generation.md`](usage-generation.md#5-プロンプトの内部構造) を参照。

---

## 3. `run_meta.json`

実行ごとの構造化メタ。形式例:

```json
{
  "provider": "gemini",
  "model": "gemini-3.1-flash-image",
  "reference_model": "models/gemini-3.1-flash-image",
  "use_reference_input": true,
  "num": 57,
  "form": "corefolder",
  "work_key": "#Works_NumberTales",
  "character_name": "イズナ",
  "count": 1,
  "scene": "縁側で日向ぼっこ",
  "style": "watercolor",
  "composition": "bust shot",
  "background": "wooden veranda with persimmon trees",
  "iteration": null,
  "reference_urls": ["https://database.numbertales-radiann.net/..."],
  "reference_local_paths": [
    "_creations-ai/creations-db/data/Works_NumberTales/Images/.../emstk_corefolderNTS-57-1.png"
  ],
  "record_capabilities": {
    "character_badge": "57",
    "current_form_hints_present": true,
    "form_hints_available": ["corefolder", "humanoid"],
    "outfit_features_count": 4,
    "outfit_features_after_filter": 4,
    "db_image_present": true
  },
  "status": "ok",
  "results": [
    { "file": "num057_corefolder_01.png", "status": "ok", "mime": "image/jpeg" }
  ],
  "errors": []
}
```

### 主なフィールド

| フィールド              | 説明                                                                                   |
| ----------------------- | -------------------------------------------------------------------------------------- |
| `provider` / `model`    | 使用プロバイダ/モデル                                                                  |
| `reference_model`       | Gemini multimodal モデル (i2i に使う方)                                                |
| `use_reference_input`   | 参照画像経路を通ったかどうか                                                           |
| `iteration`             | i2i 時のチェーン情報 (詳細は [`usage-iterate.md`](usage-iterate.md))                   |
| `reference_urls`        | プロンプトに含めた参照画像 URL リスト                                                  |
| `reference_local_paths` | 添付候補のローカル画像パスリスト (Gemini Part.from_bytes / OpenAI images.edit)。枚数の上限や壊れ画像で外れることがある |
| `attached_references`   | OpenAI の `images.edit` に実際に添付した画像の並び (`path` / `role`)。読めずに外した画像は入らない。プロンプト先頭の `Image N: 役割` と同じ番号・順序 |
| `record_capabilities`   | キャラ/形態の AI ヒント有無、衣装語フィルタ前後件数、DB 画像存在チェック等             |
| `ai_training_gate`      | AI 学習/生成オプトアウト・ゲートの判定 ([`usage-generation.md`](usage-generation.md) の 1-1) |
| `content_restrictions`  | プロンプトに足した、原著作者のガイドラインの禁止事項 ([`usage-generation.md`](usage-generation.md) の 1-2)。`work_key` / `group_ja`（ガイドラインの列）/ `violations`（全作品共通の違反行為）/ `violation_details`（違反行為の説明。上流が出す版だけ）/ `restricted[]`（`label_ja` / `label_en` / `raw` / `kind`: `prohibited` / `permit_required` / `see_notes`。上流が出す版では `detail_ja` / `note_refs` も）/ `permitted`（依頼者が `--permit` で外した項目）/ `notes`（項目・列から参照される注釈）。上流に宣言が無い版では `null`。2026-11-30 以前のログには無い |
| `joint_content_restrictions` | 合同合成で適用した、先頭の人物と制限が違う人物（別作品、またはキャラクター宛ての許可で制限が違う同じ作品の人物）の制限一覧。各項目は `content_restrictions` と同じ形式。同じ作品の中で制限が分かれたときは、その作品の各制限（先頭の `content_restrictions` も）に、当てる人物の `subjects`（`作品コード-バッジ` の配列）が付き、プロンプトの段落もその人物だけに当てると書く。 |
| `content_review` | この生成呼び出しは画像の内容を検査しないことの記録。制限があれば `status: "unchecked"`、上流に宣言が無い版では `no_policy`（形は `pipeline_summary.json` の `content_review` の各値と同じ）。パイプラインでは Stage 4/5 の判定が別に残る |
| ↳ `character_badge`     | 参照画像の同定に使ったインデックスバッジ。`Num` と一致しないキャラがある (`2-alt` → `2B`) |
| `status`                | `"ok"` / `"failed"` / `"partial"`                                                      |
| `results[]`             | 各生成ファイルの結果。失敗時は `status: "failed"` + 簡易メッセージ。1 回の実行の画像呼び出しの上限（`GEMINI_MAX_IMAGE_CALLS_PER_RUN`）に達して呼ばなかった画像は `status: "skipped_limit"`（`errors[]` にも同じ理由） |
| `gemini_usage`          | この生成（`src.gemini.generate`）の Gemini 画像呼び出しの記録。`calls[]`（`kind`・`model`・`stage`＝出力先の段階フォルダ名・`ok`・`usage`＝`usage_metadata` のトークン数・失敗時の `error`）、`image_call_limit`（0 は上限なし）、`run_image_calls`（その時点までの実行全体の画像呼び出し数）、`skipped_images`、上限で省いたときだけ `image_limit_reached: true`。429 の再試行は数えない。2026-12-12 以前のログには無い |
| `errors[]`              | 失敗時のエラー要旨 (型名 + メッセージ)                                                 |

### 実装

書き出しは [`src/utils/run_log.py`](../src/utils/run_log.py) の
`initialize_run_logs()` (実行開始時) / `finalize_run_logs()` (終了時に status/results/errors を書き戻し) に集約。

---

## 4. `notes.md`

手書きレビュー用テンプレ。生成完了直後にエージェントが空のテンプレを生成しておく。

### テンプレ例

```markdown
# Run Notes: {ts}_{provider}_{form}\_num{NNN}

- prompt: prompt.txt
- meta: run_meta.json
- 生成画像: num057_corefolder_01.png

## 観察

(出力画像で実際にどう描かれていたかを書く)

## 気になった点

(意図と違う部分・崩れた部分・原典逸脱を書く)

## 改善案

(次回プロンプトでどう詰めるか、--iterate-from で当てるなら何を直すかを書く)
```

### 書く時のヒント

- **観察 → 気になった点 → 改善案** の順で 1 セット書くと、後で diff を取りやすい。
- `--iterate-from` で改稿した場合は **起点 run の相対パス** を冒頭に追記しておくと、チェーンが追える。
- 大量に書く必要はない。1〜3 行ずつでも十分後追いになる。
- **追記マージのみ。 上書きはしない** (失敗 run のメモも残す)。

---

## 5. ログを後から串刺しで読む

```powershell
# 直近の run_meta.json を一覧
Get-ChildItem -Recurse -Filter run_meta.json output | Sort-Object LastWriteTime -Descending | Select-Object -First 10

# 失敗した run だけ抽出
Get-ChildItem -Recurse -Filter run_meta.json output | ForEach-Object {
  $m = Get-Content $_.FullName -Raw | ConvertFrom-Json
  if ($m.status -eq 'failed') { [pscustomobject]@{ path=$_.Directory; err=$m.errors -join '; ' } }
}

# 特定キャラの全 run の prompt 末尾だけ眺める
Get-ChildItem -Recurse -Filter prompt.txt output | Where-Object { $_.Directory.Name -match 'num057' } |
  ForEach-Object { "=== $($_.Directory.Name) ==="; Get-Content $_.FullName -Tail 30 }
```

---

## 6. パイプライン固有のディレクトリ構造

`src.pipeline.image_pipeline` を使って生成した場合は、日付フォルダ直下の
パイプライン実行フォルダ (1 実行 = 1 フォルダ) の中に各ステージのサブディレクトリが作られる。
各ステージ配下の子生成 (Gemini/Canva) は **日付フォルダを作らずフラットに** 置かれる。

### 単体キャラクター (`--badge`)

```text
output/{YYYYMMDD}/{ts}_pipeline_{form}_num{NNN}/      # ← 1 実行 = 1 フォルダ
├── inputs/                # 依頼者が渡した入力画像 (--images があるときだけ。構図参考はグレースケール)
├── stage1_prompt/
│   ├── prompt_openai.txt
│   ├── prompt_gemini.txt
│   └── prompt_base_gemini.txt   # ラフと合成に渡した土台 (軽い加筆 --quick が使い回す)
├── stage3_rough/          # ラフ5案 (Gemini) + Adobe 構図ガイド
│   └── {ts}_gemini_{form}_num{NNN}/      # 子生成はフラット 1 段
│       ├── num{NNN}_{form}_01.jpg
│       └── ...
├── stage4_correct/        # 違反修正 (i2i, キャラ別)
│   ├── rough_01_corrected/
│   │   └── {ts}_gemini_{form}_num{NNN}_iter1/
│   └── ...
├── stage5_final/
│   ├── synth/             # Gemini 合成 3 枚
│   └── canva/             # Canva 仕上げ (--skip-canva 省略時)
└── pipeline_summary.json  # 全 Stage の結果パスとメタ
```

3 段の経路（prompt-pack の `run.route: three_stage`、Issue #119）では、`stage3_rough/` と `stage4_correct/` を作らない。

```text
output/{YYYYMMDD}/{ts}_pipeline_humanoid_num{NNN}/
├── stage1_prompt/         # DB から決まる土台（OpenAI のプロンプト加工なし。prompt_openai.txt は空）
├── stage2_db/             # 観察キャッシュを必ず使う
├── stage5_final/
│   ├── candidates/        # 清書の候補 2〜3 枚（子生成はフラット 1 段）
│   ├── retry/             # 選んだ候補の修正 1 回（部分修正か描き直し）
│   └── canva/             # 採用した 1 枚の Canva 仕上げ
├── manual_fix/            # 指摘や品質の未確認が残った、内容判定済みの清書の写し（status: manual_fix）
└── pipeline_summary.json
```

### 合同キャラクター (`--nums`)

作品をまたぐ合同では、実行名の `nums` と人物別の `char_` に作品コードを含める。
例として `…_corefolder_numsNTS-078_SCG-NNE/` の人物別フォルダーは `char_NTS-078/` と
`char_SCG-NNE/` になる。人物別ログのキーにもこの名前を使う。

```text
output/{YYYYMMDD}/{ts}_pipeline_{form}_nums{AAA}_{BBB}/
├── stage1_prompt/
│   ├── char_{AAA}/
│   │   ├── prompt_openai.txt
│   │   └── prompt_gemini.txt
│   └── char_{BBB}/
│       └── ...
├── char_{AAA}/
│   ├── stage3_rough/      # ラフ3枚/キャラ (Gemini)
│   └── stage4_correct/    # 違反修正 (i2i, キャラ別)
├── char_{BBB}/
│   ├── stage3_rough/
│   └── stage4_correct/
├── stage5_final/
│   ├── synth/             # 全キャラ画像を参照して合成 (検査を通った構図ラフ 1 枚につき 1 枚、最大 2 枚)
│   └── canva/
└── pipeline_summary.json
```

### `pipeline_summary.json` の主要フィールド

| フィールド         | 説明                                                                                        |
| ------------------ | ------------------------------------------------------------------------------------------- |
| `nums`             | 対象キャラ番号リスト                                                                        |
| `form` / `forms` | 単体の形態、または合同の人物別形態 (`nums` と同順) |
| `work_keys` | 合同の人物別作品キー (`nums` と同順)。従来の `work_key` には先頭の作品キーを残す。 |
| `stage3_paths`     | Stage 3 生成パス。単体は配列、合同は `char_{NNN}` キーごとの dict + `"all"` キー。合同の `composition_rough` は全体構図ラフ (検査に落ちて描き直した分を含む)、`composition_guide` はそのうち合成のガイドに使ったもの (体数と識別要素の検査を通ったもの。最大 2 枚、無ければ空。完成画像はガイド 1 枚につき 1 枚で、ガイドが無いときはガイドなしで 2 枚) |
| `stage4_paths` | Stage 4 の検査済み候補。合同の `all` は人物別の `char_{NNN}` を合算し、`best_per_char` は各人物の清書参照に選んだ 1 枚を記録する。 |
| `stage5_paths`     | `synth` / `canva` / `all` の3キー                                                           |
| `tripo_review` | 追加検査の報告。対象画像の相対パス、TripoのタスクID（発行済みの場合）、人物ごとの左右・姿勢・尾数・分岐を記録。MCPログは `stages.stage5.tripo_review`。分割CLIは `pipeline_state.json` の `stage5.tripo_reviews` に実行ごとに追記。 |
| `stage5_unverified` | 単体・合同の検査や数え上げが未完了、または合同の配色基準（検査を通った単体レンダーか対象形態の公式画像）が足りない完成画像の理由。画像は保存し、実行は `partial`。MCP の実行ログでは `stages.stage5.unverified`。 |
| `stage5_checks` | 採用した清書の残存指摘。合同では人物間の取り違えと配色も含む。指摘付きの実行は `partial`。 |
| `stage5_inspection` | 清書と試した修正候補の画像パスごとの検査。人物別の指摘、合同の取り違え、設定を渡さず数えた尾の先端・体数・番号を記録する。配色の比較に公式設定画を使った場合は `mixing.official_colour_basis` に人物名と実際に添付したファイル名を記録する。合同の取り違え検査が例外で終わった場合（応答が上限で切れた、答えの形が崩れた、API の失敗など）は `mixing.skipped: true` と`mixing.error`（`例外の型: メッセージ` の文字列）を残し、同じ理由を `stage5_unverified` の「合同清書の取り違え検査が未完了（…）」に添える。この画像は検査が未完了として扱い、描き直し・左右の部分修正の対象にしない。尾の数え上げは目視確認用。単体の清書で数えた番号は、Stage 4 と同じ判定で指摘にする（`measurements.numbers[].on` が `character` のもの。番号の隠れる形態では `reflection` も含め、重複には `reflection` を数えない）。場所を確かめられなかったときは `measurements.number_place_error` を残し、`stage5_unverified` に「数えた番号が本人のものか未確認: …」を添える。答えが `unclear` で、本人のものなら指摘になる数字は「数えた番号が本人のものか見分けられない: 位置」として同じく `stage5_unverified` に残す。 |
| `stage5_retries` | 画像ごとの修正方法、指摘、候補、採否、採用画像。左右だけの部分修正では構図・文字・位置を比較した結果も残す。先の描き直しが不採用で省いた描き直しと、尾の本数の指摘だけで省いた描き直しは `skipped` に理由を残す（尾の本数の指摘は `stage5_checks` に残る）。 |
| `content_review` | 完成画像（実行フォルダーからの相対パス）ごとの、ガイドラインの内容判定。`status`（`clear` / `violation` / `unchecked` / `no_policy`）、`reason`、`items`（当たった `禁止事項: 〜`）、`works`（判定に使った作品キー）、`policy`（`generated_at` / `source_commit` / `guideline_updated`。上流の版を追える）。区分は [`usage-generation.md`](usage-generation.md) の 1-2。Canva の書き出しは元の清書の判定を引き継ぎ、`source` に元の清書のパスを残す（元の清書に判定が無ければ書き出しにも付けず、外へ出さない）。分割 CLI では `pipeline_state.json` の `stage5.stage5_content`、ログ照会では `stages.stage5.content_review` |
| `stage5_withheld` | 内容の判定が `violation` か `unchecked` で外へ出さなかった完成画像と理由。画像はローカルに残すが、`stage5_paths.all`・Canva・Tripo・MCP のリンク・GCS の記録には含めない。1 枚でもあれば実行は `partial` |
| `stage5_canva_skipped` | 依頼した Canva の仕上げを省いた理由（認証の未設定、利用制限、API の失敗）。清書ごとに 1 行。`--skip-canva` で省いたときと、すべて書き出せたときは空。 |
| `style_gate` | 清書に渡したラフ（合同は単体レンダー）ごとの作風の点と、色付き・白黒のどちらで渡したか。 |

MCP の結果と分割 CLI の `pipeline_state.json` の `stage5` にも同じ項目を保持する。MCP のログ照会では `stages.stage5` の `checks`、`inspection`、`retries` を参照する。
| `stage1_prompts`   | シーン / キャラ名 / `iterate_from` + `revisions` (i2i 時)。通常生成の `gemini_refinement: skipped_base_prompt` は Gemini テキスト加工を省き、公式指定を含む土台を描画に使うことを示す。合同では人物別の辞書になり、同じ作品では DB の Num、作品をまたぐ場合は `NTS-078` など作品コード付きの値をキーにする。軽い加筆は `quick: true` と `prompt_source` |
| `content_screening` | 生成前の、原著作者のガイドラインの禁止事項の判定 ([`usage-generation.md`](usage-generation.md) の 1-2)。通ったときは `requests`（判定に渡した依頼の内容）/ `hits`（空）/ `permitted`（`--permit` で外した項目）/ `restrictions`（制限の中身ごとの一覧。形は `run_meta.json` の `content_restrictions` と同じで、`target` にその制限を当てた人物名。キャラクター宛ての許可で同じ作品の人物の制限が違うときは別の項目になる）/ `policy`（判定に使ったポリシーの版）。上流に宣言が無い版では `null`。当たった・判定できなかったときは生成せず、`status: "failed"` と `errors` に理由（当たった項目、または判定の失敗）を残し、`content_screening` には止めた判定の記録 `status`（`violation` / `unchecked`）/ `items`（当たった項目）/ `works` / `policy` だけを残す（依頼の文面は残さない。2026-12-07 以前の記録では `null`）。2026-11-30 以前のログには無い |
| `input_images`     | 依頼者が渡した入力画像の記録 (`role` / `note` / `provenance` / `source` / `bytes` / `width` / `height` / `sha256` / `stages` / `grayscale` / `file`) |
| `status`           | `"ok"` / `"failed"` / `"partial"`                                                           |
| `errors`           | 各 Stage のエラー要旨                                                                        |
| `route` | 生成の経路。`five_stage`（既定）か `three_stage`。2026-12-17 以前のログには無い |
| `three_stage` | 3 段のときだけ。`candidate_count`、`candidates[]`（`image`・`attempt`（試行順）・`rank`（出せない・検査が未完了・重い指摘の数・指摘の数。小さいほど良い）・`reasons`・`complete`・`content`）、`selected` と `selection_reason`、`fix`（修正 1 回の記録。無ければ `null`）、`kept`（最後に残った清書）、`observation_cache_hit`、`outcome`（`adopted` / `manual_fix` / `withheld` / `failed`）、`seconds`（候補・検査・修正・合計の秒数） |
| `openai_usage` | この実行の OpenAI 呼び出し（[`src/utils/openai_usage.py`](../src/utils/openai_usage.py)）。`calls[]`（`kind`: `chat` / `responses` / `image_generate` / `image_edit`、`model`、`ok`、`usage`＝トークン数、画像は `images`＝返った枚数、失敗時の `error`＝例外の型名）、`totals`（呼び出し数・失敗数・画像数・テキスト数・トークン数）、`by_model`、`complete`（SDK の呼び出しをすべて記録できたか）、`instrumented`（記録できた呼び出しの種類）。`complete: false` の実行は比較の呼び出し集計から外す。単体と合同のパイプラインで記録し、MCP のジョブ結果にも載る。2026-12-17 以前のログには無い |
| `gemini_usage`     | この実行（CLI は 1 プロセス、MCP は 1 ジョブ。自然文の解析と曖昧な項目の LLM 解決を含む）の Gemini 呼び出し。`calls[]`（`kind`: `image` / `text`、`model`、`stage`: 画像は段階フォルダ名・テキストは用途 `prompt_refine` / `random_scene` / `natural_parse` / `text_review` / `ambiguous_field`、`ok`、`usage`、`error`）、`totals`（呼び出し数・失敗数・画像数・テキスト数・トークン数の合計）、`by_model`（`種類:モデル` ごとの集計）、`image_call_limit`、`image_limit_reached`、`skipped_images`。上限で画像を省いたときは `errors` に枚数を書き、`status` を `partial` にする |
| `elapsed_seconds`  | パイプライン全体の所要秒数                                                                  |

Gemini の呼び出し記録の `error` には例外の型名、または画像が返らなかった場合の `missing_image` を記録する。付随する情報はモデル名・段階・成否・回数・トークン数に限る。MCP のジョブでは、`numbertales_job_status` の `result.gemini_usage` にも同じ記録が載る（GCS の `pipeline_summary.json` を読まずに集計できる）。自然文生成の MCP ジョブでは、キャラクターを抽出できずパイプラインを作れなかった場合も、ジョブ結果の `gemini_usage` で解析時の呼び出しを確認できる。

Stage 1 の `stage1_meta.json` にも各キャラクターの `gemini_refinement` を保存する。テキスト加工を省いた実行では `prompt_gemini.txt` にも同じ土台を保存する。
`refined` は完了した応答の本文を取得できた場合。`fallback_error`（呼び出し失敗）、
`fallback_incomplete`（出力上限などで打ち切り）、`fallback_empty`（本文なし）、
`fallback_missing_key`、`fallback_missing_sdk` の場合は元のプロンプトで続行する。過去ログにはこの項目がない。
Stage 3 のラフは形態・尻尾数・配色などの指定を保つため、加工の成否にかかわらず長い `base_gemini` を優先する。

Stage 4 の検査拒否、応答の打ち切り、API エラー、結果形式の不備は未確認として扱う。

Tripoの生成視点には原画で見えない部分の推定が含まれる。尾数と分岐はモデルの所見を別に残し、判定を常に `unverified` とする。
検査完了は `status: reviewed`。左右・姿勢に明らかな相違があると `assessment: mismatch`、確認できない項目があれば `unverified`。
検査自体の失敗は `status: unverified` と理由を残す。通し実行は検査失敗または相違で `partial` にし、完成画像を保持する。
`stage4_paths.unverified` に元ラフを記録し、検査できなかった画像を清書候補から除く。
修正後の再検査は、`stage4_correct/analysis_log.json` の `recheck` 行に修正画像・元ラフ・判定内容を記録する。
Stage 4 は、設定と照らす検査が済んだラフと修正後の画像について、設定を渡さず尾の先端・体数・番号を数え、各行の `measurements` に残す。本人の番号が、番号の隠れる形態で見えている場合と、原典の指定なしに 2 か所以上ある場合は `violations` に `番号: 〜` として加え、修正に回す（清書の検査と同じ判定）。数え上げは背景の時計や暦の数字も挙げるので、本人の番号と同じ字が判定を変えうるときは、設定を渡さずにその数字が何に描かれているかを聞き、答えを `measurements.numbers[].on`（`character`＝体・衣装・身に着けた物／`reflection`＝鏡や水面などに映った像／`background`＝背景や置かれた物・手に持った物、ポスターや人形に描かれた姿、奥の別の人物／`unclear`）に残す。同じ数字に答えが 2 つ返ったときは、場所を確かめられなかった扱いにする。指摘にするのは `character` の数字と、番号の隠れる形態で `reflection` に見えている数字。`reflection` は重複には数えない（同じ印字が映っているだけなので）。尾の先端と体数は記録だけ。数え上げに失敗したときは `measurements.error`、数字の場所を確かめられなかったときは `measurements.number_place_error` に理由を残し、どちらもラフは未確認にしない（後者はどの数字も指摘にしない）。`unclear` の数字もラフでは記録だけにし、清書の検査（`stage5_unverified`）で未確認として残す。
未確認のラフがある実行は `partial` となる。各人物に候補が残れば清書を続行し、合同で候補がない人物がいれば合成前に終了する。
差し戻し再生成の画像も同じ `recheck` 行で確認できる。生成失敗・再検査不合格の元ラフは `needs_regen`、再検査不能の元ラフは `unverified` に残る。分割 CLI ではどちらも次の `stage4` の処理対象となる。
MCP の `numbertales_get_run_logs` でも `stages.stage4.unverified` に元ラフのパスが並ぶ。
修正後の再検査に `禁止事項: 〜` が残った画像は `stage4_paths.content_blocked` に記録して清書候補から外し、`analysis_log.json` の行に `content_blocked: true` を付け、元ラフを `needs_regen` に回す（ログ照会では `stages.stage4.content_blocked`）。

---

## 7. 関連規約

### Stage 2 画像観察ログ

`stage2_db/design_reference/`（合同では `char_{NNN}/stage2_db/design_reference/`）に
`prompt.txt` / `run_meta.json` / `notes.md` を保存する。
`run_meta.json` は AIHints 原文（`ai_hints`）、`ai_tags` を優先したモデル投入文面（`generation_ai_hints`）、参照候補、観察で実際に使った `sources`、
`observations` / `unknowns` / `conflicts`、失敗理由 `warning`、回答 `user_decision` を保持する。
`stage2_db/db_summary.json` の `character_spec` には `number_print_spec`（番号仕様原文）、
`appearance_detail_spec`（対象形態の部位仕様原文）、`ai_tags`（対象形態の現行特徴）、`detail_reference_paths`（Stage 4・合同合成へ渡す部位図）も保存する。
保存済み `design_reference.ai_hints` は原文を維持し、Stage 3・4 への投入時にも同じ生成用文面へ整える。
参照候補リストと実添付は異なるため、観察に使われた画像は `design_reference.sources` で確認する。

観察キャッシュ（prompt-pack の `run.observation_cache: true`、Issue #119）を使うと、観察に成功した結果を出力ベースの
`_cache/design_reference/<キー>.json` に残し、次の実行で使い回す（実行フォルダーの外。`output/` 直下や `--out` の直下）。
キーは観察の指示文・正典の AIHints・形態・番号・観察に渡す公式画像それぞれの中身の SHA-256・観察モデルから作る。
`run_meta.json` の `observation_cache` に `key` と `hit`（`true` なら使い回し、`false` なら観察してキャッシュに書いた）を残す。
キャッシュを使わない実行には `observation_cache` が無い。観察なしで続行を承認した結果（`fallback_approved`）はキャッシュに残さない。
観察し直したいときは該当するキャッシュのファイルを消す。

状態は `running` → `ok`、または `awaiting_confirmation` → `fallback_approved` / `cancelled`。
中止済み run は再利用せず新規実行する。同一 run の再開では入力が一致する保存結果を使い、
プロンプト・ノートを初期化し直さない。AIHints / 参照候補が変わった場合は新規実行が必要。

- **絶対に上書きしない**: 既存 run の `prompt.txt` / `run_meta.json` / `notes.md` は失敗時でも残す。新しい試行は必ず新フォルダ。
- **MIME 整合性**: Gemini が JPEG を返しているのに `.png` で保存されると後段の Anthropic API などに弾かれる。
  - 保存側は [`src/utils/image_io.py`](../src/utils/image_io.py) の `save_image_bytes()` がバイト列マジックで自動補正する。
  - 既存ファイルの一括検証/修正は [`tools.md`](tools.md#画像-mime-チェック-check_image_mime) を参照。
- **不要なフォルダの削除**: レビュー済みで残しておく価値のない run は手動削除でよい。ただし notes.md に教訓を残してからにする。

合同の Stage 1 は全員の加工後に `stage1_prompts.gemini_refinement` を人物別に記録します。Tripo を残高不足・残高照会失敗・キー未設定で省いたときは `tripo_review.skipped=true` と理由を保存し、完成画像を返します。
