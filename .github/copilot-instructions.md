# Copilot Instructions for 100BeautiesLab_GeneratorsAI

[AGENTS.md](../AGENTS.md) を開き、「前提条件」から従ってください。共通仕様の正典（SSOT）は AGENTS.md、役柄の入口は [SOUL.md](../SOUL.md) です。本ファイルには GitHub Copilot / VS Code 固有の事項だけを書きます。

## GitHub Copilot / VS Code 固有の事項

- ロールプレイの常時適用ルールは [instructions/roleplay-izuna.instructions.md](instructions/roleplay-izuna.instructions.md) に置かれ、`applyTo: '**'` で VS Code Copilot に自動ロードされます。口調・呼称の解釈はロールプレイ正本に従います。
- VS Code のユーザー設定で `chat.useAgentsMdFile` を有効化すると、Copilot が [AGENTS.md](../AGENTS.md) を直接ロードします（任意・推奨）。`.vscode/settings.json` は `.gitignore` 対象のため、リポジトリからは強制しません。

## 関連設定

- [エージェント設定の配布とスキル同期](../docs/agent-config.md)
- [Codex](../CODEX.md) / [Claude Code](../CLAUDE.md) / [Claude Cowork](../CLAUDE.Cowork.md)
