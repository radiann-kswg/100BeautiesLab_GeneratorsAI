# エージェント設定の配布とスキル同期

このリポジトリは **GitHub Copilot / Claude / GPT Codex** の 3 系統・4 モードの AI エージェントで運用しています。
どのエージェントから作業しても**同じルールが適用される**ように、設定を SSOT（Single Source of Truth）で管理しています。

> ルール本体の正典は [`AGENTS.md`](../AGENTS.md)。このドキュメントは**その配布の仕組み**を説明します。

---

## 1. 全体像

```
                        ┌──────────────────────────────┐
                        │        AGENTS.md             │  ← 共通仕様の唯一の正典 (SSOT)
                        │  概要 / 境界 / Git / コマンド │
                        │  出力規則 / 禁止事項 …       │
                        └──────────────┬───────────────┘
                                       │ 参照（重複させない）
        ┌──────────────┬───────────────┼───────────────┬──────────────┐
        │              │               │               │              │
   ┌────▼────┐   ┌─────▼──────────┐  ┌─▼──────────┐  ┌─▼────────────┐
   │CODEX.md │   │copilot-        │  │CLAUDE.md   │  │CLAUDE.       │
   │         │   │instructions.md │  │            │  │Cowork.md     │
   │GPT Codex│   │Copilot / VSCode│  │Claude Code │  │Cowork        │
   └─────────┘   └────────────────┘  └────────────┘  └──────────────┘
        薄い設定書（ツール固有の事項だけを書く）
```

### 読み込み経路

| エージェント | 自動ロードされる入口 | AGENTS.md への到達 |
|---|---|---|
| **GPT Codex** | `AGENTS.md`（ネイティブ読込） | **直接**。AGENTS.md の「前提条件」冒頭で [`CODEX.md`](../CODEX.md) の読込を指示 |
| **GitHub Copilot** (VS Code) | [`.github/copilot-instructions.md`](../.github/copilot-instructions.md)<br>＋ [`.github/instructions/roleplay-izuna.instructions.md`](../.github/instructions/roleplay-izuna.instructions.md) (`applyTo: '**'`) | 設定書冒頭のリンク |
| **Claude Code** | [`CLAUDE.md`](../CLAUDE.md) | CLAUDE.md の案内に従い、最初の回答の前に `AGENTS.md` と `SOUL.md` を開いて読む（`@` 取り込みは使わない。複数リポジトリのセッションで自動読み込みの量を抑えるため） |
| **Claude デスクトップ / Cowork** | [`CLAUDE.Cowork.md`](../CLAUDE.Cowork.md) | 設定書冒頭のリンク |

Codex だけ矢印が逆（AGENTS.md → 薄い設定書）である点に注意してください。
Codex は `AGENTS.md` をネイティブに読むため、そこを起点に固有設定へ降りる形になります。

> **Copilot に AGENTS.md を直接読ませたい場合**は、VS Code のユーザー設定で `chat.useAgentsMdFile` を有効化します（任意）。
> `.vscode/settings.json` は `.gitignore` 対象のため、リポジトリからは強制していません。

---

## 2. どこに何を書くか

| 書きたい内容 | 書く場所 |
|---|---|
| プロジェクト概要・編集境界・Git 運用・実行コマンド・出力規則・ログ規約・禁止事項 | **`AGENTS.md` のみ** |
| ロールプレイの口調・呼称・禁止事項 | [`.github/_roleplay-datas/roleplay-prompt.md`](../.github/_roleplay-datas/roleplay-prompt.md)（ロールプレイの正本。入口は [`SOUL.md`](../SOUL.md)。薄い設定書には口調や呼称を書き写さない） |
| 承認モード・サンドボックス・ネットワーク制約 | 各ツールの薄い設定書 |
| ファイル操作ツールの使い分け、CLI の癖 | 各ツールの薄い設定書 |
| 使い方・コマンド例・仕様の詳細 | `docs/*.md` |

**共通仕様を薄い設定書へ重複させないこと。** 重複は必ず乖離を生み、エージェントごとに挙動が変わります。
薄い設定書を書いていて「これは他のツールでも同じだな」と思ったら、その内容は `AGENTS.md` へ巻き取ってください。

### エージェントを追加するとき

1. `AGENTS.md` の「エージェント設定の配布構成（SSOT）」の読み込み経路表に 1 行追加する
2. 薄い設定書を新設する（既存 4 つをテンプレにする。冒頭で `AGENTS.md` と `SOUL.md` へ案内する）
3. 既存の薄い設定書すべての「対をなす薄い設定書」リンクへ追記する（**漏れやすいので全部確認**）
4. このドキュメントの表を更新する

---

## 3. スキルの正本とミラー

作画支援スキル `100btys-lab-imagegen` も同じ思想で配置しています。
設定書が「中立な `AGENTS.md` が正典 / ツール別ファイルは薄い設定書」なのと対称に、
スキルも「中立な `.agents/` が正本 / ツール別ディレクトリはミラー」です。

| パス | 位置づけ | 読むエージェント |
|---|---|---|
| [`.agents/skills/100btys-lab-imagegen/`](../.agents/skills/100btys-lab-imagegen/) | **正本（実体）。編集はここ** | GPT Codex（プロジェクトスキル） |
| `.claude/skills/100btys-lab-imagegen/` | **生成ミラー。直接編集しない** | Claude Code / Cowork |
| `~/.claude/skills/100btys-lab-imagegen` | ジャンクション | Claude パーソナルスキル |

### 同期コマンド

```powershell
# 差分チェック（差分ありなら exit 1。作業前・コミット前の確認用）
powershell -ExecutionPolicy Bypass -File scripts\sync-agent-skills.ps1 -Check

# 正本 -> ミラーへ反映
powershell -ExecutionPolicy Bypass -File scripts\sync-agent-skills.ps1 -Apply
```

- 引数なしで実行した場合は `-Check` 扱い（安全側）。
- 処理対象は**正本に存在するスキルのみ**。ミラー側にしか無いスキルは削除せず警告します。
- `repo_path.txt`（環境固有）と `*.skill`（配布パッケージ）は同期対象外・`.gitignore` 済み。
- 実装: [`scripts/sync-agent-skills.ps1`](../scripts/sync-agent-skills.ps1)

### インストール（パーソナルスキル化）

```powershell
cd .agents\skills\100btys-lab-imagegen
./install-personal-skill.ps1
```

正本の確定 → `repo_path.txt` 生成 → ミラー同期 → `~/.claude/skills/` へジャンクション、までを一括で行います。
Codex はリポジトリ内 `.agents/skills/` を直接読むため追加操作は不要です
（別途パーソナル化したい場合のみ `-LinkCodexPersonal` を付ける。参照先は実機の Codex 版を確認すること）。

### スキル名変更時の移行（旧 `numbertales-imagegen` を使っていた場合）

旧名でインストール済みのパーソナルスキルは旧ディレクトリを参照し続けるため、
`git pull` とミラー同期だけでは新しい `SKILL.md` を読み込めません。新名の正本からインストーラを再実行してください。
Codex のパーソナルリンクも利用していた場合は `-LinkCodexPersonal` を付けます。
Codex のスキル置き場を既定以外にしている場合は `-CodexPersonalDir` も指定してください。

```powershell
cd .agents\skills\100btys-lab-imagegen
./install-personal-skill.ps1

# Codex のパーソナルリンクも作成していた場合
./install-personal-skill.ps1 -LinkCodexPersonal
# Codex の置き場が既定と異なる場合
./install-personal-skill.ps1 -LinkCodexPersonal -CodexPersonalDir "$HOME\.codex\skills"
```

新名のスキルが設定画面やスキル一覧で読み込まれることを確認してから、旧名のジャンクションだけを削除します。
削除前に `Get-Item` で `LinkType` と `Target` がジャンクションおよび旧ディレクトリであることを確認し、
`rmdir` でリンク自体を外してください。Codex のリンクを作成していた場合も、その旧リンクを同様に確認して削除します。

```powershell
$oldLink = "$HOME\.claude\skills\numbertales-imagegen"
Get-Item $oldLink | Format-List FullName, LinkType, Target
cmd /c rmdir $oldLink

# Codex の既定の置き場に旧リンクがある場合
$oldLink = "$HOME\.codex\skills\numbertales-imagegen"
Get-Item $oldLink | Format-List FullName, LinkType, Target
cmd /c rmdir $oldLink
```

### スキルを書くときの注意

- **ツール中立に書くこと。** 「実機 Claude Code」「実機 Codex」のような特定ツール名の断定を避け、
  「実機（Windows / ローカル CLI エージェント）」のように書きます。同じファイルが両方へ配られるためです。
- 共通仕様（ロールプレイ・出力規則・禁止事項）はスキルに重複させず `AGENTS.md` を参照させます。
- 変更後は `-Check` が exit 0 になる状態でコミットしてください。

---

## 4. PowerShell スクリプトの文字コード

このリポジトリの `.ps1` は **UTF-8 (BOM あり)** で保存します。

Windows PowerShell 5.1 は BOM の無いファイルを ANSI（日本語環境では CP932）として読むため、
BOM 無し UTF-8 で日本語コメント・文字列を書くと文字化けし、**構文エラーで起動すらしません**。
新規スクリプトを追加したら、次で確認してください。

```powershell
# 先頭 3 バイトが EF BB BF なら OK
Get-Content scripts\sync-agent-skills.ps1 -Encoding Byte -TotalCount 3
```

---

## 5. チェックリスト（設定を触ったとき）

- [ ] 共通仕様は `AGENTS.md`、環境固有の手順は薄い設定書、詳細例は関連ガイドに置いたか
- [ ] 薄い設定書 4 種の相互リンクに漏れがないか
- [ ] スキルを触ったなら `scripts\sync-agent-skills.ps1 -Check` が exit 0 か
- [ ] 新しい `.ps1` は UTF-8 BOM 付きか
- [ ] 新しい `docs/*.md` を追加したなら [`docs/README.md`](README.md) の目次に追記したか
- [ ] `AGENTS.md` のバイト数と、作業開始時に読むリンクの到達性を確認したか

---

### 指示書の読み込みを確認する

Codex のプロジェクト指示の標準上限は `project_doc_max_bytes = 32768`。ルートの `AGENTS.md` をこの範囲に収め、よく使う入口を冒頭に置く。長いコマンド例や出力形式は既存のガイドで管理する。[Codex の指示書仕様](https://learn.chatgpt.com/docs/agent-configuration/agents-md)

PowerShell では `(Get-Item -LiteralPath 'AGENTS.md').Length` で実ファイルのバイト数を確認できる。Codex は起動時に指示を読み込むため、編集後は対象 checkout で新しいセッションを開く。想定した指示が出ない場合は作業ディレクトリ、`AGENTS.override.md` の有無、適用される読込上限を確認する。設定値の変更がなくても、必要なファイルは直接読める。

---

## 6. Codex で生成パイプラインを確認する

**ローカル CLI** では、現在の checkout の [作画スキル正本](../.agents/skills/100btys-lab-imagegen/SKILL.md) と仮想環境を使う。スキルが一覧に出ないときはファイルを直接読む。

**MCP** では、現在のクライアントに提供されている `numbertales_*` のツール定義を確認する。既存の実行先は、対象を特定してから `numbertales_list_runs` または該当 run の `numbertales_get_run_logs` で読み取れる。接続設定と確認待ちへの回答は [MCP 運用ガイド](mcp-server.md#gpt--codex-から利用する) を参照する。

**確認待ち**はローカルと MCP で入口が異なる。非対話のローカル実行では分割 CLI の `stage2 --run-dir <同じrun> --reference-decision continue|cancel` を使う。合同は警告対象の `--badge` も渡す。MCP は同じジョブの `job_id` と `request_id` を引き継ぐ。いずれも回答と続行条件は [AGENTS.md の Stage 2 規則](../AGENTS.md#stage-2-のデザイン参照と確認待ち) に従う。

### 実装と実行入口

| 確認対象 | 参照先 |
|---|---|
| 作画の依頼解釈・実行手順 | [SKILL.md](../.agents/skills/100btys-lab-imagegen/SKILL.md)、[REFERENCE.md](../.agents/skills/100btys-lab-imagegen/REFERENCE.md) |
| Stage 1〜5 の呼び出しと CLI | [image_pipeline.py](../src/pipeline/image_pipeline.py) |
| ステージ分割実行 | [stage_cli.py](../src/pipeline/stage_cli.py) |
| キャラクター選定・生成可否 | [dataset.py](../src/utils/dataset.py) |
| 実行結果の読み方 | [output-and-logs.md](output-and-logs.md) |

### PowerShell での確認

以下はリポジトリルートで実行する。最初に Python が起動することを確認する。
`.venv` が無い場合は [setup.md](setup.md) の環境準備を行う。
起動拒否の場合はサンドボックスの権限を確認し、利用可能な承認機構で再確認する。

```powershell
$env:PYTHONUTF8 = '1' # Windows の cp932 で CLI の記号出力が失敗するのを防ぐ
& ./.venv/Scripts/python.exe --version

# 正本と Claude 用ミラーの一致（変更なし）
powershell -ExecutionPolicy Bypass -File scripts/sync-agent-skills.ps1 -Check

# CLI のロードとフラグ確認（生成なし）
& ./.venv/Scripts/python.exe -m src.pipeline.image_pipeline --help
& ./.venv/Scripts/python.exe -m src.pipeline.stage_cli stage2 --help

# パイプラインの計画（明示バッジと場面を使い、画像を生成しない）
& ./.venv/Scripts/python.exe -m src.pipeline.image_pipeline --badge 57 --form corefolder --scene '図書館で本を読む' --skip-canva --dry-run

# 単体プロバイダの生成対象・形態の確認（生成 API 未実行）
& ./.venv/Scripts/python.exe -m src.batch_generate --nums 57 --forms both --provider both --dry-run
```

バッチの dry-run では RUN/SKIP と各プロバイダ・形態の選定を確認できる。パイプラインの dry-run ではプロンプトの土台、状態・衣装、参照画像、内容制限を確認できる。`find_character()` はローカルデータが不足すると DB API へフォールバックする。オフライン検証では manifest の対象レコードを先に確認し、検証プロセスだけ `PYTHON_DOTENV_DISABLED=1` として継承済みの API 認証・DB API 設定を外す。`--help` は CLI のロード、dry-run は計画までを確認する。実行先の認証、接続、画像品質は別途確認する。

ランチャーを利用する場合は仮想環境を有効化し、スキル配下の実体を指定する。
スキル内の `./bin/ntimg.ps1` はスキルディレクトリ基準のパス。PowerShell では `-Module` を明示してから Python CLI の引数を渡す。省略すると先頭の `--help` や `--badge` がモジュール名として束縛される。

```powershell
$env:PYTHONUTF8 = '1'
. ./.venv/Scripts/Activate.ps1
& ./.agents/skills/100btys-lab-imagegen/bin/ntimg.ps1 -Module src.pipeline.image_pipeline --help
```

既存の生成結果を確認するときは、対象 run の `pipeline_summary.json`、`run_meta.json`、`prompt.txt`、
`notes.md` を [出力仕様](output-and-logs.md) に沿って読み、画像は実際に開いて確認する。
最終報告には、確認した run と成功・失敗ステージ、未実施の確認を明記する。

---

## 7. 別エージェントの作業を引き継ぐ

1. 対象 checkout のパス・ブランチ・HEAD を照合する。候補が複数あれば `git worktree list` を参照する。`git --no-optional-locks status --short --branch --ignore-submodules=all` で親リポジトリの状態を読み、ステージ済み・未ステージの差分と、対象に関係する未追跡ファイルを確認する。サブモジュールは下の同期手順で確認する。
2. Issue・PR があれば、対応範囲と完了条件を差分・コミット・CI 結果と照合する。`_tasks/` の作業ログと `_ideas/` の引き継ぎメモで済んだ作業を確認し、判断理由が不足する場合は対象の Claude Code／Cowork の履歴を参照する。生成では同じ run の成果物を、クラウドや MCP では接続先・ジョブ ID・run を照合する。
3. [AGENTS.md の作業開始と引き継ぎ](../AGENTS.md#作業開始と引き継ぎ) に従って残る修正と必要な文書更新を行う。引き継いだ差分に対応する回帰テストから始め、影響範囲に応じて `python -m pytest tests -q` で確認する。CLI や生成計画の確認は [セクション 6](#6-codex-で生成パイプラインを確認する) を参照する。
4. 対象のコミットと変更ファイル、実行コマンド・結果、残作業を記録する。既存ログや CI に記録された結果、今回のローカルテスト、サービス実機の確認にはそれぞれ根拠を添える。次の担当がいる場合は Issue・PR、作業ログ、run など再開に必要な参照先を残す。

### サブモジュール同期を引き継ぐ

まず `.gitmodules` の追跡先、親が固定した gitlink、`_creations-ai` が固定した原典 DB の gitlink を照合する。読み取れる範囲で、ローカル HEAD、追跡 ref、対象コミットの FF 可否、既存の日次ログと同期 PR を確認する。次のコマンドは親リポジトリの参照と index を確認する。

```powershell
git status --short --branch --ignore-submodules=all
git rev-parse --short HEAD
git ls-files -s -- _creations-ai
git diff --raw --ignore-submodules=dirty HEAD -- _creations-ai
$pinnedCreationsAi = git rev-parse HEAD:_creations-ai
git -C _creations-ai ls-tree $pinnedCreationsAi -- creations-db
```

最初の `status` の表示範囲は親リポジトリ。最後の `ls-tree` は親が固定した CreationsAI コミットから原典 DB の gitlink を読む。ネストした Git を読めない場合は、`_creations-ai/ai-dataset/build-info.json` の記録と実際に読めたデータを示し、内部の HEAD・FF 可否は未確認とする。上流変更を取り込む場合は [AGENTS.md の同期運用](../AGENTS.md#サブモジュール運用) を参照する。manifest の件数・許諾・フィールド型、参照画像の同定、既存プロンプトを比較し、実際に影響する箇所だけをテスト付きで追従する。追従不要の裏付けも日次ログへ残す。

[2026-11-30 の Claude 作業の振り返り](../_ideas/20261130_claude-work-handoff.md) に、同期・作画・MCP 運用の実例と当時の確認結果をまとめている。

---

## 関連ドキュメント

- 共通仕様の正典: [`AGENTS.md`](../AGENTS.md)
- ロールプレイ正本: [`.github/_roleplay-datas/roleplay-prompt.md`](../.github/_roleplay-datas/roleplay-prompt.md)
- `.agents/` の説明: [`.agents/README.md`](../.agents/README.md)
- 環境準備: [`setup.md`](setup.md)
