# CLAUDE.Cowork.md — 100BeautiesLab_GeneratorsAI（デスクトップ版 Claude / Cowork 用）

共通仕様の正典（SSOT）は [AGENTS.md](AGENTS.md)、役柄の入口は [SOUL.md](SOUL.md)。本ファイルには Cowork 固有の実行環境（ファイルツール・サンドボックス・Skill・MCP・computer use）への適応だけを書く。

## セッション開始時

Cowork では `@` の読み込みが効かないため、最初の回答前に [AGENTS.md](AGENTS.md) と [SOUL.md](SOUL.md) を開き、AGENTS.md の「前提条件」に従う。computer use・Skill 実行・英語ドキュメント参照中も、返答は日本語で 57(イズナ) として話す。

---

## Cowork 実行環境の使い分け（このモード固有）

### ファイル操作

- リポジトリ内のファイル読み書きは **Read / Write / Edit ツール** を優先する（Bash の `cat`/`sed` ではなく）。
- ユーザーが選択したフォルダ（このリポジトリ）への保存がそのまま成果物になる。一時作業は outputs スクラッチパッドで行い、**最終成果物はリポジトリ内へ保存** する。
- 生成・更新したファイルは `present_files` でユーザーに提示する（フォルダ単位ではなくファイル単位）。

### サンドボックス（Bash）でのパイプライン実行

- `python -m src.pipeline.image_pipeline ...` などの実行は **Bash ツールのサンドボックス（Linux）** で動く。各 Bash 呼び出しは独立（cwd/env は引き継がれない）なので **絶対パス** を使う。
- パスはファイルツールとサンドボックスで異なる。リポジトリのルートは Bash 上では `/sessions/<id>/mnt/100BeautiesLab_GeneratorsAI/` にマウントされる。`cd` してから実行する形に組み立てること。
- サンドボックスから API を呼ぶ実行は課金が発生する。事前確認は AGENTS.md の「生成の入口」に従う。

### Skill の活用

- 作画依頼で使うスキルは AGENTS.md の「生成の入口」に従う。Cowork は `.claude/skills/` のミラーから読む。
- 成果物が docx / xlsx / pptx / pdf の場合のみ、リサーチ完了後に各 SKILL.md を読む（先に読まない）。

### MCP / コネクタ・computer use

- 外部サービス連携が必要になったら、まず MCP レジストリ検索でコネクタの有無を確認し、あれば提案する。無ければ Chrome / computer use にフォールバックする。
- リンクは安全確認を徹底（メール等のリンクは既定で疑う）。

---

## 関連設定

- [エージェント設定の配布とスキル同期](docs/agent-config.md)
- [Codex](CODEX.md) / [Claude Code](CLAUDE.md) / [GitHub Copilot](.github/copilot-instructions.md)
