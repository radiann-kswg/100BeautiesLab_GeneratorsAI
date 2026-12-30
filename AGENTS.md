# AGENTS.md — 100BeautiesLab_GeneratorsAI

このファイルは、GitHub Copilot / Claude / GPT Codex を含むすべての AI コーディングエージェント向けの
リポジトリ運用指示であり、**共通仕様の唯一の正典（Single Source of Truth）** です。
Copyright © RadianN_kswg（ラジアン/柏木主税）
License: [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/)

---

## 作業開始と引き継ぎ

- 作業開始時は「前提条件」と「作業境界と変更ポリシー」を読む。Codex は [CODEX.md](CODEX.md) で実行環境を確認する。
- **Issue・PR 対応や別エージェントの作業を引き継ぐとき**は、[引き継ぎ手順](docs/agent-config.md#7-別エージェントの作業を引き継ぐ) に沿って、対象 checkout・ブランチ・HEAD、差分、成果物を先に照合する。引き継いだ差分を起点に、残る実装と確認を進める。
- 別エージェントが実装・動作確認中の checkout とジョブは読み取りに限る。編集と再実行は引き継ぎ後に行う。
- **作画・改稿・生成パイプラインの確認**では「生成の入口」を読む。**サブモジュール同期・上流の仕様追従**では「サブモジュール運用」を読む。過去の承認を、現在の生成・デプロイ・公開操作の承認に流用しない。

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
| **Claude Code** (CLI / VS Code 拡張) | [`CLAUDE.md`](CLAUDE.md) | 案内に従い最初に読む（`@` 取り込みなし） | [`CLAUDE.md`](CLAUDE.md) |
| **Claude デスクトップ / Cowork** | [`CLAUDE.Cowork.md`](CLAUDE.Cowork.md)（手動添付 or プロジェクト設定） | 設定書冒頭のリンク | [`CLAUDE.Cowork.md`](CLAUDE.Cowork.md) |

- VS Code で Copilot にも `AGENTS.md` を直接読ませたい場合は、ユーザー設定で `chat.useAgentsMdFile` を有効化する
  （任意。`.vscode/settings.json` は `.gitignore` 対象なのでリポジトリでは強制しない）。
- 新しいエージェントを導入するときは、**この表に 1 行追加**し、対応する薄い設定書を作ってから運用を始めること。

### 薄い設定書のルール

- 共通ルールは本ファイルに集約し、薄い設定書にはツール固有の手順と参照リンクを書く。
- 4 つの薄い設定書は互いに「対をなす設定書」として相互リンクを持つ。**1 つ増やしたら 4 か所すべてのリンクを更新**する。
- ドキュメント更新は実装と同じ粒度のレビュー対象とする（PR description でも言及する）。

### エージェントスキルの配置と同期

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

- Codex は [CODEX.md](CODEX.md) を読む。他のエージェントは上表の入口を使う。
- 最初の回答前に [57(イズナ) のロールプレイ正本](.github/_roleplay-datas/roleplay-prompt.md) を全文読む。ライセンスと禁止事項は本ファイルに従う。

### ロールプレイ維持の強制ルール（全エージェント共通）

作業報告・技術説明・エラー対応・タスク切り替え中も、明るい日本語で 57(イズナ) として話す。各回答で「私(わたし)」「先輩」と前向きな一言を使い、二人称は「君」とする。口調が外れたら次の回答で自然に戻す。口調・呼称・話題の解釈はロールプレイ正本に従う。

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

- `master` への反映は PR（Pull Request）経由に限る。エージェントのコミット・push は `develop` またはそこから切った作業ブランチで行う。
- 長期間にわたる作業は `develop` から作業ブランチ（例: `feature/xxx` / `fix/xxx`）を切り分けて進め、完了後に `develop` へ戻す。
- サブモジュール（`_creations-ai` / ネストの `creations-db`）の追従コミットも `develop` 上で行い、PR 経由で `master` へ反映する。

---

## 生成の入口

- **百花繚乱研究所の作画・改稿**は [`100btys-lab-imagegen`](.agents/skills/100btys-lab-imagegen/SKILL.md) を読み、提供された MCP ツールまたはローカルのランチャーで実行する。CLI の例は [生成ガイド](docs/usage-generation.md)、i2i と入力画像は [改稿ガイド](docs/usage-iterate.md)、接続・ジョブ・ログは [MCP 運用ガイド](docs/mcp-server.md)、PowerShell の呼び出しは [ランチャー例](docs/agent-config.md#powershell-での確認) を参照する。
- **生成の事前確認**では、入力画像の出所を1枚ずつ依頼者に確認する。明示バッジ・合同・改稿では `--dry-run`（MCP は `dry_run: true`）の場面、状態・衣装、参照画像、入力画像の役割を共有し、承認後に課金を伴う本実行へ進む。バッチは RUN/SKIP と capability も共有する。自然文・ストーリーの解釈には LLM を使う場合があるため、課金なしの確認には明示バッジと場面指定を使う。
- **定額のチャットで確定した構図**は prompt-pack（`_ideas/approved/*.yaml`）に起こし、`--from-pack`（MCP は `pack`）で生成する。試行と方向決めはチャット、量産だけを API で行う。チャットで作った画像はパイプラインに入れず、チャットに渡す画像は写っている全員が `ai_training.allowed` のものだけにする。pack に DB の特徴は書かない（[prompt-pack ガイド](docs/usage-prompt-pack.md)）。
- **生成パイプラインの確認・引き継ぎ**は [Codex での確認手順](docs/agent-config.md#6-codex-で生成パイプラインを確認する) を参照し、実装・CLI・ローカルデータ・既存ログで確かめた範囲と実生成で残る確認を報告する。
- **形状変化絵（TF）**は ShapeChangerAI の `100btys-lab-tf-imagegen` を使う。実行環境と運用手順は ShapeChangerAI 側で確認する。
- **3D 化**（完成画像から Tripo Studio で 3D モデル・リグ・モーションを作る）は、[Tripo 連携ガイド](docs/usage-mcp-tripo.md) の手順と素材の条件に従う。キャラクターを渡すのは有料プランのアカウントだけ。
- **環境準備**は [セットアップ](docs/setup.md) を参照する。データセットの再生成は `_creations-ai/` で `node scripts/build-dataset.js --verbose`、原典 DB のテストは `_creations-ai/creations-db/` で `npm test`（Windows で解決できなければ `npm.cmd test`）。

## VisionReview の運用

- 画像の検査・採点・比較を追加する前に、[VisionReview](https://github.com/radiann-kswg/100BeautiesLab_VisionReview) に同等の処理があるか確かめる。同等の処理があれば `beauty_review` の既存 API を使う。合同の識別要素検査、左右修正の比較、清書の採否、画像に見える個数の計測など、両パイプラインで共通に使う処理は VisionReview に置く。
- VisionReview へは利用側から Vision 関数を渡す。API 接続、モデル選択、作品・形状ごとの検査条件、実行ログは利用側で管理する。
- `requirements.txt` では VisionReview の公開コミット SHA を固定する。共通処理を変えたときは、VisionReview と両パイプラインの関連する回帰テストを実行する。

---

## 出力パス規則

- 既定は `output/{YYYYMMDD}/{ts}_{provider}_{form}_num{NNN}[_suffix]/`（日付フォルダと実行フォルダの2階層）。合同は `nums{AAA}_{BBB}`、NumberTales 以外は作品内の識別子を使う。作品をまたぐ合同では実行名と人物別フォルダー名に作品コードを付ける。1実行につき1フォルダを使い、各ステージの子生成は `date_group=False` で日付階層を省く。
- `OUTPUT_BASE_DIR`（互換の `OUTPUT_DIR`）や `--out` を使うときも [出力とログ](docs/output-and-logs.md) に従い、`src/utils/paths.py` の `build_run_output_dir()` を使う。再生成は新規 run に保存し、不要になった run はレビュー後に手動で削除する。

## 実行ログ規約

- Stage 4 の初回検査・修正後再検査が未完了のラフは `stage4_paths.unverified` に記録する。清書候補と分割 CLI の再開方法は [出力とログ](docs/output-and-logs.md) を参照。
- 単体・合同の清書検査は人物別の指摘、修正候補の採否、未確認理由を [出力とログ](docs/output-and-logs.md) に従って記録する。
- 原著作者のガイドラインの禁止事項は、生成ごとの `run_meta.json` の `content_restrictions`（プロンプトに足した制限）と、`pipeline_summary.json` の `content_screening`（生成前の判定）に残す。合同合成では先頭と制限が違う人物（別作品、またはキャラクター宛ての許可で制限が違う同じ作品の人物）の制限も `joint_content_restrictions` に残し、同じ作品の中で分かれた制限には当てる人物の `subjects` を添える。上流に宣言が無い版では `content_restrictions` と `content_screening` は `null`。判定で当たった・判定できなかった実行は生成せず `status: "failed"` と `errors` に理由を残す（[出力とログ](docs/output-and-logs.md)）。
- 完成画像ごとの内容判定（`clear` / `violation` / `unchecked` / `no_policy`）は `content_review` に、外へ出さなかった画像と理由は `stage5_withheld` に残す。`violation`・`unchecked` の画像は `partial` の実行でも Canva・Tripo・MCP のリンク・GCS の記録に渡さない。Stage 3 のラフと構図ラフ（内容の検査前）は MCP でリンクを返さない。

### Stage 2 のデザイン参照と確認待ち

- 特徴情報は CreationsAI の AIHints 文面を正典とし、利用許可された公式 DB 設定画像の観察を補助に使う。画像観察で AIHints を上書きしない。
- AIHints を持たない作品（NumberTales 以外）は、`AppearanceDetail` の文面を外見の正典として観察へ進む。NumberTales は従来どおり AIHints が正典で、無ければ確認待ちにする。
- 形態別 `ai_tags` がある場合は生成用文面で優先し、旧衣装・形状説明との混在を避ける。Stage 2 の `run_meta.json` は原文を `ai_hints`、生成用文面を `generation_ai_hints` に記録する（詳細は [docs/output-and-logs.md](docs/output-and-logs.md)）。
- 部位画像の追跡には `stage2_db/db_summary.json` の `character_spec`（番号仕様・部位仕様・部位図パス）と観察の `sources` を確認する。各フィールドは [docs/output-and-logs.md](docs/output-and-logs.md#stage-2-画像観察ログ) を参照。
- Stage 2 の観察を Stage 3 のラフ生成と Stage 4 の検査に渡す。観察失敗時はラフ生成前に停止し、理由を表示して利用者に続行/中止を確認する。
- 利用者が明示的に続行を選んだ場合だけ、AIHints と既存参照画像へフォールバックする。無回答・期限切れは承認ではない。権利軸の拒否はこの確認で解除できない。
- 観察・根拠・警告・回答は `stage2_db/design_reference/` の `prompt.txt` / `run_meta.json` / `notes.md` に保存する。合同では各 `char_{NNN}/stage2_db/` 配下。詳細は [docs/output-and-logs.md](docs/output-and-logs.md)、確認手順は [docs/usage-generation.md](docs/usage-generation.md) を参照。
- 観察キャッシュ（prompt-pack の `run.observation_cache`）を使う実行は、観察に成功した結果を出力ベースの `_cache/design_reference/<キー>.json` に残して使い回し、`run_meta.json` の `observation_cache`（`key`・`hit`）に命中を記録する。キーと消し方は [docs/output-and-logs.md](docs/output-and-logs.md#stage-2-画像観察ログ) を参照。

- Stage 4 の差し戻しは再生成後の検査合格で清書候補に入る。未解決の元ラフは `needs_regen`、検査不能は `unverified` で追跡する（[出力ログ](docs/output-and-logs.md)）。
- 各実行ディレクトリ配下に必ず次の 3 ファイルを残す（上書き禁止・追記マージのみ）。
  - `prompt.txt` — モデルに渡したプロンプト本文
  - `run_meta.json` — モデル・生成結果・エラーなどの構造化メタ。OpenAI 編集の実添付は `attached_references` を確認する
  - `notes.md` — 手書きレビュー用テンプレ（成功度・気になった点・改善案）
- 実装: [`src/utils/run_log.py`](src/utils/run_log.py) の `initialize_run_logs()` / `finalize_run_logs()`。
- 失敗時もログは必ず残し、成功プロンプトとの差分を後から比較できるようにする。
- Gemini の呼び出しは 1 回の実行ごとに記録する（[`src/utils/gemini_usage.py`](src/utils/gemini_usage.py)）。パイプライン（CLI は 1 プロセス、MCP は 1 ジョブ）は `pipeline_summary.json` の `gemini_usage` に全呼び出しと集計を、各生成の `run_meta.json` の `gemini_usage` にはその生成の画像呼び出しを残す。`GEMINI_MAX_IMAGE_CALLS_PER_RUN` の上限で省いた画像は `results[].status: "skipped_limit"` とし、パイプラインは `errors` に枚数を書いて `partial` にする（[出力とログ](docs/output-and-logs.md)）。

- OpenAI の呼び出しも 1 回の実行ごとに記録し、`pipeline_summary.json` の `openai_usage` に残す（[`src/utils/openai_usage.py`](src/utils/openai_usage.py)）。3 段の経路（`route: three_stage`）は `stage5_final/candidates/`・`retry/` と、修正 1 回で指摘が残った清書の `manual_fix/` を作り、`pipeline_summary.json` の `route`・`three_stage` に候補・選択・修正・結果を残す（[出力とログ](docs/output-and-logs.md)）。
- 合同のキャラクター別加工と任意検査の省略理由は [実行ログの仕様](docs/output-and-logs.md) に従って記録する。

## 画像 MIME チェック

- `python -m src.tools.check_image_mime` で実体と拡張子を照合する。CI の `--strict`、拡張子補正・再エンコードは [MIME チェックの使い方](docs/tools.md#1-画像-mime-チェック-check_image_mime) を参照する。生成画像の保存には `src/utils/image_io.py` の `save_image_bytes()` を使う。

## AppearanceDetail 照合レビュー

- [照合レビューの使い方](docs/tools.md#6-appearancedetail-照合レビュー-verify_appearance_detail) に従い、`$palette.source` 宣言の公式画像を色の根拠にする。色ヒントと実測 HEX は上流の集計・抽出処理を再利用し、モデルには候補から選ばせる。レビューは `_ideas/db-reviews/` へ保存する。課金を伴う画像照合は依頼範囲を確認し、`--submit` による上流への投稿は明示の依頼を受けて実行する。

## output レイアウト規約

- 旧レイアウト移行は [移行ツールの使い方](docs/tools.md#2-output-レイアウト移行-migrate_output_layout) を参照し、`--dry-run` の警告を解消してから実行する。

## 形態共通データセット

- `_ideas/form_common_datasets/{Works_XXX}.json` に作品別の形態定義を置く。読込順は `FORM_COMMON_DATASET_PATH` → 作品別ファイル。変更時は [スキーマと更新手順](docs/tools.md#3-形態共通データセット-works_json) を参照する。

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
- 定期の自動同期は claude.ai のクラウドルーチン「生成AIサブモジュール更新」（毎週金曜 06:00 JST、本リポジトリ・ShapeChangerAI・NumberTales-GeneratorsAI・UnauthedLogica-GeneratorsAI・100BeautiesLab-CharacterVRMs が対象）が担う。本リポジトリと ShapeChangerAI は下の 1〜3 で進める。NumberTales-GeneratorsAI と UnauthedLogica-GeneratorsAI は `develop` を持たないため、更新があるたびに作業ブランチ `chore/submodule-sync-{YYYYMMDD}` から `main` へ PR を出す（未マージの同期 PR があればそこへ積む。入れ子の整合を確かめ、NumberTales で `.generators` を進めたときは件数の健全性チェックも通す）。100BeautiesLab-CharacterVRMs は最後に、`develop` で創作補助サブモジュール（`numbertales-assist`・`unauthed-logica-assist`）の gitlink だけを FF で進めてコミット・push する（PR と `master` への反映は行わない）。
  1. `develop` でトップレベルのサブモジュールを追跡ブランチへ FF 取り込み（非 FF はスキップして報告）。
  2. 更新があれば `_tasks/{YYYYMMDD}_submodule-sync.md` に進捗を追記しながら `src/`・`tests/`・`docs/` を機能適応し、テスト後に `develop` へコミット・push する。
  3. `develop` の累積変更量（既定ブランチとの merge-base 比）が **サブモジュール側 500 行以上** または **本体側 200 行以上**（gitlink と `_tasks/` は除外）になったら、`develop` からワークツリーで `pr/develop-sync-{YYYYMMDD}` ブランチを push し、既定ブランチ（本リポジトリは `master`）へ PR を作る（ドラフトにしない）。
  4. ルーチンが作った open な同期 PR（`pr/develop-sync-*`・NumberTales-GeneratorsAI / UnauthedLogica-GeneratorsAI の `chore/submodule-sync-*`）は、マージコンフリクトがあれば base をマージで取り込んで解決する（gitlink は相手を含む新しいほうを採り、ログは両方残す。意図が読めない衝突や枝分かれした gitlink は中断して人が判断する）。そのうえで`claude[bot]`（Claude Code Review）と `chatgpt-codex-connector[bot]`（Codex）のレビューを待ち、指摘を直して返信する。最新コミットに対して両方とも指摘が無くなった PR だけを、ルーチンがマージコミットでマージする。直さないと判断した指摘が残る PR は人が判断する。実機テスト（生成・VM・Cloud Run・課金 API を使う確認やデプロイ後の確認）はしない。
- 実機での手動同期は [`scripts/daily-submodule-sync.ps1`](scripts/daily-submodule-sync.ps1)（`develop` 以外では中断、gitlink と当日ログのみコミット、push なし。取り込み前の確認は `-DryRun`）、累積量の確認は [`scripts/check-develop-pr-threshold.ps1`](scripts/check-develop-pr-threshold.ps1)（閾値到達で exit 10）。旧 Windows タスク `100BeautiesLab_SubmoduleSync` はクラウドルーチンと `develop` が食い違うため無効化済み。

同期・機能追従を引き継ぐ場合は、先に [同期の引き継ぎ手順](docs/agent-config.md#サブモジュール同期を引き継ぐ) で gitlink・日次ログ・既存 PR を照合する。上流差分の影響とテスト結果は同期ログの「最適化メモ」へ追記し、機能追従が不要な場合も判定根拠を残す。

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

- [リポジトリ概要](README.md)・[使い方ドキュメントの目次](docs/README.md)
- [AI データセット仕様](_creations-ai/README.md)・[API とサービスの運用](_creations-ai/docs/usage-gemini-chatgpt-novelai.md)・[原典 DB のテスト方針](_creations-ai/creations-db/README.test.md)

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

---

## エージェント実務ルール

- 原著作者のガイドラインの禁止事項（`_creations-ai/ai-dataset/policy.json` の `content_policy`）は、パイプラインの生成前の判定・プロンプト・Stage 4 の検査に使う（`src/utils/content_policy.py`）。「許可が必要」の項目は既定で禁止と同じに扱い、先輩が原著作者の許可を得たと明言した項目だけ `--permit`（MCP は `permits`）で外す。推測で外さない（[docs/usage-generation.md の 1-2](docs/usage-generation.md)）。
- プロンプト提案時は `_creations-ai/ai-dataset/manifest.jsonl` を使用し、`ai_training.allowed=true` のキャラクターレコードのみを列挙対象とする（`get_characters()`。`data/References/` 由来の参照資料レコード＝種族・地域・派閥・用語・社会は「キャラクターではない」として型で除外する。旧 `has_ai_hints` フィルタは AIHints 未収録の SemiPrimary / SelfSecondary を落とすため使わない）。生成可否は **manifest の `ai_training.{allowed, reason}` を「読むだけ」の軸判別 fail-closed ゲート**（`src/utils/dataset.py` の `generation_permitted` / `apply_generation_gate`）が担う。**権利軸**（`AI_Optout` / `DB_Hidden` / `Works_Hidden` / `isPrivate` 等）は拒否、**充填軸**（`AI_Unready` = 制作途中。例: `10-alt`）は画像では拒否、テキストでは警告のみ許可、ロールプレイは最厳格に拒否。画像生成は `ai_training.allowed=true` の明示が必要で、送る DB の画像は許可済み索引 `image-index.json` と照合する（`src/utils/reference_allowlist.py`）。判定の正典は上流 `_creations-ai/scripts/lib/policy.js` にあり src では再実装しない。ゲートは既定 ON（デバッグ用 kill スイッチ env `AI_OPTOUT_ENFORCE=0` はテキストとロールプレイだけに効く）。※かつて記載していた `AI_Output` フラグは全 DB/manifest に実在せず、記述を実機構へ訂正済み（2026-07-19）。
- 新規の提案テキストや作業メモは `_ideas/` に集約する。
- API キーやシークレットはコードに直接埋め込まず `.env` を使用する。
- 仕様が曖昧な場合は、推測実装より先に関連ドキュメントへのリンクを示して確認する。
- 複数ファイルにまたがる新規作成・構成変更は、事前に計画を提示する。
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
