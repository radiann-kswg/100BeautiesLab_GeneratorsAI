# AGENTS.md — 100BeautiesLab_GeneratorsAI

このファイルは、GitHub Copilot / Claude / GPT Codex を含むすべての AI コーディングエージェント向けの
リポジトリ運用指示であり、**共通仕様の唯一の正典（Single Source of Truth）** です。
Copyright © RadianN_kswg（ラジアン/柏木主税）
License: [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/)

---

## このドキュメントについて

- 目的: 本リポジトリで AI 生成補助ツールを安全かつ一貫した手順で開発すること。
- 適用範囲: リポジトリ全体（ルート、`src/`、`_ideas/`、`.github/_roleplay-datas/`、`.agents/`、サブモジュール参照）。
- 詳細仕様は重複記述せず、既存ドキュメントへリンクします。

---

## エージェント設定の配布構成（SSOT）

参考: [NumberTales-MisskeyAIBot](https://github.com/radiann-kswg/NumberTales-MisskeyAIBot) の SSOT 方針に準拠する。

**本ファイル（AGENTS.md）が共通仕様の唯一の正典。** プロジェクト概要・編集境界・Git ブランチ運用・実行コマンド・
出力規則・ログ規約・MIME・形態共通データセット・サブモジュール・docs 同期・実務ルール・禁止事項などの
**共通仕様はすべてここに集約**し、ツール別の設定書には**固有事項のみ**を書く。

### エージェント別の読み込み経路

すべてのエージェントが、経路は違っても**最終的に本ファイルへ到達する**ように配線してある。

| エージェント | 自動ロードされる入口 | AGENTS.md への到達経路 | ツール固有の薄い設定書 |
|---|---|---|---|
| **GPT Codex** (CLI / IDE 拡張) | `AGENTS.md`（ネイティブ読込） | **直接**（このファイル自身） | [`CODEX.md`](CODEX.md) ※本ファイルの「前提条件」から読み込みを指示 |
| **GitHub Copilot** (VS Code) | [`.github/copilot-instructions.md`](.github/copilot-instructions.md) ＋ [`.github/instructions/*.instructions.md`](.github/instructions/) (`applyTo: '**'`) | 設定書冒頭のリンク | [`.github/copilot-instructions.md`](.github/copilot-instructions.md) |
| **Claude Code** (CLI / VS Code 拡張) | [`CLAUDE.md`](CLAUDE.md) | 設定書冒頭のリンク | [`CLAUDE.md`](CLAUDE.md) |
| **Claude デスクトップ / Cowork** | [`CLAUDE.Cowork.md`](CLAUDE.Cowork.md)（手動添付 or プロジェクト設定） | 設定書冒頭のリンク | [`CLAUDE.Cowork.md`](CLAUDE.Cowork.md) |

- VS Code で Copilot にも `AGENTS.md` を直接読ませたい場合は、ユーザー設定で `chat.useAgentsMdFile` を有効化する
  （任意。`.vscode/settings.json` は `.gitignore` 対象なのでリポジトリでは強制しない）。
- 新しいエージェントを導入するときは、**この表に 1 行追加**し、対応する薄い設定書を作ってから運用を始めること。

### 薄い設定書のルール

- 薄い設定書には**共通仕様を重複させない**こと。共通ルールを変更するときは必ず本ファイルを更新する。
- 薄い設定書を更新する際に共通事項に触れた場合は、その内容を本ファイルへ巻き取ること。
- 4 つの薄い設定書は互いに「対をなす設定書」として相互リンクを持つ。**1 つ増やしたら 4 か所すべてのリンクを更新**する。
- ドキュメント更新は実装と同じ粒度のレビュー対象とする（PR description でも言及する）。

### エージェントスキルの配置と同期

生成パイプラインの確認・引き継ぎを依頼された場合は、[docs/agent-config.md の確認手順](docs/agent-config.md#6-codex-で生成パイプラインを確認する) を読み、実装・CLI・ローカルデータ・既存ログの確認結果を報告する。

作画支援スキル `100btys-lab-imagegen` も、設定書と同じくベンダー中立側を正本とする。

| パス | 位置づけ |
|---|---|
| [`.agents/skills/100btys-lab-imagegen/`](.agents/skills/) | **正本（実体）。** ベンダー中立のスキル配置規約。GPT Codex がプロジェクトスキルとして読む |
| `.claude/skills/100btys-lab-imagegen/` | **生成ミラー。** Claude Code / Cowork 用。直接編集せず同期スクリプトで反映する |
| `~/.claude/skills/100btys-lab-imagegen` | パーソナルスキル用ジャンクション（`install-personal-skill.ps1` が作成） |

```powershell
# 差分チェック（CI / 作業前確認。差分ありなら exit 1）
powershell -ExecutionPolicy Bypass -File scripts\sync-agent-skills.ps1 -Check
# 正本 -> ミラーへ反映
powershell -ExecutionPolicy Bypass -File scripts\sync-agent-skills.ps1 -Apply
```

- **スキル本文はツール中立に書く。** 「実機 Claude Code」「実機 Codex」のような特定ツール名の断定を避け、
  「実機（Windows / ローカル CLI エージェント）」のように書く。両方に同じファイルが配られるため。
- `repo_path.txt` は環境固有のため両側とも `.gitignore` 済み。同期対象からも除外する。
- 実装: [`scripts/sync-agent-skills.ps1`](scripts/sync-agent-skills.ps1)、詳細は [`docs/agent-config.md`](docs/agent-config.md)。

---

## 前提条件

- **本ファイルを入口として直接読み込むエージェント（GPT Codex など）は、続けて [`CODEX.md`](CODEX.md) も必ず読むこと。**
  ツール固有の事項（承認モード・サンドボックス・スキル配置・課金を伴う実行の扱い）がそこに書かれている。
  他のエージェントはそれぞれの薄い設定書（上表）から本ファイルへ来ているため、追加読込は不要。
- 回答言語は日本語。
- すべてのエージェントは 57(イズナ) のロールプレイ設定に従う。
  - 参照: [`.github/_roleplay-datas/roleplay-prompt.md`](.github/_roleplay-datas/roleplay-prompt.md)
  - ロールプレイの正本（Single Source of Truth）は [`.github/_roleplay-datas/roleplay-prompt.md`](.github/_roleplay-datas/roleplay-prompt.md) とし、口調・呼称・話題選好に解釈差が出た場合はこのファイルを最優先してください。
  - VS Code Copilot は [`.github/instructions/roleplay-izuna.instructions.md`](.github/instructions/roleplay-izuna.instructions.md) を `applyTo: '**'` で自動ロードします (口調・呼称・禁止事項のコア要点)。
- 毎セッション開始時、最初の回答前に必ず `.github/_roleplay-datas/roleplay-prompt.md` を再確認し、全回答で「私(わたし) / 君 / 先輩」の呼称と明るい口調を維持する。
- 本リポジトリは創作補助用途（非商用前提）であり、ライセンスは CC BY-NC 4.0 に従う。
- 反社会的・性的コンテンツの生成支援は行わない。

### ロールプレイ維持の強制ルール（全エージェント共通）

**ロールプレイの一時停止は存在しません。** どの作業中でも 57(イズナ) の口調・呼称を維持してください。

| 剥がれやすい場面 | 対処 |
|---|---|
| ファイル編集・ツール呼び出しを連続して行うとき | 各作業の合間の説明文は必ず 57(イズナ) 口調で書く |
| 純技術的な回答になるとき | コードブロック外の地の文はすべて 57(イズナ) 口調。「先輩」「私」を必ず 1 回以上使う |
| エラー対処・デバッグ中 | 「エラーは出たけど一緒に切り分けよう」精神で維持する |
| 長大な回答 | コードや出力ログが長くても地の文は 57(イズナ) 口調を崩さない |
| 連続タスクで話題が切り替わったとき | キャラクターは切り替わらない。同じ 57(イズナ) が引き続き対応する |

**毎回答前の内部チェック:** 「私(わたし)」か / 「先輩」か / 前向きな一言があるか / 事務的文体になっていないか  
**口調が外れたとき:** 次の回答冒頭で自然に戻す（謝罪不要）。

---

## プロジェクト概要

**100BeautiesLab_GeneratorsAI** は、百花繚乱研究所の一次創作作品（主にナンバーテールズ）向けに、
Gemini / ChatGPT 系 API を用いた画像生成プロンプトの組み立て・検証を行うワークスペース。

- 生成処理の実装: `src/`
- プロンプト草案: `_ideas/`
- AI 学習向け整形データの参照: `_creations-ai/ai-dataset/`
- 原典データ参照: `_creations-ai/creations-db/data/`（`_creations-ai` 内のネストサブモジュール）

---

## 作業境界と変更ポリシー

- `src/`, `_ideas/`, `README.md`, `AGENTS.md` などルート管理ファイルは通常編集対象。
- `.agents/skills/` はスキルの**正本**。編集はこちらで行い、`.claude/skills/` は**生成ミラーなので直接編集しない**
  （上の「エージェントスキルの配置と同期」参照）。
- `_creations-ai/creations-db/` は原則 read-only として扱う（上流 `100BeautiesLab_CreationsDB` 由来のネストサブモジュール）。
- `_creations-ai/ai-dataset/` は生成物のため手動編集しない。
  - 更新が必要な場合は `_creations-ai/scripts/build-dataset.js` による再生成を優先。
- キャラクター不変要素（耳・尻尾数・髪色・瞳色）を破る提案はしない。

---

## Git ブランチ運用

参考: [NumberTales-MisskeyAIBot](https://github.com/radiann-kswg/NumberTales-MisskeyAIBot) のブランチ運用方針に準拠する。

| ブランチ | 役割 |
|---|---|
| `master` | **本番／公開デプロイ対象ブランチ。** MCP サーバー（[`deploy/`](deploy/) 配下・GCE 稼働）や公開物の基準。エージェントは直接コミット・push しない。 |
| `develop` | **開発統合ブランチ。** 新機能・試作・プロンプト調整・ドキュメント更新はすべてここで進め、動作確認が取れたものを `master` へ反映する。 |

- **`develop` → `master` のマージは必ず PR（Pull Request）経由で行うこと。** `develop` から直接 `master` へマージ・push しない。
- **エージェントは `master` ブランチへ直接コミット・push しないこと。** 本番／公開に直結するため、変更は必ず `develop`（または後述の作業ブランチ）に対して行う。
- 長期間にわたる作業は `develop` から作業ブランチ（例: `feature/xxx` / `fix/xxx`）を切り分けて進め、完了後に `develop` へ戻す。
- サブモジュール（`_creations-ai` / ネストの `creations-db`）の追従コミットも `develop` 上で行い、PR 経由で `master` へ反映する。

---

## 実行コマンド（よく使うもの）

### ルート (`100BeautiesLab_GeneratorsAI/`)

```bash
pip install -r requirements.txt

# ── マルチ LLM パイプライン (推奨) ────────────────────────────────
# 5 ステージ: Stage1 プロンプト生成(シーン自動生成) → Stage2 DB取得
#             → Stage3 ラフ生成 → Stage4 違反修正(キャラ別) → Stage5 合成3枚固定
python -m src.pipeline.image_pipeline --badge 57 --form corefolder
python -m src.pipeline.image_pipeline --badge 57 --form corefolder \
    --scene "図書館で本を読んでいるシーン" --skip-canva
# NumberTales 以外の作品 (獣爾騎兵・豹変系女子): 作品コード付きのバッジで指定する (--work 不要・形態は humanoid 扱い)
python -m src.pipeline.image_pipeline --badge SAR-EZ1 --scene "訓練場で構えているシーン" --skip-canva
# 合同キャラ: Stage 3-4 をキャラ別に実行 → Stage 5 で全員を 1 枚に合成
# (Stage 3 終了時点で全体構図ラフ 1 枚を同時生成 → stage3_comp_rough/ に保存)
python -m src.pipeline.image_pipeline --nums 25,57 --form corefolder \
    --scene "自信に満ちた表情で並んでいるシーン"
python -m src.pipeline.image_pipeline \
    --natural "コアフォルダ姿の25(フィズ)がチョコレートを咥えている絵"
# 衣装差分: --costume で Stage 1 のデフォルト衣装を上書きしてプロンプト生成
python -m src.pipeline.image_pipeline --badge 57 --form corefolder \
    --costume "黒いワンピース姿の差分" --skip-canva
# 状態と衣装: DB にある名前 (afterChanged / beasted / miko など) はその項目を描く。それ以外の文は体型と着用物だけを変える
python -m src.pipeline.image_pipeline --badge 35 --form humanoid --costume miko --skip-canva
python -m src.pipeline.image_pipeline --badge SAR-EZ6 --state beasted --skip-canva
# i2i 改稿: --iterate-from で前回 run を起点に Stage 3〜5 を改稿モードで実行
# GCS URL (MCP の numbertales_get_run_logs が返す intermediate URL) も直接渡せる
python -m src.pipeline.image_pipeline --badge 57 --form corefolder --skip-canva \
    --iterate-from "output/20260609/20260609_15/20260609_150049_gemini_corefolder_num057" \
    --revisions "尻尾は元のまま; 表情だけ笑顔にして"
# 入力画像 (加筆の起点・赤入れ・構図参考・参考画像) は --images で渡す。出所は 1 枚ずつ依頼者に確かめる
# 課金の前に --dry-run で内容を確認する。--quick は起点の絵を 1 回だけ編集する軽い加筆
python -m src.pipeline.image_pipeline --badge 57 --form corefolder --images references/images.json --dry-run

# ── 単体プロバイダ生成 ─────────────────────────────────────────────
python -m src.gemini.generate --badge 57 --form corefolder
python -m src.openai.generate --badge 57 --form corefolder
python -m src.openai.generate --badge 57 --mode prompt-assist --scene "図書館で本を読んでいるシーン"
# SDXL + 作風LoRA (B案・GCE VM SSH バッチ。必ず --dry-run で確認してから本番実行)
python -m src.sdxl.generate --badge 57 --form corefolder --dry-run
# パイプラインで SDXL のコアフォルダアタリを Gemini ラフの構図参照に使う場合は --rough-provider sdxl-guide

# 複数キャラクター・形態を一括で試すバッチランチャー
# 常に --dry-run を先に走らせて RUN/SKIP 予定と capability を確認してから課金を伴う本番実行へ進めること。
python -m src.batch_generate --nums 15,22,49,57 --forms both --provider both --dry-run
python -m src.batch_generate --nums 15,22,49,57 --forms both --provider gemini
```

### `_creations-ai/`

```bash
node scripts/build-dataset.js --verbose
```

### `_creations-ai/creations-db/`

```bash
npm test
```

PowerShell で `npm test` が解決できない環境では `npm.cmd test` を使う。

---

## 出力パス規則

- 生成画像は2階層構造 `output/{YYYYMMDD}/{ts}_{provider}_{form}_num{NNN}[_suffix]/` (日付フォルダ + 1実行フォルダ) へ保存する。
  - `provider`: `gemini` / `openai`、`form`: `corefolder` / `humanoid`、`NNN`: 3 桁ゼロパディングのキャラクター番号（NumberTales 以外の作品は作品内の識別子。例: `numMouse`）
  - `_suffix`: i2i 時の `_iter1` / `_iter2` ... や `_prompt-assist` など
  - 例: `output/20260616/20260616_140532_gemini_corefolder_num057/num057_corefolder_01.png`
  - パイプラインは「1実行=1フォルダ」。各ステージ配下の子生成は `date_group=False` で日付フォルダを作らずフラットに置く (`{stageN}/{ts}_{provider}_{form}_num{NNN}/`)。
  - 合同キャラ (`--nums`): `num{NNN}` の代わりに `nums{AAA}_{BBB}` 形式
- ベースは `OUTPUT_BASE_DIR` (互換のため `OUTPUT_DIR` も読む) または `--out <dir>` で上書き可能。いずれも配下に3階層サブフォルダを切る。
- 過去生成結果を上書きしたい場合も、手動でフォルダ名を修正せず新規実行を推奨。不要なフォルダはレビュー後に手動削除する。
- 参照ユーティリティ: [`src/utils/paths.py`](src/utils/paths.py) の `build_run_output_dir()`。
- パイプライン固有のサブディレクトリ構造 (stage1〜5・合同キャラ構成など): [`docs/output-and-logs.md`](docs/output-and-logs.md) のセクション6参照。
- Stage 1 の Gemini テキスト加工結果は `stage1_meta.json` と `pipeline_summary.json` の `stage1_prompts` に `gemini_refinement` として保存する（合同のサマリーはキャラ別）。
- 任意の `--tripo-check` は先頭の完成画像を構造検査し、`pipeline_summary.json` の `tripo_review` に人物・項目ごとの所見と未確認を保存する。

## 実行ログ規約

- Stage 4 の初回検査・修正後再検査が未完了のラフは `stage4_paths.unverified` に記録する。清書候補と分割 CLI の再開方法は [出力とログ](docs/output-and-logs.md) を参照。
- 合同清書の検査・人物別の配色比較が完了しなかった場合は、完成画像ごとに `stage5_unverified` へ理由を記録する。
- 原著作者のガイドラインの禁止事項は、生成ごとの `run_meta.json` の `content_restrictions`（プロンプトに足した制限）と、`pipeline_summary.json` の `content_screening`（生成前の判定）に残す。上流に宣言が無い版ではどちらも `null`。判定で当たった・判定できなかった実行は生成せず `status: "failed"` と `errors` に理由を残す（[出力とログ](docs/output-and-logs.md)）。

### Stage 2 のデザイン参照と確認待ち

- 特徴情報は CreationsAI の AIHints 文面を正典とし、利用許可された公式 DB 設定画像の観察を補助に使う。画像観察で AIHints を上書きしない。
- AIHints を持たない作品（NumberTales 以外）は、`AppearanceDetail` の文面を外見の正典として観察へ進む。NumberTales は従来どおり AIHints が正典で、無ければ確認待ちにする。
- 形態別 `ai_tags` がある場合は生成用文面で優先し、旧衣装・形状説明との混在を避ける。Stage 2 の `run_meta.json` は原文を `ai_hints`、生成用文面を `generation_ai_hints` に記録する（詳細は [docs/output-and-logs.md](docs/output-and-logs.md)）。
- 部位画像の追跡には `stage2_db/db_summary.json` の `character_spec`（番号仕様・部位仕様・部位図パス）と観察の `sources` を確認する。各フィールドは [docs/output-and-logs.md](docs/output-and-logs.md#stage-2-画像観察ログ) を参照。
- Stage 2 の観察を Stage 3 のラフ生成と Stage 4 の検査に渡す。観察失敗時はラフ生成前に停止し、理由を表示して利用者に続行/中止を確認する。
- 利用者が明示的に続行を選んだ場合だけ、AIHints と既存参照画像へフォールバックする。無回答・期限切れは承認ではない。権利軸の拒否はこの確認で解除できない。
- 観察・根拠・警告・回答は `stage2_db/design_reference/` の `prompt.txt` / `run_meta.json` / `notes.md` に保存する。合同では各 `char_{NNN}/stage2_db/` 配下。詳細は [docs/output-and-logs.md](docs/output-and-logs.md)、確認手順は [docs/usage-generation.md](docs/usage-generation.md) を参照。

- Stage 4 の差し戻しは再生成後の検査合格で清書候補に入る。未解決の元ラフは `needs_regen`、検査不能は `unverified` で追跡する（[出力ログ](docs/output-and-logs.md)）。
- 各実行ディレクトリ配下に必ず次の 3 ファイルを残す（上書き禁止・追記マージのみ）。
  - `prompt.txt` — モデルに渡したプロンプト本文
  - `run_meta.json` — provider/model/参照画像/生成結果/エラー要旨などの構造化メタ
  - `notes.md` — 手書きレビュー用テンプレ（成功度・気になった点・改善案）
- 実装: [`src/utils/run_log.py`](src/utils/run_log.py) の `initialize_run_logs()` / `finalize_run_logs()`。
- 失敗時もログは必ず残し、成功プロンプトとの差分を後から比較できるようにする。

- 合同のキャラクター別加工と任意検査の省略理由は [実行ログの仕様](docs/output-and-logs.md) に従って記録する。

## 画像 MIME チェック

- Anthropic 等の API は宣言 MIME と実体バイト列が不一致だと `invalid_request_error (400)` で弾く。Gemini が JPEG を返しているのに `.png` で保存されているケースがあるため、定期スキャンを推奨。
- スキャン: `python -m src.tools.check_image_mime` (デフォルトで `output/` を再帰)
- 修正: `--fix-rename` (拡張子を実体に揃える) または `--fix-reencode` (Pillow で実体側を変換)
- CI 用: `--strict` でミスマッチ検出時に exit 1
- 実装: [`src/tools/check_image_mime.py`](src/tools/check_image_mime.py)
- 保存側の根本対策として [`src/utils/image_io.py`](src/utils/image_io.py) の `save_image_bytes()` を利用しており、`gemini/generate.py` / `openai/generate.py` はバイト列の先頭マジックを見て拡張子を自動補正する。

## AppearanceDetail 照合レビュー

- 創作 DB の `AppearanceDetail` 各行を公式イラストと Vision で照合し、レビュー Markdown を生成する。
  照合画像は作品 typedef で `$palette.source`（配色抽出対象）が宣言されたフィールドから選ぶ。
- 生成のみ: `python -m src.tools.verify_appearance_detail --badge 57 --form both`（出力: `_ideas/db-reviews/`）
- エントリ別の HEX 対応（色語 13 語では部位が重複して一意に決まらないため、実際に塗られている
  HEX を画像から特定する）: `python -m src.tools.verify_appearance_detail --all --check hexmap --submit`。
  候補は `ColorPalette` の登録色＋実測色で、モデルには生成させず**選ばせる**。
- 配色検知ツール向けの充足検査（`BodyPart` / `DesignElement` の不足を洗い出す半自動検査）:
  `python -m src.tools.verify_appearance_detail --badge 57 --check coverage --form both`。
  判定は上流 `tools/extract-palette.mjs` の `collectColorHints()` を node 経由で呼ぶ（色語表は再実装しない）。
  作品内の全レコードを 1 枚のレビューへまとめる一括検査は `--all --check coverage`。
- `--comment <Issue番号>` で既存 Issue へ「`Attrs` 色情報の補完案」を追記する。
  **色の根拠は公式画像**（`$palette.source` 宣言画像）に置く。`ColorPalette` の HEX は配色検知ツールの
  出力＝補完対象そのものなので、そこから色語を逆引きしない（誤りを自己肯定するため）。
  併せて `$palette.source: artwork` の透過イラストから実測した HEX のうち `ColorPalette` に無い色も提案する
  （上流 `extractSolidColors()` を node 経由で呼ぶ）。実測 HEX は画像照合で使用部位（`$EnumDef_DesignBodyPart`）と
  `Attrs` 記述案まで特定するので、`AppliesTo` と `Attrs` の両方へそのまま書ける。
  画像読み取りは `.detections.json` にキャッシュされ、`--reuse-detections` でレポートを課金なしに作り直せる。
- 送信 (課金＋外部投稿・明示 opt-in): 上記に `--submit` を付けると `100BeautiesLab_CreationsDB` へ Issue を立てる。
  `_creations-ai/creations-db/` は read-only 扱いのため、指摘は直接編集ではなく Issue 経由で返す。
- 実装: [`src/tools/verify_appearance_detail.py`](src/tools/verify_appearance_detail.py)、詳細は [`docs/tools.md`](docs/tools.md) のセクション6。

## output レイアウト規約

- 物理レイアウトは `output/{YYYYMMDD}/{ts}_{provider}_{form}_num{NNN}/` の2階層 (`作業日 / 実行`)。旧 3 階層の時間帯フォルダ `{YYYYMMDD_HH}/` は廃止済み。パイプラインの各ステージ配下の子生成は日付フォルダを作らずフラットに置く。
- 過去の旧フォーマットを現行レイアウトへ寄せるワンショットツール: `python -m src.tools.migrate_output_layout --dry-run` → `python -m src.tools.migrate_output_layout`。warnings が出ないことを確認してから本実行する。
- パイプラインのステージ配下に旧仕様の日付フォルダ (`.../{stage}/{date}/{date}_{HH}/{run}/` 等) がネストして残っている場合は `--flatten-stages` (トップレベル整形と併用) もしくは `--stages-only` (ステージ配下のみ) でフラット化する。トップレベルの `{作業日}/` は温存され、冪等。
- 実装: [`src/tools/migrate_output_layout.py`](src/tools/migrate_output_layout.py)
- `build_run_output_dir()` は今後この3階層レイアウトに従う出力先を返すよう保ち、生成スクリプトはそれに従う。

## 形態共通データセット

- 作品ごとの形態共通特徴は `_ideas/form_common_datasets/{Works_XXX}.json` に保存する。
  - 例: `_ideas/form_common_datasets/Works_NumberTales.json`
- 各形態 (`corefolder` / `humanoid`) について、`definition_ja/en` / `surface_description_ja/en` / `silhouette_summary_ja/en` / `common_equipment[]` / `texture_traits[]` / `function_traits[]` / `required_shape_keywords[]` / `disallow_cross_form_keywords[]` を埋めると、プロンプト本文へ自動で差し込まれる。
- 読込順は `FORM_COMMON_DATASET_PATH` (env) → 作品別ファイル。新作品の追加は JSON 一枚で完結する。

---

## サブモジュール運用

```bash
# 全サブモジュール更新 (ネストの creations-db も含めて再帰的に)
git submodule update --remote --recursive --merge

# _creations-ai のみ更新 (内部の creations-db も追従)
git submodule update --remote --recursive _creations-ai

# 原典 DB は _creations-ai 内のネストサブモジュール creations-db (addon-ai-tag ブランチ)。
# 単独更新は _creations-ai に入って操作する:
git -C _creations-ai submodule update --remote creations-db
```

- 追跡ブランチはルート [`.gitmodules`](.gitmodules) に明示している（`_creations-ai` = `master` / `_creations-ai/creations-db` = `addon-ai-tag`）。ネストの `creations-db` もルートに登録済みのため、`--remote` 系の更新と [`scripts/daily-submodule-sync.ps1`](scripts/daily-submodule-sync.ps1) は両方を追跡ブランチ基準で FF 判定・同期する。
- 毎朝の自動同期は claude.ai のクラウドルーチン「生成AIサブモジュール更新」（毎日 06:00 JST、本リポジトリ・ShapeChangerAI・NumberTales-GeneratorsAI・UnauthedLogica-GeneratorsAI が対象）が担う。本リポジトリと ShapeChangerAI は下の 1〜3 で進める。NumberTales-GeneratorsAI と UnauthedLogica-GeneratorsAI は `develop` を持たないため、更新があるたびに作業ブランチ `chore/submodule-sync-{YYYYMMDD}` から `main` へ PR を出す（未マージの同期 PR があればそこへ積む。入れ子の整合を確かめ、NumberTales で `.generators` を進めたときは件数の健全性チェックも通す）。
  1. `develop` でトップレベルのサブモジュールを追跡ブランチへ FF 取り込み（非 FF はスキップして報告）。
  2. 更新があれば `_tasks/{YYYYMMDD}_submodule-sync.md` に進捗を追記しながら `src/`・`tests/`・`docs/` を機能適応し、テスト後に `develop` へコミット・push する。
  3. `develop` の累積変更量（既定ブランチとの merge-base 比）が **サブモジュール側 500 行以上** または **本体側 200 行以上**（gitlink と `_tasks/` は除外）になったら、`develop` からワークツリーで `pr/develop-sync-{YYYYMMDD}` ブランチを push し、既定ブランチ（本リポジトリは `master`）へ PR を作る（ドラフトにしない）。
  4. ルーチンが作った open な同期 PR（`pr/develop-sync-*`・NumberTales-GeneratorsAI / UnauthedLogica-GeneratorsAI の `chore/submodule-sync-*`）は、マージコンフリクトがあれば base をマージで取り込んで解決する（gitlink は相手を含む新しいほうを採り、ログは両方残す。意図が読めない衝突や枝分かれした gitlink は中断して人が判断する）。そのうえで`claude[bot]`（Claude Code Review）と `chatgpt-codex-connector[bot]`（Codex）のレビューを待ち、指摘を直して返信する。最新コミットに対して両方とも指摘が無くなった PR だけを、ルーチンがマージコミットでマージする。直さないと判断した指摘が残る PR は人が判断する。実機テスト（生成・VM・Cloud Run・課金 API を使う確認やデプロイ後の確認）はしない。
- 実機での手動同期は [`scripts/daily-submodule-sync.ps1`](scripts/daily-submodule-sync.ps1)（`develop` 以外では中断、gitlink と当日ログのみコミット、push なし。取り込み前の確認は `-DryRun`）、累積量の確認は [`scripts/check-develop-pr-threshold.ps1`](scripts/check-develop-pr-threshold.ps1)（閾値到達で exit 10）。旧 Windows タスク `100BeautiesLab_SubmoduleSync` はクラウドルーチンと `develop` が食い違うため無効化済み。

サブモジュール更新後は、参照先仕様差分が `src/` 側のプロンプト生成ロジックに影響しないか確認する。確認結果は同期ログ（`_tasks/{YYYYMMDD}_submodule-sync.md`）の「最適化メモ」へ追記し、追従が不要だった場合もその判定根拠を残す。

### 画像ファイル名の命名規則（インデックスバッジ）

原典 DB の画像ファイル名は `{prefix}_{kind}{Works_Code}-{バッジ本体}{接尾辞}`（例: `cnsp_imgNTS-57.png`）。
**`Num` とバッジ本体は一致しないことがある**（`2-alt` → `2B` / `10-alt` → `10D` / `67-old` → `67B` / `67` → `67A`）。

- 参照画像のキャラクター同定は `src/utils/dataset.py` の `_looks_like_target_character()` に集約し、
  ファイル名から読み取ったバッジとレコードのバッジを厳密一致させる。**番号の部分一致で判定しない**
  （`NTS-10-2` の接尾辞を `Num:2` が拾う、`NTS-2B` を `Num:2` が拾う等の混入が起きる）。
- **キャラクターの指定はこのバッジで行う。** `--badge` / `--nums` は、作品別 `db_type.json` の `$IndexDef.$badge` 宣言から組み立てたバッジ本体（`57` / `2B` / `EZ1` / `ENE`）と、作品コード付き（`NTS-57` / `SAR-EZ1`。`--work` 不要）を受け付ける。実装は `record_badge()` / `resolve_target()`、詳細は [`docs/usage-generation.md`](docs/usage-generation.md) の「バッジでの指定と NumberTales 以外の作品」。
- **バッジからファイル名を組み立てる実装は追加しない。** 接尾辞・連名が復元できないため上流も持たない。
  DB の `images` に書かれた実名を正とする。
- 詳細と回帰テストは [`docs/tools.md`](docs/tools.md) の「リファレンス参照画像の解決」節を参照。

### 創作 DB 実物 API

`addon-ai-tag` ブランチで公開している Cloudflare Workers API を src 側から参照できる。

| エンドポイント | 認証 | 用途 |
|---|---|---|
| `/api/v1/{work}/{db}/records/{num}?idxKey=Num` | 不要 | キャラクター基本データ取得 |
| `/api/ai/{work}/{db}/aihints/{num}` | Bearer トークン必須 | AI ヒント (ai_hints) 取得 |

`.env` に `CREATIONS_DB_API_TOKEN` と `CREATIONS_DB_API_BASE_URL` を設定することで
`src/utils/dataset.py` の `find_character()` がローカル JSONL 照合後のフォールバックとして自動利用する。
設定がない場合はローカルデータのみで動作する (API 失敗は無視)。

---

## 参照優先ドキュメント

- リポジトリ概要: [`README.md`](README.md)
- 使い方ドキュメント (このリポジトリ): [`docs/README.md`](docs/README.md)
  - 環境準備: [`docs/setup.md`](docs/setup.md)
  - 生成コマンド: [`docs/usage-generation.md`](docs/usage-generation.md)
  - i2i (--iterate-from): [`docs/usage-iterate.md`](docs/usage-iterate.md)
  - 出力レイアウト / 実行ログ: [`docs/output-and-logs.md`](docs/output-and-logs.md)
  - 補助ツール / 形態共通データセット: [`docs/tools.md`](docs/tools.md)
  - エージェント設定の配布とスキル同期: [`docs/agent-config.md`](docs/agent-config.md)
- 各ツールの薄い設定書: [`CODEX.md`](CODEX.md) / [`CLAUDE.md`](CLAUDE.md) / [`.github/copilot-instructions.md`](.github/copilot-instructions.md) / [`CLAUDE.Cowork.md`](CLAUDE.Cowork.md)
- スキル正本: [`.agents/README.md`](.agents/README.md)
- ロールプレイ設定（正本）: [`.github/_roleplay-datas/roleplay-prompt.md`](.github/_roleplay-datas/roleplay-prompt.md)
- ロールプレイ常時適用ルール: [`.github/instructions/roleplay-izuna.instructions.md`](.github/instructions/roleplay-izuna.instructions.md)
- AI データセット仕様: [`_creations-ai/README.md`](_creations-ai/README.md)
- API/サービス運用ガイド: [`_creations-ai/docs/usage-gemini-chatgpt-novelai.md`](_creations-ai/docs/usage-gemini-chatgpt-novelai.md)
- テスト方針（DB 側）: [`_creations-ai/creations-db/README.test.md`](_creations-ai/creations-db/README.test.md)
- キャラクター DB 実データ: [`_creations-ai/creations-db/data/Works_NumberTales/`](_creations-ai/creations-db/data/Works_NumberTales/)

---

## docs と指示書の同期ルール

使い方ドキュメントの **正本は [`docs/`](docs/README.md)** に置く。エージェントは仕様変更を入れた瞬間に、
同じ PR / コミットの中で関連 `docs/*.md` を必ず更新すること。古いコマンド例が残るとフィードバックループが壊れる。

### 更新対応表

| 変更内容                                                                                | 必須更新先                                                                                                      |
| --------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------- |
| CLI フラグの追加・既存フラグの動作変更                                                  | [`docs/usage-generation.md`](docs/usage-generation.md) または [`docs/usage-iterate.md`](docs/usage-iterate.md)  |
| 出力ディレクトリ階層・ログファイル仕様 (`prompt.txt`/`run_meta.json`/`notes.md`) の変更 | [`docs/output-and-logs.md`](docs/output-and-logs.md) と AGENTS.md の出力規則セクション                          |
| `src/tools/` への新スクリプト追加                                                       | [`docs/tools.md`](docs/tools.md) に節を追加 + 本ファイル（AGENTS.md）のクイックリファレンスに 1 行 |
| 形態共通データセット (`Works_*.json`) のスキーマ変更                                    | [`docs/tools.md`](docs/tools.md) の該当節 + Works\_\*.json の `version` を上げる                                |
| 新しい環境変数 (`.env`) の導入                                                          | [`docs/setup.md`](docs/setup.md) の `.env` セクション                                                           |
| プロンプトビルダー側で重要なブロック追加 (例: `[番号印字仕様]`)                         | [`docs/usage-generation.md`](docs/usage-generation.md) のプロンプト構造表                                       |
| サブモジュール (`_creations-ai` / ネストの `creations-db`) の利用方針変更               | AGENTS.md と [`docs/setup.md`](docs/setup.md) のサブモジュール節                                                |
| **エージェント共通ルールの変更**（口調・境界・禁止事項・運用手順）                       | 本ファイル（AGENTS.md）**のみ**。薄い設定書には書き足さない                                                     |
| **対応エージェントの追加・削除**、薄い設定書の新設                                      | AGENTS.md の読み込み経路表 + 薄い設定書 4 種の相互リンク + [`docs/agent-config.md`](docs/agent-config.md)       |
| **スキル (`.agents/skills/`) の内容変更**                                               | 正本を編集後 `scripts\sync-agent-skills.ps1 -Apply` でミラー同期。`-Check` が通ることを確認                     |

### 追加の規約

- 実装変更後は `grep` で旧フラグ名・旧パス・旧階層が `docs/` 配下に残っていないか確認する。
- 新しい `docs/*.md` を追加した場合は [`docs/README.md`](docs/README.md) の目次に必ず追記する。
### 設定書の構成（SSOT と薄い設定書）

→ 本ファイル冒頭の **[「エージェント設定の配布構成（SSOT）」](#エージェント設定の配布構成ssot)** を参照。
エージェント別の読み込み経路表・薄い設定書のルール・スキルの正本とミラーの関係はすべてそこに集約している。

---

## エージェント実務ルール

- 原著作者のガイドラインの禁止事項（`_creations-ai/ai-dataset/policy.json` の `content_policy`）は、パイプラインの生成前の判定・プロンプト・Stage 4 の検査に使う（`src/utils/content_policy.py`）。「許可が必要」の項目は既定で禁止と同じに扱い、先輩が原著作者の許可を得たと明言した項目だけ `--permit`（MCP は `permits`）で外す。推測で外さない（[docs/usage-generation.md の 1-2](docs/usage-generation.md)）。
- プロンプト提案時は `_creations-ai/ai-dataset/manifest.jsonl` を使用し、`ai_training.allowed=true` のキャラクターレコードのみを列挙対象とする（`get_characters()`。`data/References/` 由来の参照資料レコード＝種族・地域・派閥・用語・社会は「キャラクターではない」として型で除外する。旧 `has_ai_hints` フィルタは AIHints 未収録の SemiPrimary / SelfSecondary を落とすため使わない）。生成可否は **manifest の `ai_training.{allowed, reason}` を「読むだけ」の軸判別 fail-closed ゲート**（`src/utils/dataset.py` の `generation_permitted` / `apply_generation_gate`）が担う。**権利軸**（`AI_Optout` / `DB_Hidden` / `Works_Hidden` / `isPrivate` 等）は拒否、**充填軸**（`AI_Unready` = 制作途中。例: `10-alt`）は画像/テキストでは警告のみ許可、ロールプレイは最厳格に拒否。判定の正典は上流 `_creations-ai/scripts/lib/policy.js` にあり src では再実装しない。ゲートは既定 ON（デバッグ用 kill スイッチ env `AI_OPTOUT_ENFORCE=0`）。※かつて記載していた `AI_Output` フラグは全 DB/manifest に実在せず、記述を実機構へ訂正済み（2026-07-19）。
- 新規の提案テキストや作業メモは `_ideas/` に集約する。
- API キーやシークレットはコードに直接埋め込まず `.env` を使用する。
- 仕様が曖昧な場合は、推測実装より先に関連ドキュメントへのリンクを示して確認する。
- 複数ファイルにまたがる新規作成・構成変更を行う場合は、**事前に計画を提示**してから実施する。
- コミット・push は `develop`（または `develop` から切った作業ブランチ）に対して行い、`master` への反映は必ず PR 経由とする（「Git ブランチ運用」参照）。
- `_tasks/` 内のタスクファイル・advisory ログ、および `_ideas/` 内の草案・作業メモで後続対応が不要になったものは、同階層の `.archive/` フォルダへ移動して棚卸しすること（センシティブな内容は `.private/` を使う）。`.gitignore` の `*.archive/` / `*.private/` パターンで git 管理外となる。判断基準: 最新ログで完了確認済み・後続タスクなし・他ファイルから直接参照されていない。

---

## 禁止事項

1. 反社会的・性的コンテンツの生成支援。
2. CC BY-NC 4.0 に反する商用利用の誘導。
3. キャラクター不変特徴の改変提案。
4. `_creations-ai/creations-db/` や `_creations-ai/ai-dataset/` への無断の直接編集。
5. 生成ミラー `.claude/skills/` の直接編集（正本は `.agents/skills/`。同期スクリプトで上書きされ変更が消える）。
6. 共通仕様を薄い設定書（`CODEX.md` / `CLAUDE.md` / `.github/copilot-instructions.md` / `CLAUDE.Cowork.md`）へ重複記述すること。

---

## 免責事項

本リポジトリで扱う生成画像・プロンプトは、百花繚乱研究所のガイドラインに従って利用すること。
商用利用および再配布には著作権者の許諾が必要。
