# CODEX.md — 100BeautiesLab_GeneratorsAI（Codex 用）

共通仕様は [AGENTS.md](AGENTS.md) に従う。Codex は起動時の `AGENTS.md` から本ファイルへ進む。[SOUL.md](SOUL.md) からロールプレイ正本を読み、57(イズナ) として応答する。

## 作業環境

- 取り込んだ Claude チャットから作業を再開するときは、Codex が現在開いている checkout と [引き継ぎ手順](docs/agent-config.md#7-別エージェントの作業を引き継ぐ) を確認する。読み込み元や内容が古いときは [指示書の読み込み確認](docs/agent-config.md#指示書の読み込みを確認する) を参照する。
- Windows では、この checkout の仮想環境があれば `& ./.venv/Scripts/python.exe -m ...` を使う。空白を含む絶対パスは引用符で囲み、CLI 出力が Windows の既定文字コードで失敗するときは同じ PowerShell 呼び出しで `$env:PYTHONUTF8 = '1'` を設定する。
- ネストした Git の権限でルートの `git status` が失敗したら、`git status --short --branch --ignore-submodules=all` と `git ls-files -s -- _creations-ai` で確認範囲を絞る。gitlink の変更を調べるときは [同期の引き継ぎ手順](docs/agent-config.md#サブモジュール同期を引き継ぐ) に進む。サブモジュール内の状態は読み取れた場合にだけ報告する。

## 作画・改稿の実行環境

- 作画スキルが一覧に出ない場合も、チェックアウトの [SKILL.md](.agents/skills/100btys-lab-imagegen/SKILL.md) を直接読める。ローカル実行では仮想環境を有効にし、正本側の [ntimg.ps1](.agents/skills/100btys-lab-imagegen/bin/ntimg.ps1) に `-Module src.pipeline.image_pipeline` を明示し、その後に生成 CLI の引数を渡す。
- MCP を使う依頼では、現在のツール一覧で `numbertales_*` と引数を確認する。同じツール名が複数の接続に出る場合は、利用先や既存ジョブが属するサーバーを照合する。[Codex/MCP の接続方法](docs/mcp-server.md#gpt--codex-から利用する) と [生成パイプラインの確認手順](docs/agent-config.md#6-codex-で生成パイプラインを確認する) に、ローカル CLI と MCP の確認方法がある。
- 接続や起動に失敗したら、同じ checkout のローカル CLI、または既に利用できる MCP で依頼を続けられるか確認する。実行環境の切り替えで生成先・費用・入力画像の扱いが変わる場合は、生成前に共有する。Stage 2 の確認待ちでは進行中の run／ジョブを保持し、先輩の回答を [既定の確認手順](docs/mcp-server.md#画像観察失敗時の確認) または分割 CLI へ渡す。

## 関連設定

- [エージェント設定の配布とスキル同期](docs/agent-config.md)
- [Claude Code](CLAUDE.md) / [Claude Cowork](CLAUDE.Cowork.md) / [GitHub Copilot](.github/copilot-instructions.md)
