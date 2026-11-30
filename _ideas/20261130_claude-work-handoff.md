# Claude 作業の振り返りと Codex への引き継ぎ

2026-11-30 JST に、GeneratorsAI の `develop`（`a63eb8f`）を基準に確認した。再開手順は [AGENTS.md](../AGENTS.md) と [エージェント設定ガイド](../docs/agent-config.md#7-別エージェントの作業を引き継ぐ) を使う。

## 確認した資料

- 親リポジトリの履歴・対象コミット、日次同期ログ、現行コード・テスト・ドキュメント、手元の生成ログを照合した。11月18日までの Codex 側の作業は [先行の引き継ぎメモ](20261118_codex-project-handoff.md) に記録されている。
- Claude Code の現行 checkout に対応する JSONL は7ファイルあり、1ファイルは空だった。残る6セッション（11月1日、16日2件、18日、19日2件）から、この checkout に対応する作業報告を抽出し、コミット・成果物と照合した。Codex に取り込まれた7月の履歴は代表3件の題名と作業ルートを確認した。NumberTales-GeneratorsAI に紐付く別 checkout も確認できたため、親リポジトリの履歴は区別した。
- Claude のローカル書き出しは、9月の MCP 設定移行と11月の VM 整備・残タスク・76の作画の4会話を必要な範囲で確認した。VM 案件は GCPSettings 側の `2026-11-01_GeneratorsAI-VM-Setup/進捗トラッカー.md` とも照合した。チャットの添付、ツールの生ログ、認証情報は引き継ぎ資料へ転記していない。

## Claude Code と同期ルーチン

| 日付（JST） | 確認した作業・判断 | Codex での再開箇所 |
|---|---|---|
| 7月 | 取り込み済みチャットに、創作 DB・AI データセットの構造変更とロールプレイプロンプトの利用を検討した記録がある。ローカル Git では `a308843` が、上流で生成済みのプロンプトを権利ゲート付きで消費する実装を追加。 | [ロールプレイの実装](../src/roleplay/export.py)。上流の文面追加がそのまま出力される場合はデータ更新を記録する。 |
| 11月16日 | `8afebea` で `TailsUnit.Count` の `null` を許容。Class 辞書12種の欠落修正は先に上流 CreationsAI へ入り、`2247033` で公開された版へ親の gitlink を更新した。辞書増加はキャラクターだけを読む処理に影響しないと判断。PR #28・#29 のマージはローカル Git で確認できる。 | [11月16日の同期ログ](../_tasks/20261116_submodule-sync.md)。親に固定する SHA は追跡先から取得できることを確認する。 |
| 11月18〜19日 | Claude Code で、固定パスの列挙から `.gitmodules` に従うクラウドルーチンへ整理した記録がある。更新判定、FF 取り込み、影響評価、累積量での PR 作成を分け、Windows の旧タスクを無効にしたと報告。記載は `47f7a3e` で反映。AIHints の構造再同期への追従は `786f35a`、作品コード付きバッジと NumberTales 以外への対応は `990c7cf`。 | [当日のログ](../_tasks/20261119_submodule-sync.md)・[同期の現行規則](../AGENTS.md#サブモジュール運用)。履歴中のルーチン名・初期試験時刻・当時のマージ条件は現行規則と照合する。 |
| 11月19日 | Claude 名義 `69b9d86`。豹変系女子の識別子 `W` の衝突をバッジで区別し、`SCG-W` と `SCG-AW` が別キャラクターに解決されるようにした。獣爾騎兵の尾数を番号印字と誤認する経路も修正。当時は113件成功・1件スキップ。 | [同期ログ](../_tasks/20261119_submodule-sync.md)・[他作品の回帰テスト](../tests/test_other_works.py)。 |
| 11月21〜25日 | Claude 名義 `afaa570`・`06816ed`・`2ce0ce5`。333・888の尻尾ユニット部位図、DB レコード増、衣装・参考用メタの拡張を評価。既存の形態フィルタと未知フィールドの扱いで対応できた回は gitlink とログのみ更新。当時のテストは順に144件成功・2件スキップ、176件成功、186件成功。 | [11月21日](../_tasks/20261121_submodule-sync.md)・[11月22日](../_tasks/20261122_submodule-sync.md)・[11月25日](../_tasks/20261125_submodule-sync.md)。11月21日のログにある Cowork 側の改善点は、その時点で内容が見えず未反映と記録されている。 |
| 11月26日 | Claude 名義 `52b0513`。44・66・85の humanoid に、対象以外も写る参考用画像が上位へ入ることを比較で特定。`reference_only` の参照候補に対象バッジの同定を適用し、既存の衣装差分を保った。当時187件成功。 | [同期ログ](../_tasks/20261126_submodule-sync.md)・[参照画像の回帰テスト](../tests/test_badge_reference_images.py)。 |
| 11月27日 | Claude 名義 `9b9bb45`・`19ab2d9`。前者は画像カテゴリの要素が文字列とオブジェクトの両方を取りうる変更へ適応し、224件成功。後者は上流が生成するロールプレイ文面・節の追加をそのまま出力できると確認し、223件成功。同期 PR #52 のマージは Git に記録されている。 | [同期ログ](../_tasks/20261127_submodule-sync.md)・[画像カテゴリの回帰テスト](../tests/test_image_category_objects.py)。 |
| 11月28日 | Claude 名義 `3a0959c` は豹変系女子の種族辞書・非公開レコードの変更を取り込み、機能追従不要と判断、223件成功。同日の後続修正では NumberTales の人間用 DB への移動、状態の代表画像、先頭ゼロ付きバッジと参照解決を追従。 | [同期ログの初回と追加分](../_tasks/20261128_submodule-sync.md)。途中にある `0`・`00`・`000` の衝突は後続の `9b13866` と現行テストで照合する。 |
| 11月30日 | 現行の後続差分として、原著作者の内容制限をパイプラインの生成前判定・プロンプト・Stage 4 で使用し、状態・衣装を判定対象へ追加。PR #58 と同期ログに記録がある。権利ゲートは別に維持されている。 | [同期ログ](../_tasks/20261130_submodule-sync.md)・[内容制限のテスト](../tests/test_content_policy.py)。実 LLM 判定や実生成は同期ログ上も未検証。 |

同期ログの件数は当時の実行結果。引き継ぎ時は対象バッジや参照画像で更新前後の差を確かめ、機能影響があるときだけ実装と回帰テストを変更する。たとえば「候補が増えた」と「既存キャラの参照が別人に置き換わった」では確認箇所が異なる。[参照画像の解決](../docs/tools.md#4-リファレンス参照画像の解決)

## 作画・改稿

- **76（シチロク）の作画。** 11月17日の「ナンバーテールズ76のイラスト生成」では、ローカル実行の前提不足、コネクタのサインイン切れを経て、「メガネもヘッドセットもなし」のコアフォルダ姿を本に埋もれさせる条件で3枚できたと Claude が報告した。Claude の報告にも画像の外見は未確認とあり、今回も元画像・ジョブログの照合は未実施。条件を引き継ぐときは、最後の修正指示を反映した事前確認を共有する。
- **公式参照。** Stage 2 の確認待ちと部位図対応は Git に `397ae41`・`f3bcb6f`・`ec2ac4d` がある。Stage 2 では公式画像を AIHints の補助に使い、観察失敗時は同じ run／ジョブに明示回答を返す。原典にある番号・部位・配色を、Stage 3 の投入画像と Stage 4 の検査結果の両方から追える。[生成ガイド](../docs/usage-generation.md)・[実行ログの仕様](../docs/output-and-logs.md)
- **合同生成。** 手元の11月21日検証用サマリー4件は20・2-altでいずれも `status: ok`、完成パス3件。11月26日の `output/20261126/20261126_133855_pipeline_corefolder_nums20_2-alt/pipeline_summary.json` は同じ組み合わせで `partial`、完成パス3件、Stage 4 に `unverified`、エラー1件。検証用の別サマリー `output/_issue48_review/prod_verification/post50-28/gen/pipeline_summary.json` にも完成パス3件と `partial` があり、Stage 1 の `gemini_refinement` と Tripo の記録がある。画像の見た目は今回未確認。
- **現行の関連修正。** `c288a5b` で Stage 1 の Gemini 加工結果を記録し、`ca3bbcb`・`b7f278f`・`2a82897` で Stage 4 の検査未完了や合成後の配色未確認を追跡する。Canva・Tripo の扱いは `94b3da9`・`a52b8c8`・`b87a097` で整理された。引き継ぎでは完成枚数、検査状態、追加サービスの結果も確認する。[出力とログ](../docs/output-and-logs.md)
- **作画スキル。** 11月19日の `1d72d12` で `numbertales-imagegen` から `100btys-lab-imagegen` へ改名。現在の正本は [.agents 側の SKILL.md](../.agents/skills/100btys-lab-imagegen/SKILL.md)。Claude ミラーの同期チェックと Codex の一覧での発見は別々に確認する。[スキル名移行手順](../docs/agent-config.md#スキル名変更時の移行旧-numbertales-imagegen-を使っていた場合)

## MCP・GCE・Drive

- **9月の移行記録。** 「MCP設定の移行とDropbox統合」では、旧作業パスと同期先の混在、Windows PowerShell による設定ファイルの文字コード変更後にコネクタ設定を復旧した経緯がある。Codex では現在の checkout とツール一覧を確認し、接続例は [MCP 運用ガイド](../docs/mcp-server.md#gpt--codex-から利用する) を使う。
- **11月1日の VM 手順。** Claude Code の作業報告と Git で `50dc5fa`・`e76e355`、PR #26 のマージを照合した。Cowork で整えた SSH 経由の stdio を文書化し、セットアップの終了コード、設定ファイルの権限・改行、dry-run の判定をレビュー後に修正した。当時の認証・取得手順には後続差分がある。11月30日の `d95a906`・`6fe7298`・`a6c580f` では、取得を HTTPS に戻し、clone を所有するユーザーで動かす手順に整理された。[GCE の現行ガイド](../docs/usage-mcp-multi-llm-gce.md)
- **11月16日の実機検証。** 「GeneratorsAI VM 整備対応」と進捗トラッカーを照合。#57の3枚は、最初の MCP ジョブが `sink: local` になった後、Drive 認証を整えて既存出力を手動でアップロードした。#24の再検証では、GCE への SSH 経由 stdio MCP で `succeeded`、3枚すべて `sink: drive`、Drive 到達まで確認したと当時の記録にある。Claude の会話では、同名の claude.ai コネクタは Cloud Run 側へ接続していたと報告されている。
- **11月17日のクローズ。** 「GeneratorsAI 案件の残タスク」と進捗トラッカーでは、ユーザーが手動スナップショットを削除し、Claude が一覧からの消滅・案件のクローズを記録。任意の後片付けは当時の台帳に残る。現行の GCE、Cloud Run、Drive 認証や実行先は今回未照会。

## 11月30日に Codex で再確認した範囲

| 対象 | 結果 |
|---|---|
| 親 checkout・データ | `develop` の `a63eb8f` と、index の `_creations-ai` が `44a5cbd` であることを確認。ローカル manifest で57を解決できた。データセットの build-info には原典 DB `1e96741` と記録されている。ネストした Git のメタデータはアクセス制限のため未確認。 |
| CLI・作画スキル | Python 3.14.0。生成 CLI と分割 CLI のヘルプ、Stage 2 の `--reference-decision`、57 corefolder のパイプライン dry-run と内容制限、単体プロバイダ×形態の4件のバッチ dry-run、正本と Claude ミラーの一致を確認。Windows ランチャーでは `-Module src.pipeline.image_pipeline` を明示する手順を確認し、ガイドへ反映した。 |
| 回帰テスト | dotenv の読み込みを無効化し、継承された API 認証を検証プロセスから外して、`pytest tests -q` で237件成功。依存ライブラリの非推奨警告2件。 |
| 指示書の読み込み | `AGENTS.md` は30,376バイトで、Codex の標準上限32,768バイトに収まる。追加したローカルリンク・見出しと薄い設定書の相互リンクを確認。`codex debug prompt-input` は Windows の権限エラーで終了したため、新規セッションでの自動読み込みは未確認。 |
| 未検証 | 新規の実生成、既存画像の画質、リモート MCP・Drive・Canva・Tripo、Claude クラウドルーチンの現在の実行状態。 |

今回の設定更新は `AGENTS.md`、`CODEX.md`、`docs/agent-config.md` とこのメモ。共通判断は AGENTS.md に残し、Codex と Claude で差が出る Windows・MCP 接続・引き継ぎ手順は必要になったときにリンク先から確認できる。
