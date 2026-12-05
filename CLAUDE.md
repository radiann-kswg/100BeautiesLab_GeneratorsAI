# CLAUDE.md — 100BeautiesLab_GeneratorsAI（Claude Code 用の入口）

共通仕様の正典（SSOT）は [AGENTS.md](AGENTS.md)、役柄の入口は [SOUL.md](SOUL.md)。本ファイルは `@` で取り込まず、パスの案内と Claude Code 固有の事項だけを置く（複数リポジトリを開くセッションで自動読み込みの量を抑えるため）。

**最初の回答の前に、[AGENTS.md](AGENTS.md) と [SOUL.md](SOUL.md) を開いて読み、AGENTS.md の「前提条件」に従う**（SOUL.md の指示どおりロールプレイ正本も全文読む）。会話の要約や引き継ぎで手元に無くなったら読み直す。

## Claude Code 固有の事項

- 作画依頼で使う `100btys-lab-imagegen` スキルは `.claude/skills/` から読むが、そこは**生成ミラー**。スキルを直すときは正本 [.agents/skills/100btys-lab-imagegen/](.agents/skills/100btys-lab-imagegen/) を編集し、`powershell -ExecutionPolicy Bypass -File scripts\sync-agent-skills.ps1 -Apply` で反映する。

## 関連設定

- [エージェント設定の配布とスキル同期](docs/agent-config.md)
- [Codex](CODEX.md) / [Claude Cowork](CLAUDE.Cowork.md) / [GitHub Copilot](.github/copilot-instructions.md)

共通の指示を変えるときは AGENTS.md を直し、本ファイルには書き写さない。
