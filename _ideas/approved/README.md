# _ideas/approved — 確定済みの構図（prompt-pack）

定額のチャットで試して、先輩が確定した構図の prompt-pack（`schema: prompt-pack/v1`）を置く場所です。
形式と実行のしかたは [docs/usage-prompt-pack.md](../../docs/usage-prompt-pack.md) を参照してください。

- ファイル名は `YYYYMMDD_<番号>-<場面>.yaml`（例: `20261212_25-library.yaml`）。
- `approved_by` が空の案は置かない。DB の特徴（耳・尻尾・髪色・瞳色・番号）は書かない。
- 使い終えて後続が無い pack は、同階層の `.archive/` へ移す（AGENTS.md の棚卸しルール）。
