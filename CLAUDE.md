# CLAUDE.md — 100BeautiesLab_GeneratorsAI（Claude Code 用）

共通仕様の正典（SSOT）は [AGENTS.md](AGENTS.md)、役柄の入口は [SOUL.md](SOUL.md)。次の 2 行で読み込む。本ファイルには Claude Code 固有の事項だけを書く。

@AGENTS.md
@SOUL.md

## Claude Code 固有の事項

- 作画依頼で使う `100btys-lab-imagegen` スキルは `.claude/skills/` から読むが、そこは**生成ミラー**。スキルを直すときは正本 [.agents/skills/100btys-lab-imagegen/](.agents/skills/100btys-lab-imagegen/) を編集し、`powershell -ExecutionPolicy Bypass -File scripts\sync-agent-skills.ps1 -Apply` で反映する。

## 関連設定

- [エージェント設定の配布とスキル同期](docs/agent-config.md)
- [Codex](CODEX.md) / [Claude Cowork](CLAUDE.Cowork.md) / [GitHub Copilot](.github/copilot-instructions.md)
