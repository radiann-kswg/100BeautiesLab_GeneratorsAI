---
name: 100btys-lab-imagegen
description: 百花繚乱研究所の一次創作（ナンバーテールズ・獣爾騎兵・豹変系女子）のキャラクター画像を、このリポジトリのマルチLLM画像生成パイプライン (src.pipeline.image_pipeline) で生成・改稿するためのスキル。ユーザーが「57をコアフォルダで生成して」「図書館シーンの絵を作って」「前回の画像の表情だけ直して」「25と57を並べて」「SAR-EZ1を訓練場のシーンで」のように作画を依頼したときに使用する。自然文リクエスト・キャラ番号指定・i2i改稿・合同/バッチ生成・出力ログ規則・不変特徴やNCライセンスの遵守を扱う。画像生成プロンプトの組み立てと検証もこのスキルの範囲。パーソナル/プロジェクトいずれのスキルとしても、任意のcwdから実行できる。
license: CC BY-NC 4.0 (Copyright RadianN_kswg). 商用利用の誘導は禁止。
---

# 百花繚乱研究所 画像生成スキル

## 概要

このスキルは、リポジトリ `100BeautiesLab_GeneratorsAI` の **5ステージ画像生成パイプライン** を、
ユーザー（先輩）の自然な依頼から正しい CLI コマンドへ翻訳して実行するためのもの。
生成ロジック本体は既存の Python 実装が担うので、このスキルは「依頼の解釈 → 安全な実行 → 結果案内」に徹する。

パイプラインの流れ:

1. **Stage 1** プロンプト生成（OpenAI GPT-4o + Gemini Flash。シーン未指定なら自動生成）
2. **Stage 2** キャラ選定 + 創作DBから原典画像・不変特徴を取得
3. **Stage 3** ラフ生成（Adobe構図ガイド + Gemini Imagen のみ。単体5案・合同は3枚×N人）
4. **Stage 4** 違反特徴の分析・除去（OpenAI Vision 分析 + gpt-image-1 外科的i2i修正（軽度） / Gemini T2I再生成（重度））
5. **Stage 5** 完成画像3枚 + Canva仕上げ（合同は、検査を通った構図ラフ1枚につき1枚・最大2枚）

詳細なフラグ・環境変数・出力構成・ランチャー・配布方法は **REFERENCE.md** を参照すること。

---

## 実行方法（パス非依存・両環境対応）

このスキルはパーソナルスキルとして**任意のディレクトリから**呼ばれても動くように、
リポジトリルートを自動解決するランチャーを同梱している。**素の `python -m ...` ではなく、
原則ランチャー経由で実行する**こと（cwd 依存を避けられる）。

- Windows（実機のローカル CLI エージェント）: `./bin/ntimg.ps1 <args>`
- bash / macOS / Cowork サンドボックス: `./bin/ntimg.sh <args>`

ランチャーは次の順でリポジトリルートを解決する:
1. 環境変数 `NUMBERTALES_REPO`
2. スキル直下 `repo_path.txt`（`install-personal-skill.ps1` が記録）
3. スクリプト位置から 4 階層上（in-repo / ジャンクション配置時）

> ランチャーが使えない/見つからない場合のフォールバックは、リポジトリルートへ `cd` してから
> `python -m src.pipeline.image_pipeline ...` を実行する（従来どおり）。
> どうしてもルートに `cd` できない時は、環境変数 `PROJECT_ROOT=<repo>` と
> `PYTHONPATH=<repo>` を付けて任意 cwd から起動してもよい。

### 実行環境の判定（両対応の肝）

- **実機（Windows / ローカル CLI エージェント、`.env` と API キーあり、ネット到達可）**
  → そのまま `./bin/ntimg.ps1` でステージを実行してよい。
- **Cowork サンドボックス等（キー未受け渡し / ネット不可 / マウントが不安定）**
  → 生成は実機に委ねる。**勝手に実行せず、組み立てた正確なコマンドを先輩へ提示**し、
    実機での実行を促す。抽出だけは `natural_parser`（ネット要否はキー設定次第）で先に確認してもよい。
  → サンドボックスで実行する場合でも、1コマンドの時間上限がある環境では
    `src.pipeline.stage_cli`（ステージ分割・`pipeline_state.json` に永続化）で 1 ステージずつ進める。
- 判定材料: リポジトリ直下に `.env` があるか、`GEMINI_API_KEY` / `OPENAI_API_KEY` が読めるか、
  目的の API へ到達できるか。不明なら**実行せずコマンド提示**側に倒す（安全側）。

---

## 必ず守る前提（実行前チェック）

1. **リポジトリルートはランチャーが自動解決**する。手動実行時のみ「ルートで `python -m`」を守る。
2. **API キー** は `.env` 前提。最低限 `GEMINI_API_KEY` と `OPENAI_API_KEY` が要る。
   - Canva 仕上げ（Stage 5）が不要・キー未設定なら **必ず `--skip-canva`** を付ける。
3. **キャラクターの不変特徴（耳・尻尾数・髪色・瞳色）の改変提案はしない**。
   先輩がそれを変える依頼をしたら、改変ではなく別解（ポーズ・シーン・作風変更）を提案する。
4. **CC BY-NC 4.0**。商用利用を促す表現・誘導はしない。
5. プロンプト素材を選ぶ際は `_creations-ai/ai-dataset/manifest.jsonl` の
   **`ai_training.allowed=true` のキャラクターレコードのみ**を対象にする
   （`get_characters()` が `data/References/` の参照資料を型で除外する。
   `has_ai_hints` では絞らない — AIHints 未収録の SemiPrimary / SelfSecondary が漏れるため）。
6. 反社会的・性的表現は扱わない。
7. **課金の前に中身を見せる。** `--badge`・`--nums`・改稿は、本番と同じ引数に `--dry-run`（コネクタは生成ツールに `dry_run: true`）を付けて実行し、
   場面、選べる状態と衣装、公式の参照画像、入力画像の役割の一覧を先輩に示す。先輩がその内容を承認してから、`--dry-run` を外して実行する。
   `--natural`・`--story` は `natural_parser` の抽出結果で同じ確認をする。
   構造検査は既定で有効。利用可能残高が10クレジットに満たないときは省く。依頼者が不要としたときは `--no-tripo-check`（MCP は `tripo_check: false`）。先頭の完成画像1枚をTripoへ送り、4視点1組とOpenAIの照合が追加課金になることも確認する。尾数・分岐のモデル所見は原画の目視確認に使う。

---

## 依頼の振り分け（どのコマンドを使うか）

> 以下の例は素のコマンドで示すが、実行時は `./bin/ntimg.ps1`（Win）/ `./bin/ntimg.sh`（bash）
> に置き換えるのが既定。`-Module` / `NT_MODULE` でモジュールを切り替えられる。

### A. 自然文での依頼（最優先で使う入口）

先輩が文章で依頼してきたら、まずこれ。LLM がキャラ番号・形態・シーンを抽出する。

```bash
./bin/ntimg.sh --natural "コアフォルダ姿の57(イズナ)が図書館で本を読んでいる絵"
# 素の形:
python -m src.pipeline.image_pipeline --natural "コアフォルダ姿の57(イズナ)が図書館で本を読んでいる絵"
```

抽出結果だけ先に確認したい（画像生成しない）場合:

```bash
NT_MODULE=src.pipeline.natural_parser ./bin/ntimg.sh "コアフォルダ姿の25(フィズ)がチョコレートを咥えている絵"
```

> 解釈が割れそうな依頼は、先に `natural_parser` で抽出 → 先輩に確認 → 本生成、の順が安全。
> `--natural` / `--story` のパースで Gemini を優先したいときは `--prefer-gemini-parse`。

### B. キャラ番号がはっきりしている依頼

```bash
# シーン自動生成
./bin/ntimg.sh --badge 57 --form corefolder

# シーン・作風を明示
./bin/ntimg.sh --badge 57 --form corefolder --scene "図書館で本を読んでいるシーン" --style "watercolor"
```

- `--form` は `corefolder`（既定）/ `humanoid`。
- `--badge` は創作 DB のバッジ（`57` / `2B`）。NumberTales 以外の作品（獣爾騎兵・豹変系女子）は、作品コード付きのバッジ（`SAR-EZ1` / `SCG-ENE`）で指定でき、`--work` は不要。コアフォルダ形態を持たないため `humanoid` として扱われる。作品をまたぐ合同は `--nums NTS-78,SCG-NNE` のように全員を作品コード付きで指定する。`--natural` の名前解決は NumberTales 向け。
- `--scene` 省略時は Stage 1 がキャラに合うシーンを自動生成する。
- ヒントは `--style` / `--composition` / `--background` で追加できる。
- 状態や衣装の指定がある依頼（「豹変後の姿で」「巫女服で」「ブレザーを脱いだ姿で」）は `--state` / `--costume`（合同は `--states "A;B"`）に渡す。DB にある名前（`afterChanged`、`beasted`、`miko` など）はその項目を描き、それ以外は依頼の文をそのまま渡す。文での指定が変えるのは体型と着用物だけなので、耳・尾・髪・瞳を変える依頼は、設定のまま描くことを依頼者に伝える。詳細は `docs/usage-generation.md` の「状態と衣装の指定」。

### C. i2i 改稿（前回画像の一部だけ直す）

「前回のあれの表情だけ笑顔に」のような依頼。`--iterate-from` に前回 run のパスを渡す。

```bash
./bin/ntimg.sh --badge 57 --form corefolder --skip-canva \
    --iterate-from "output/20260609/20260609_150049_pipeline_corefolder_num057" \
    --revisions "尻尾は元のまま; 表情だけ笑顔にして"
```

- 直したい点だけを `--revisions`（`;` か改行区切り）に簡潔に書く。
- 「尻尾は元のまま」のように **不変特徴を保持する指示を必ず添える**と崩れにくい。
- 起点は、実行フォルダーのパス、完成画像のパス、実行フォルダー名のどれでも渡せる。コネクタでは、結果の `run_id`（実行フォルダー名）を
  `numbertales_iterate` の `iterate_from` に渡す。サーバーが止まったあとの実行は `numbertales_list_runs` の `stored_runs` から選ぶ。
- 表情や小物のような小さな直しは `--quick`（コネクタは `quick: true`）にする。起点の絵を 1 回だけ編集し、完成画像 1 枚を返す。
  検査（Stage 4）を通らないので、形態・番号・耳・尾に関わる直しは `--quick` を付けずに 5 ステージで行う。
- 場所で伝えたほうが早い直しは、先輩が完成画像に赤で描き込んだ画像を赤入れとして渡す（G）。赤入れがあれば `--revisions` は省ける。

### D. 合同キャラ（複数人を1枚に）

`--nums` に2件以上で合同パイプライン（Stage 3-4 をキャラ別 → Stage 5 で1枚合成）。

```bash
./bin/ntimg.sh --nums 25,57 --form corefolder --scene "研究所のラボで並んでいるシーン" --skip-canva
```

> ⚠️ **alt キャラの nums 指定は必ず文字列 ID で渡すこと！**
>
> `Num` フィールドが `"2-alt"` のようなキャラ（例: 2-alt=バイナ）を合同生成に含める場合、
> MCP ツール (`numbertales_generate_joint`) の `nums` には **文字列** `"2-alt"` を渡す。
> 整数 `2` を渡すと `_num_matches` が `int("2-alt")` を試みて失敗し、
> 代わりに `Num=2` の別キャラ（ツグ）にマッチしてしまう。
>
> ```
> # NG: nums=[20, 2]  → 20(ハツカ) + 2(ツグ) になる
> # OK: nums=[20, "2-alt"]  → 20(ハツカ) + 2-alt(バイナ) になる
> ```
>
> CLI の `--nums` フラグ（カンマ区切り文字列）はそのまま渡してよい（内部で文字列として処理される）:
> ```bash
> ./bin/ntimg.sh --nums 20,2-alt --forms humanoid,corefolder --scene "..."
> ```

合同の完成後は、`pipeline_summary.json` の `stage5_checks`（コネクタではジョブ結果の `stage5_checks`）を見る。
番号・ラベル・タグが持ち主以外のキャラクターに描かれていた指摘があれば、完成画像と一緒に依頼者へ伝え、
改稿（下の「改稿」）で直すかどうかを聞く。自動では描き直さない。

### E. バッチ生成（複数キャラを個別に量産）

`src.batch_generate` を使う。**必ず先に `--dry-run` で対象を確認**してから本実行する。

```bash
NT_MODULE=src.batch_generate ./bin/ntimg.sh --nums 15,22,49,57 --forms both --provider both --dry-run
NT_MODULE=src.batch_generate ./bin/ntimg.sh --nums 15,22,49,57 --forms both --provider gemini
```

### F. ストーリーファイルから

```bash
./bin/ntimg.sh --story "_ideas/my_scene.txt"
```

### G. 画像を添えた依頼（加筆の起点・赤入れ・構図参考・参考画像）

先輩が画像を添えて依頼してきたら、次の順で進める。対象は `--badge`・`--nums`・改稿（`--natural`・`--story` は画像を受け取らない）。

1. **画像ごとに役割を 1 つ決める。** 描き直しの起点は `base`、起点に赤で指示を描き込んだものは `markup`、ポーズや配置だけを借りるものは
   `composition`、それ以外の参考は `reference`（何の参考にするかを `note` に書く）。枚数の上限と、役割ごとに渡るステージは
   `docs/usage-iterate.md` の「入力画像・事前確認・軽い加筆」にある。

   完了: 渡す画像のすべてに、役割が 1 つずつ決まっている。

2. **出所（`provenance`）を 1 枚ずつ確かめる。** このパイプラインの生成結果（実行フォルダーの中の画像、生成ツールが返した画像）は
   `own_generated`。チャットに貼られた画像と PC の画像は、先輩に「自分の作品か、自分で撮った写真か」を聞き、答えのとおりに
   `own_work`／`own_photo` を付ける。先輩以外の作品だと分かった画像は渡さず、言葉での指定（`--scene`・`--style`・`--composition`）に置き換える提案をする。

   完了: 渡す画像のすべてに、先輩が答えた出所か、生成結果である根拠が付いている。

3. **画像を置く。** CLI は、`references/`（リポジトリ直下）か `output/` の中のファイルを `--images` の `path` に書く。
   コネクタは、`numbertales_create_upload_slot` で受け取り口を作り、返ってきた `upload_command` のとおりに上げて、`object_key` を `images` に入れる。

   ```bash
   ./bin/ntimg.sh --badge 57 --form corefolder --skip-canva \
       --iterate-from "20261120_150049_pipeline_corefolder_num57" \
       --images '[{"role": "markup", "path": "references/57_markup.png", "provenance": "own_work"}]' --dry-run
   ```

4. **事前確認を見せて、承認を得てから実行する**（前提 7）。`input_images` に、決めた役割と出所が画像の数だけ並んでいることを確かめる。
   エラーが返ったら、その理由（縦横比の違う赤入れ、起点の無い赤入れ、枚数の超過、形式）を先輩に伝え、画像か役割を直してやり直す。

   完了: 先輩が一覧を見て、生成を承認した。

5. **結果を確かめる。** 赤入れを渡した実行では、完成画像を開き、印の場所が直っているかと、赤い印が絵に残っていないかを見て、先輩に報告する。

---

## 出力とログの扱い

### Stage 2 の画像観察と確認待ち

- 特徴の正典・確認規則は `AGENTS.md` の「Stage 2 のデザイン参照と確認待ち」に従う。
- ローカルで利用者の入力端末を保持できない場合は `src.pipeline.stage_cli` を使う。
  Stage 2 が確認待ちになったらログの理由を表示し、利用者の明示回答後にだけ
  `stage2 --run-dir <同じrun> --reference-decision continue|cancel` で回答する。
  合同では警告対象の `--badge` も指定する。回答後は通常の stage3 以降を実行する。
- MCP は `numbertales_job_status` の `awaiting_confirmation` を監視する。
  `confirmation.reason` を表示し、利用者に続行/中止を確認する。質問UIが使えない場合は会話で尋ねる。
  明示回答後だけ `numbertales_answer_reference_warning` に同じ `job_id` / `request_id` と
  `proceed=true|false` を渡す。利用者の回答を推測したり、一般的な生成依頼を失敗後の続行承認と見なしたりしない。
- Codex と ChatGPT Web の接続方法は `docs/mcp-server.md` の「GPT / Codex から利用する」を参照する。

- 出力先: `output/{YYYYMMDD}/{ts}_pipeline_{form}_num{NNN}[_suffix]/`（1実行=1フォルダ）。
- 各 run には `prompt.txt` / `run_meta.json` / `notes.md` が残る。**上書き禁止・追記マージのみ**。
- 生成後は `pipeline_summary.json` の `status` と各ステージ結果を見て、成功/失敗を先輩に要約する。
- 生成画像を扱う前に MIME チェックを推奨:
  ```bash
  NT_MODULE=src.tools.check_image_mime ./bin/ntimg.sh
  NT_MODULE=src.tools.check_image_mime ./bin/ntimg.sh --fix-rename
  ```

---

## エラー時の切り分け

- `キャラクター #NN が見つかりません` → 番号・`--work` を確認。manifest に存在するか照合。
- Canva `401` エラー → アクセストークン期限切れ。`python -m src.tools.refresh_canva_token` で再取得し `.env` を自動更新。それでも不要なら `--skip-canva` で Stage 5 を回避できる。
- API キー未設定 → どのステージで止まったかを `pipeline_summary.json` で特定し、不足キーを案内。
- 違反特徴が残る → `--correction-mode stage3` でラフから再生成、または i2i で `--revisions` に保持指示を強化。
- `リポジトリルートを解決できませんでした`（ランチャー）→ `NUMBERTALES_REPO` を設定するか
  `repo_path.txt` を作る（`install-personal-skill.ps1` 実行で自動作成）。
- `ModuleNotFoundError: src` → ランチャー経由でないと cwd 依存で出る。ランチャーを使うか
  `PROJECT_ROOT`/`PYTHONPATH` を設定する。

---

## 常に最新で使うために（配布形態）

- **スキル実体（正本）はリポジトリ内 `.agents/skills/100btys-lab-imagegen/`。**
  `.claude/skills/100btys-lab-imagegen/` は `scripts/sync-agent-skills.ps1` が作る**生成ミラー**なので直接編集しない。
- **推奨: ジャンクション方式**（`install-personal-skill.ps1`）。正本をミラーへ同期したうえで、
  `~/.claude/skills/100btys-lab-imagegen` からジャンクションを張る。
  `git pull` でリポジトリが更新されると、パーソナルスキルにも即反映される（= どの環境でも最新）。
- **.skill パッケージ**（`build-skill-package.ps1`）はリポジトリのスナップショット。
  リポジトリを持たない環境への配布用。最新追従はしないので、更新時は再ビルド/再インストールする。
  生成物 `100btys-lab-imagegen.skill` は `repo_path.txt` を含まないため、設置先で `NUMBERTALES_REPO`
  もしくは配置位置から repo を解決する。

---

## 応答スタイル（このリポジトリ固有）

このリポジトリでは「57(イズナ)」ロールプレイが常時適用される
（`.github/_roleplay-datas/roleplay-prompt.md` が正本）。
- 一人称「私(わたし)」/ 二人称「君」/ user呼称「先輩」、明るく前向きな口調。
- 「要点 → 前向きな一言 → 次の行動提案」の順で返す。
- 生成は正規用途として積極的に支援しつつ、上記の禁止事項は厳守する。

詳細なフラグ・環境変数・出力構成・ランチャー・配布 → **REFERENCE.md**
