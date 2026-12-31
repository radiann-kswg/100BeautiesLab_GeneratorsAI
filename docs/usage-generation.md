# usage-generation.md — 基本生成コマンドの使い方

`src.gemini.generate` / `src.openai.generate` / `src.batch_generate` および
マルチ LLM パイプライン (`src.pipeline.*`) の使い方をまとめたページ。
i2i (前回画像をベースに改稿) は [`usage-iterate.md`](usage-iterate.md) を参照。
MCP (Adobe / Canva) との連携は [`usage-mcp-canva-adobe.md`](usage-mcp-canva-adobe.md) を参照。

> 関連: [`docs/README.md`](README.md) / [`AGENTS.md`](../AGENTS.md) / [`output-and-logs.md`](output-and-logs.md)

---

## 0. マルチ LLM パイプライン (`src.pipeline`) — 推奨

複数のプロバイダ・LLM の得意分野を活かした **5 ステージ**画像生成ワークフロー。

### 0-1. 画像生成パイプライン

| ステージ | 役割 | 使用モデル / ツール |
|---|---|---|
| Stage 1 | 公式指定から描画用プロンプトを組み立てる。OpenAI の加工は既存の用途に使い、描画用の Gemini テキスト加工を省く | OpenAI GPT-4o。場面を省略した場合の自動提案は Gemini Flash |
| Stage 2 | キャラクター選定 + 創作 DB から原典画像・特徴を取得 | manifest.jsonl + 参照画像索引 |
| Stage 3 | ラフ生成 (単体: **5 案** / 合同: キャラ別 **3 枚×N 人** + **全体構図ラフ 2 枚**) | Adobe 非 Firefly (構図ガイド) + Gemini |
| Stage 4 | 違反特徴の除去 + 構図修正 (単体・合同ともキャラ別に実行。体数が 1 体でない、同じ番号・ラベルが重複している場合も指摘する) | OpenAI Vision (違反分析) + Gemini i2i (修正適用) |
| Stage 5 | 完成画像（単体 **3 枚**、合同 **最大 2 枚**）を生成し、人物ごとに検査する。指摘があれば画像ごとに 1 回描き直し、左右の反転が残れば左右だけを 1 回部分修正する。描き直しが 1 回採用されなかった実行では、残りの清書を描き直さない。尾の本数の指摘だけの清書は描き直さず、指摘を記録に残す。採用した清書を Canva に渡す | Gemini (マルチ参照合成) + OpenAI Vision + Canva Connect API |

```bash
# 基本実行（キャラクター番号直接指定・シーンは自動生成）
python -m src.pipeline.image_pipeline --badge 57 --form corefolder

# シーン・作風を明示指定
python -m src.pipeline.image_pipeline --badge 57 --form corefolder \
    --scene "図書館で本を読んでいるシーン" --style "watercolor"

# ★ 自然文でリクエスト（LLM がキャラクター・シーン等を抽出）
python -m src.pipeline.image_pipeline \
    --natural "コアフォルダ姿の25(フィズ)がチョコレートを咥えている絵を生成してほしい"

# ★ 短編ストーリーファイルから指定
python -m src.pipeline.image_pipeline --story "_ideas/my_scene.txt"

# ★ 複数キャラクターを 1 枚に合同生成 (マルチキャラクターシーン)
# --nums に 2 件以上指定すると合同パイプラインが走る。
# Stage 3-4 をキャラ別に実行し、Stage 5 で全員を 1 枚に合成する。
python -m src.pipeline.image_pipeline --nums 25,52 --form corefolder \
    --scene "研究所のラボで並んでいるシーン" --skip-canva

# Stage 5 Canva フィニッシングをスキップ（CANVA_ACCESS_TOKEN 不要）
python -m src.pipeline.image_pipeline --badge 57 --form corefolder --skip-canva
```

| フラグ | 既定値 | 説明 |
|---|---|---|
| `--badge` | (いずれか必須) | キャラクターのバッジ (単体生成)。`57` / `2B` / `SAR-EZ1` など。下の「バッジでの指定と NumberTales 以外の作品」参照 |
| `--nums` | — | 複数キャラクター番号 カンマ区切り (例: `25,52`) — **2 件以上で全員を 1 枚に合同生成** |
| `--natural TEXT` | — | 自然文からパラメータを LLM 抽出 |
| `--story FILE` | — | テキストファイルから LLM 抽出 |
| `--from-pack FILE` | — | 定額のチャットで確定した構図の prompt-pack (YAML) から単体生成。ラフの枚数も pack で減らせる。[usage-prompt-pack.md](usage-prompt-pack.md) |
| `--form` | corefolder | 形態 (`--natural` 時は LLM 判定を優先) |
| `--scene` | `""` | シーン説明。**省略時は Stage 1 でキャラクターに合ったシーンを自動生成** |
| `--style` / `--composition` / `--background` | `""` | 作風・構図・背景ヒント |
| `--skip-canva` | false | Stage 5 の Canva をスキップ |
| `--costume TEXT` | `""` | 衣装の指定。DB にある衣装の名前 (例: `miko`) ならその衣装の項目を描き、それ以外の文 (例: `"黒いワンピース姿の差分"`) は Stage 1 でデフォルト衣装を上書きする衣装差分になる。不変特徴（耳・尻尾・髪色・瞳色）は維持される |
| `--state TEXT` | `""` | 状態の指定。DB にある状態の名前 (例: `afterChanged`, `beasted`) ならその状態の項目を描き、それ以外の文は体型と着用物だけを変える指定になる（下の「状態と衣装の指定」） |
| `--states A;B` | `""` | `--nums` の各キャラクターの状態（`--nums` と同じ順に `;` 区切り。空欄は既定） |
| `--design-brief TEXT\|FILE` | `""` | 作者指定の設計メモ（文、または UTF-8 のテキストファイルのパス。4000 字まで）。単体生成だけで使える。DB に外見の記述や設定画がまだ無いキャラクターを、その実行のあいだだけ文章で指定する。プロンプト・Stage 2 の観察・Stage 4 の検査に `[作者指定の設計メモ]` として同じ文面を渡し、リポジトリや DB には保存しない。コネクタでは `numbertales_generate_character` の `design_brief`（文だけ。ファイルのパスは受け付けない） |
| `--correction-mode` | `t2i` | Stage 4 重度違反時の対処モード。`t2i`: Stage 4 内で T2I 再生成 / `stage3`: Stage 3 に差し戻してラフを再生成 |
| `--iterate-from PATH` | None | 前回生成画像を起点に Stage 3 を **i2i モード**で実行。Stage 4/5 は通常通り走る。詳細は [`usage-iterate.md`](usage-iterate.md) |
| `--revisions TEXT` | None | 修正指示（`; `/改行区切り）。`--iterate-from` と組み合わせて使用 |
| `--images JSON\|FILE` | None | 依頼者が渡す入力画像（加筆の起点・赤入れ・構図参考・参考画像）。役割・枚数・出所は [`usage-iterate.md`](usage-iterate.md) の「入力画像・事前確認・軽い加筆」 |
| `--dry-run` | false | 生成せず、プロンプトの土台・選べる状態と衣装・役割の付いた画像の一覧を JSON で表示する（課金なし） |
| `--tripo-check` / `--no-tripo-check` | true | 利用可能残高が10クレジット未満、または照会できないときは検査を省く。 先頭の完成画像1枚からTripoで4視点を1組生成し、OpenAI Visionで原画と照合。単体・合同・改稿で利用できる。分割CLIでは `stage5` に付ける（実行ごとに追加課金）。 |
| `--quick` | false | 軽い加筆。起点の絵を 1 回だけ編集して完成画像 1 枚を保存する（単体だけ。Stage 1 の LLM 加工・Stage 2・Stage 4・Canva を省く） |
| `--prefer-gemini-parse` | false | `--natural` / `--story` のパース時に Gemini を OpenAI より優先 |
| `--field-override FIELD=VALUE` | None | `RaceType` 等の曖昧フィールド（複数候補から1つ選ぶ必要があるもの）を明示指定。繰り返し指定可能（例: `--field-override RaceType=最終的な設計目標 --field-override Height_cm=190`）。未指定時はシーン文脈から LLM が自動判定する |
| `--non-interactive` | false | 実ターミナル (TTY) 実行時でも曖昧フィールドの対話確認プロンプトを出さない |

**バッジでの指定と NumberTales 以外の作品 (2026-11-19):**

`--badge` / `--nums` は創作 DB のインデックスバッジ（公式画像のファイル名に載る識別子）を受け付ける。
バッジ本体は作品別 `db_type.json` の `$IndexDef.$badge` 宣言から組み立てる（上流 `lib/graph/graph-badge.js` と同じ規則。DB ごとの宣言は、DB 名の完全一致 `$IndexDef_<Db>` → 末尾 `*` の接頭辞のうち最長のもの `$IndexDef_<接頭辞>*` → 作品既定 `$IndexDef` の順で選ぶ。実装は `src/utils/dataset.py` の `record_badge()` / `resolve_target()`）。

| 作品 | バッジ | 作品コード付き | 内部で使う値 (出力名など) |
|---|---|---|---|
| NumberTales | `57` / `2B` | `NTS-57` / `NTS-2B` | `Num` (`57` / `2-alt`) |
| 獣爾騎兵 | `EZ1` | `SAR-EZ1` | 獣名 (`Mouse`) |
| 豹変系女子 | `ENE` | `SCG-ENE` | 方位 (`ENE`) |

- 作品コード付きのバッジなら `--work` は不要（コードから作品キーを決める）。バッジ本体だけを渡すときは `--work "#Works_ShauErRiders"` を併用する。
- 作品をまたぐ合同では、`--nums NTS-78,SCG-NNE` のように全員を作品コード付きで指定する。各バッジを対応する作品で解決し、形態もキャラクターごとに決める。先頭だけに作品コードがある従来の指定では、コードのない残りのバッジにも先頭の作品を使う。
- 従来の指定（`Num` の `2-alt`、作品内の識別子 `Mouse`）もそのまま使える。
- バッジは文字列の完全一致で引く（ShapeChangerAI と同じ規則）。`0`（零 零）・`00`（零 百）・`000`（チトセ）は別のキャラクターで、数値の 0 にまとめない。内部で使う値と出力名も `0` / `00` / `000` のまま。バッジに無い数字（`057`）は従来どおり番号 57 として引く。MCP は 1 未満の整数を受け付けないので、`0` は文字列（`"0"` か `"NTS-0"`）で渡す。
- NumberTales 以外の作品はコアフォルダ形態を持たないため、`--form` の指定にかかわらず `humanoid` として扱う。プロンプトからコアフォルダ・私服の区別などの固定文言を外し、作品名も切り替える。
- AIHints を持たない作品では、`AppearanceDetail` の文面を外見の正典として Stage 2 の観察へ進む（NumberTales は従来どおり AIHints が正典で、無ければ確認待ち）。バッチの `skip_no_hints` も同じ基準で判定する。
- `Formation` が形態名でない項目（豹変系女子の `beforeChange` / `afterChanged`、獣爾騎兵の `normal` / `beasted`）は作品内の状態として扱う。`beforeChange` と `normal` は通常の項目、それ以外は「別状態だけの特徴。シーンがこの状態を指定した場合だけ描く」と付けて `[DB部位別仕様]` に残す。
- インデックスが複数キーで、先頭の値だけでは一意にならない作品（アンオースドロジカ `#DB_PrimaryMobs` の `Logic.LogicSeries` `74x` と `Logic.Num` `181`）は、先頭のレコード以外をバッジ（`74x181`）で指す。`74x` だけを渡すと先頭のレコードになる。番号が系統の値で始まるもの（4000 系・4500 系）は系統を重ねず、番号だけがバッジになる（系統 `40` と番号 `4001` → `4001`）。
- 人型とは限らない種族（アンオースドロジカのオートマトンなど）は、作品別の形態共通データセットの `race_profiles.<RaceType>`（[`tools.md`](tools.md) の 3 章）で `[形態固定ルール]`・体のつくりの禁止語・保つ特徴を置き換える。宣言の無い作品・種族は従来の人型の規則のまま。
- 出力フォルダーは `…_{provider}_humanoid_num{識別子}`（例: `…_pipeline_humanoid_numMouse`）。作品キーは `run_meta.json` に残る。
- 作品をまたぐ合同は `--nums` から指定する。`--natural` / `--story` の名前解決と SDXL の LoRA は NumberTales 向け。

```bash
python -m src.pipeline.image_pipeline --badge SAR-EZ1 --scene "訓練場で構えているシーン" --skip-canva
python -m src.pipeline.image_pipeline --nums NTS-78,SCG-NNE --form corefolder --scene "月明かりの寝室でタロット占いをする" --dry-run
python -m src.batch_generate --nums SAR-EZ1,SAR-EZ4 --forms both --provider both --dry-run
```

**出力構成 (単体キャラ `--badge`):**
```
{OUTPUT_BASE_DIR}/{YYYYMMDD}/{ts}_pipeline_{form}_num{NNN}/      # 1 実行 = 1 フォルダ
  stage1_prompt/     — 生成済みプロンプト (openai/gemini/base テキスト) + stage1_meta.json
  stage2_db/         — DB サマリー + キャラクタースペック (violation_features 等)
  stage3_rough/      — Gemini ラフ 5 案
                       └── regen/  — Stage 3 差し戻し再生成分 (--correction-mode stage3 時のみ)
  stage4_correct/    — 違反分析ログ (analysis_log.json: violations=蛇足・左右反転・数えて見つけた番号 / missing=原典比の欠落 / composition_issues / measurements=設定を渡さず数えた結果) + 修正済み画像
  stage5_final/      — Canva 仕上げ完成画像 3 枚
                       └── synth/  — Gemini マルチ参照合成の中間出力 (Canva 前)
  pipeline_summary.json
```

**出力構成 (合同キャラ `--nums`):**
```
{OUTPUT_BASE_DIR}/{YYYYMMDD}/{ts}_pipeline_{form}_nums{AAA}_{BBB}/
  stage1_prompt/char_{AAA}/   — キャラ別生成プロンプト
  stage1_prompt/char_{BBB}/
  char_{AAA}/
    stage3_rough/             — ラフ 3 枚/キャラ
    stage4_correct/           — 違反修正済み画像 (キャラ別)
  char_{BBB}/
    stage3_rough/
    stage4_correct/
  stage3_comp_rough/          — 全キャラ単体ラフをもとに全員が揃う構図ラフ (1 枚)
                                 Stage 5 最終合成の確認・i2i 起点に活用できる
  stage5_final/
    synth/                    — 全キャラ画像を参照して 1 枚に合成 (3 案)
    canva/
  pipeline_summary.json
```

詳細な構造説明は [`output-and-logs.md`](output-and-logs.md) のセクション 6 を参照。

#### 自然文パーサー単体実行

```bash
# パラメータ抽出結果のみ確認（画像生成しない）
python -m src.pipeline.natural_parser "コアフォルダ姿の25(フィズ)がチョコレートを咥えている絵"
# → [{"num": 25, "form": "corefolder", "scene": "チョコレートを咥えているシーン", ...}]
```

#### 作風データセットビルダー

全キャラクターのコアフォルダイラストを Gemini Vision で分析し、
原典作風の共通傾向を `_ideas/form_common_datasets/Works_NumberTales.json` に保存する。
このデータは生成プロンプトに自動注入されて再現性を高める。

```bash
# まず dry-run で分析対象を確認
python scripts/build_style_dataset.py --dry-run

# 実行（最大 30 キャラクターを分析、約 45 秒〜）
python scripts/build_style_dataset.py

# 分析数を絞る（API コスト節約）
python scripts/build_style_dataset.py --max-chars 10
```

| フラグ | 既定値 | 説明 |
|---|---|---|
| `--form` | corefolder | 分析形態 |
| `--max-chars` | 30 | 最大分析キャラクター数 |
| `--output` | `_ideas/form_common_datasets/Works_NumberTales.json` | 出力先 |
| `--dry-run` | false | 対象一覧のみ表示 (API 未呼び出し) |
| `--sleep` | 1.5 | キャラクター間の待機秒 |

### 0-2. テキスト生成パイプライン

GPT-4o でプライマリ生成 → Gemini でクロスレビュー・改善。

```bash
# シーン文章 (創作向け)
python -m src.pipeline.text_pipeline --badge 57 --mode scene \
    --prompt "図書館で先輩と本を読んでいるシーン"

# キャラクター紹介・外見描写 (Wiki/DB 向け)
python -m src.pipeline.text_pipeline --badge 57 --mode description

# イラストキャプション (100文字以内)
python -m src.pipeline.text_pipeline --badge 57 --mode caption \
    --prompt "夕暮れの研究所テラスでたたずむシーン"
```

必要な環境変数 (`.env`):

| 変数 | 用途 |
|---|---|
| `GEMINI_API_KEY` | Gemini 画像生成（送り先を `gemini` にしたとき） + Gemini テキスト + 自然文パーサー + シーン自動生成 (Stage 1) |
| `GENERATORS_IMAGE_PROVIDER` | ラフ・清書・修正の画像の送り先。`openai`（既定）か `gemini`。下の「画像の送り先」を参照 |
| `OPENAI_API_KEY` | 画像生成（既定の送り先） + GPT-4o (Stage 1 プロンプト加工・自然文パーサー・Stage 4 違反分析) |
| `FIREFLY_CLIENT_ID` / `FIREFLY_CLIENT_SECRET` | Adobe IMS 認証 (Lightroom/Photoshop API 共通、Stage 3 構図ガイド用) |
| `ADOBE_STORAGE_TYPE` | Adobe 非Firefly ストレージ: `local` (PIL fallback, デフォルト) / `dropbox` / `s3` |
| `CANVA_ACCESS_TOKEN` | Canva フィニッシング (Stage 5、`--skip-canva` で不要) |
| `GEMINI_TEXT_MODEL` | Gemini テキストモデル (デフォルト: `gemini-2.5-flash-lite`) |
| `GPT_MODEL` | OpenAI テキストモデル (デフォルト: `gpt-4o`、Stage 1/4 で使用) |
| `OPENAI_CORRECTION_MODEL` | 送り先が OpenAI のときに Stage 4 の部分修正で使う画像編集モデル。空欄なら `gpt-image-2.6-sunburst`。gpt-image 以外の値なら部分修正は Gemini。画像編集の失敗時と重い違反の描き直しは `GENERATORS_IMAGE_PROVIDER` に従う |

> **Adobe 非 Firefly について**: `ADOBE_STORAGE_TYPE=local`（デフォルト）の場合、
> Lightroom/Photoshop API の代わりに Pillow でローカル処理する (Stage 3 構図ガイド)。
> クラウド API を有効にする場合は `ADOBE_STORAGE_TYPE=dropbox` 等を設定のうえ、
> `ADOBE_INPUT_URL_1` / `ADOBE_OUTPUT_URL_1` に presigned URL を指定する。

> Stage 4 の違反分析には `OPENAI_API_KEY` が必要です。検査できなかったラフは「未確認」として記録し、
> 清書候補から除外します。単体で候補がゼロ、または合同でいずれかの人物の候補がゼロなら、Stage 5 の前で終了します。
> Stage 4 では同じ画像で1回だけ聞き直せます。出力上限に達した場合は500から1500トークンに広げ、検査を拒否された場合は創作イラストの品質検査であることを補足します。
> `--correction-mode stage3` では形状の重い誤りがあるラフを再生成し、再検査に合格した代替画像を清書候補にします。左右だけの誤りは部分修正し、構図が保たれたか比較します。修正に失敗したラフは差し戻し、候補は検査済みで指摘の少ない順に選びます。分割 CLI は差し戻しが残った人物の `stage4` を再実行できます。
>
> Stage 5 は、公式設定画と Stage 4 の残存指摘を利用します。清書の作風と配色は公式画像から取ります。清書はラフの線と塗りを写すため（2026-12-02 に本番を GPT で見比べた結果）、Stage 4 のラフ候補を人物ごとにまとめて公式画像と比べ、作風を採点します（VisionReview の `beauty_review.style`。点は人物の描き方だけ）。3 点以上のラフ（合同は単体レンダー）は色付きのまま描き込みも渡し、2 点以下は色を抜いた白黒にして形・構図・ポーズだけを渡します。採点できなければ色付きで渡します。構図ガイドは採点せず白黒です。採点は `stage5_final/synth/style_gate.json`（合同は `stage5_final/style_gate.json`）と、`pipeline_summary.json`・コネクタの結果・`numbertales_get_run_logs` の `style_gate` に残します。ラフの選択は Stage 4 の並びのままで、作風の点では並べ替えません。単体は白黒のラフを公式参照の後ろに、合同は各キャラクターの公式の全体図をレンダーの後ろに添付します。合同では人物ごとの検査に加えて識別要素の取り違えと配色を見ます。配色は検査を通った単体レンダーを使い、人物別に不足する場合は該当形態の公式設定画を使います。描き直しは検査が完了し、全体の指摘が減り、人物ごとに各種類の指摘が増えた箇所がない場合に採用します。描き直しが 1 回採用されなかったら、同じ実行の残りの清書は描き直さず、指摘を記録に残します（左右の部分修正は続けます。2026-12-02〜03 の本番 8 実行では描き直し 18 回がすべて不採用で、Gemini の呼び出しと所要時間だけが増えていました）。尾の本数の指摘は記録に残しますが、それだけでは描き直しません（ほかの指摘で描き直すときは、尾の本数の指摘も一緒に渡します。2026-12-03 の 58 の本番実行では、検査・目隠しの数え上げ・Tripo が 9 本で一致し、描き直しても 9 本のままでした。尾の色・形・配置の指摘、区分が体数・番号などの指摘、本数と一緒に色・形や尾以外の部位・小物（耳・髪・手指・翼・首輪・番号など）を述べた指摘は本数の指摘に数えず、描き直しの対象に残します。本数の指摘に数えるのは、どの句も、尾・本数・束構成・正典や検査対象・上中下段・数（「9 本」「2 束」）に過不足の言い回し（「しかない」「足りない」「多い」「一致しない」など）がこの順で続く決まった形で書かれた指摘だけです。「ベルトが 1 本余分」「ひもが 1 本多い」「1 本だけたれている」「9 本とも上段ではなく下段に描かれている」「上段の 1 本が下段にある」のように、この形に合わない句が 1 つでもあれば描き直しの対象に残します）。指摘が左右の反転だけなら部分修正だけを、ほかの指摘もあれば描き直しのあとに、採用中の清書に残った左右の反転を部分修正します。部分修正は、位置と文字の向きが正しく構図も保たれたものを採用します。清書の参照にする Stage 4 のラフは、左右の反転が残るものを後ろへ回し、そのうえで指摘の少ない順に選びます（左右の反転はラフから清書へ写り、描き直しで直りにくいため）。[出力とログ](output-and-logs.md#6-パイプライン固有のディレクトリ構造)

---

## 画像の送り先

パイプライン（ラフ・清書・修正・軽い加筆・3段）の画像は、既定で OpenAI の `images.edit` に送る
（`OPENAI_REFERENCE_MODEL`、品質 `OPENAI_REFERENCE_QUALITY`、1024x1024。参照が無いときは `images.generate`）。
`GENERATORS_IMAGE_PROVIDER=gemini` を指定すると Stage 4 の部分修正も Gemini に戻る。
実行前には `dry_run` の `image_backends` で各工程の送り先を、3段では `three_stage.expected_calls` で送り先別の画像呼び出しの目安を確認できる。

- 参照の集め方と役割ラベルは送り先によらず同じ。OpenAI には `Image N（参照N）: 役割` の一覧を指示の先頭に足して送り、入力画像は 16 枚まで。
- OpenAI には描き足しを禁じる指示を足し、ラフ・起点画像があるときはポーズと表情を保つ指示も足す。
- ラフ・起点画像と尾の部位図を一緒に添付するときは、送り先によらず尾の形の基準を部位図にする指示を足す。
- `python -m src.gemini.generate` と `batch_generate --provider gemini` は Gemini に送る。単体のラフだけ Gemini に送る場合は `--rough-provider gemini`（MCP では `rough_provider="gemini"`）を指定する。
- `GEMINI_MAX_IMAGE_CALLS_PER_RUN` は Gemini と OpenAI の画像生成で共通の上限。実績は `gemini_usage` と `openai_usage` に送り先別で記録する。

### 送る画像の照合

公式 DB（creations-db）の画像と公開 URL は、送る直前に CreationsAI の許可済み索引（`ai-dataset/image-index.json`）と照合し、
載っていない画像は、添付とプロンプトのURLから除く（`src/utils/reference_allowlist.py`）。構図ガイドは加工前に元画像を照合する。索引が読めなければ DB の画像は送らない。
生成したラフ、依頼者の入力画像、`NT_ORIGIN_REFS_DIR` / `NT_VRM_STYLE_REFS_DIR` の指定画像は DB の外なので照合しない。

---

## 1. 共通フラグ一覧

3 スクリプト (`gemini` / `openai dalle` / `batch_generate`) 共通で使えるフラグ。

| フラグ          | 必須       | 型 / 既定値                                     | 役割                                                                   |
| --------------- | ---------- | ----------------------------------------------- | ---------------------------------------------------------------------- |
| `--badge`         | ○ (single) | int / str                                       | キャラクターのバッジ (例: `57` / `2B` / `SAR-EZ1`)。`batch_generate` では `--nums "15,22,57"` |
| `--form`        | ―          | `corefolder` / `humanoid` (default: corefolder) | 描画する形態 (NumberTales 以外の作品は常に `humanoid` 扱い)                |
| `--work`        | ―          | `#Works_NumberTales`                            | 作品キー。作品コード付きのバッジ (`SAR-EZ1`) を渡した場合はコードから決まる |
| `--out`         | ―          | None                                            | 出力ベース。省略時は env `OUTPUT_BASE_DIR` → `output`                  |
| `--scene`       | ―          | `""`                                            | シーン/ポーズ説明 (プロンプト末尾 `[シーン・追加要望]` に追加)         |
| `--style`       | ―          | `""`                                            | 作風ヒント (例: `"watercolor"`, `"pixel art"`)                         |
| `--composition` | ―          | `""`                                            | 構図ヒント (例: `"bust shot"`, `"low angle, full body"`)               |
| `--background`  | ―          | `""`                                            | 背景ヒント (例: `"white background"`, `"sunset library"`)              |

i2i 用フラグ (`--iterate-from` / `--revisions`) は [`usage-iterate.md`](usage-iterate.md) を参照。
`batch_generate` には **意図的に追加していない** (i2i は単発実行専用)。

### 1-1. AI 学習/生成オプトアウト・ゲート (軸判別 fail-closed・既定 ON)

各生成入口 (`gemini` / `openai` / `adobe` / `sdxl` / `batch_generate` / `image_pipeline` / `text_pipeline`) は
`find_character()` 直後に **manifest の `ai_training.{allowed, reason}` を「読むだけ」の軸判別ゲート**
(`apply_generation_gate`) を通す。判定の正典は上流 `_creations-ai/scripts/lib/policy.js` にあり src では再実装しない。

| 軸 | 該当フラグ (上流) | 画像 / テキスト生成 | ロールプレイ (`src.roleplay`) |
| --- | --- | --- | --- |
| **権利軸** | `AI_Optout` / `DB_Hidden` / `Works_Hidden` / `isPrivate` / `_Secondaries` カテゴリ別 `AI_Optout` | **拒否** (skip) | **拒否** |
| **充填軸** | `AI_Unready` (= 制作途中。例: `10-alt`) | 画像は**拒否**、テキストは警告のうえ許可 | **拒否** (最厳格) |
| 許可 | 上記いずれも非該当 | 生成 | 生成 |

- 未知の理由文は保守的に権利軸 (拒否) 扱い。判定は `run_meta.json` の `ai_training_gate` に記録される。
- 画像生成は `ai_training.allowed` が true と明示されたレコードだけを通す（欠落も拒否）。
- `AI_OPTOUT_ENFORCE=0` で一時無効化できるのはテキストとロールプレイだけ。画像生成では切れない。
- ロールプレイプロンプト消費 (`src.roleplay.export`) は [`usage-roleplay.md`](usage-roleplay.md) を参照。

### 1-2. ガイドラインの禁止事項 (内容面の制限)

`_creations-ai/ai-dataset/policy.json` に `content_policy`（原著作者の二次創作ガイドラインの「違反行為」と「OK/NG リスト」の
機械可読版。CreationsAI が上流の `ai_content_policy.json` から出力）があれば、キャラクターの作品について次の 4 か所で使う。
線引きは上流の宣言をそのまま使い、src では持たない（`src/utils/content_policy.py`）。`content_policy` が無い版では何もしない。

| 使う場所 | 内容 |
| --- | --- |
| 生成前の判定 | パイプライン（単体・合同・軽い加筆）で、依頼の内容（場面〈自動生成も含む〉・画風・構図・背景・衣装・曖昧フィールドの指定・修正指示・入力画像の説明）が制限に当たるかを、画像を生成する前に LLM へ 1 回判定させる。当たる、または判定できなければ `status: failed` で止める |
| プロンプト | `gemini.generate_image` / `openai.generate_image_dalle` のプロンプトに `[原著作者のガイドライン]`（共通の違反行為と、その作品で描かない表現）を足す。パイプラインの全段がここを通る |
| 検査 | Stage 4 の検査・修正後の再検査と Stage 5 の清書の検査で、違反行為や描かない表現に当たる描写を `禁止事項: 〜` として違反に数えさせる。軽い加筆は加筆後の画像を禁止事項だけ検査する（Vision を 1 回呼ぶ） |
| 出力の判断 | 内容の判定（下表）が `clear` か `no_policy` の画像だけを完成画像として外へ出す。`partial` の実行でも、禁止事項が残る画像と内容を検査できなかった画像は Canva・Tripo・MCP のリンク・GCS の記録に渡さない |
| 記録 | `pipeline_summary.json` の `content_screening` / `content_review` / `stage5_withheld`、各生成の `run_meta.json` の `content_restrictions`、dry_run の `characters[].content_restrictions` |

内容の判定は、品質の指摘（配色・欠落・尾数など）と分けて画像ごとに 1 つ付ける（`src/utils/content_policy.py` の `verdict`）。

| 判定 | 意味 | 外へ出すか |
| --- | --- | --- |
| `clear` | 検査を終え、禁止事項に当たる描写が無い | 出す（品質の指摘は残して出す） |
| `violation` | 禁止事項に当たる描写が残る | 出さない |
| `unchecked` | 検査が拒否・失敗・未実行で、内容を確かめられていない | 出さない |
| `no_policy` | 上流に `content_policy` の宣言が無い版。検査済みではないことを示す | 出す（従来どおり） |

- Stage 4 で、修正後の再検査に `禁止事項: 〜` が残る画像は清書候補にせず `stage4_paths.content_blocked` に残し、元ラフを `needs_regen` に回す。品質だけの指摘は従来どおり候補に残す。
- Stage 3 のラフと合同の構図ラフは内容を検査する前の画像なので、MCP はリンクを返さない（画像はローカルとログには残る）。

- 禁止（`prohibited`）は常に描かない。許可が必要（`permit_required`）と、注釈で条件が決まる項目（`see_notes`）は既定で禁止と同じに扱う。
- 「思想／政治／宗教への関与」は、特定の立場や信仰の宣伝・勧誘・強制など、描写に含まれる過剰な関与で判定する。趣味や娯楽としてのタロット占いは通常の創作場面として扱う。この判断基準を生成前の判定、描画指示、画像検査で共有する。
- 原著作者の許可を得た項目だけ `--permit 項目名`（日本語か英語の項目名。繰り返して指定。MCP は `permits`）で外す。
  禁止の項目や、描く作品に無い項目はエラー。許可を推測で足さない。
- 許可は `対象:項目名` で作品かキャラクターに限れる。対象は作品キー（`#Works_NumberTales`）・作品コード（`NTS`）・
  `作品コード-バッジ`（`NTS-78`）。対象付きの許可は、その作品・キャラクターの制限だけを外し、同じ絵のほかの人物の制限は残す。
  対象の無い旧形式は、その項目が要許可の作品が 1 つならその作品の全員に効く（従来どおり）。作品をまたぐ合同で 2 つ以上の
  作品が要許可にしている項目は、どの作品の許可か分からないのでエラーにする（`NTS:項目名` のように対象を付ける）。
- CreationsAI が上流の説明（`items[].detail_ja`・違反行為の `detail_ja`）と条件の注釈（`notes[].kind: condition`、
  項目と列の注釈の参照）を出す版では、生成前の判定・プロンプト・画像の検査に同じ文面で添える。案内の注釈（`guidance`）は添えない。
- `content_screening` と `content_review` の `policy` に、判定に使ったポリシーの版（`generated_at` / `source_commit` /
  `guideline_updated`）を残す。
- 生成経路ごとの扱い:

  | 経路 | 生成前の判定・`--permit` | プロンプト | 画像の内容判定 |
  | --- | --- | --- | --- |
  | 通しのパイプライン（単体・合同） | あり | あり | Stage 4/5 で検査し、`clear` / `no_policy` だけ出す |
  | 軽い加筆（`--quick`） | あり | あり | 加筆後の画像を禁止事項だけ検査する |
  | 分割 CLI（`stage_cli`） | `stage1` で行い、`pipeline_state.json` に `content_screening` と `permits` を残す。以降の stage も同じ許可を当てる | あり | 通しと同じ（`stage5.stage5_content` / `stage5.stage5_withheld`） |
  | 単体プロバイダの CLI（`src.gemini.generate` / `src.openai.generate`）・バッチ | なし | あり | 検査しない。`run_meta.json` の `content_review` に `unchecked`（宣言が無い版は `no_policy`）を残す。外へ出す前にパイプラインを通すこと |
  | `adobe` / `sdxl`・テキスト生成（`text_pipeline`） | なし | なし | 未対応 |

- 入力画像（`--images`・MCP の `images`・改稿の起点）は、生成前の判定では添えた説明（`note`）だけを見る。画像そのものの内容は、それを元にした出力を Stage 4/5（軽い加筆は加筆後の検査）で判定する。
- `_creations-ai` に `content_policy` が無い版では、どの経路も判定を `no_policy` として記録し、従来どおり出力する（検査済みとは扱わない）。

---

## 2. Gemini — `src.gemini.generate`

### コマンド

```powershell
python -m src.gemini.generate --badge 57 --form corefolder [オプション]
```

### Gemini 専用フラグ

| フラグ    | 既定値 | 役割            |
| --------- | ------ | --------------- |
| `--count` | 1      | 生成枚数 (1〜4) |

### 動作モード

1. **参照画像あり** (`ai_hints.*.reference_images` または DB レコード `images` が解決できる場合)
   → `gemini-3.1-flash-image` モデルで `generate_content` + `Part.from_bytes` を使う i2i 風生成。
     参照 URL は実バイトを DL してから添付する (Gemini サーバーが任意 URL を直接 fetch できないため)。
2. **参照画像なし**
   → 同じ画像モデルの `generate_content` を使う純テキスト→画像生成。

参照モデルは `GEMINI_REFERENCE_MODEL` (env) で上書き可能。

### 使用例

```powershell
# シンプルな単発生成 (corefolder)
python -m src.gemini.generate --badge 57

# humanoid を 2 枚生成
python -m src.gemini.generate --badge 57 --form humanoid --count 2

# シーン+作風+構図+背景を全部指定
python -m src.gemini.generate --badge 22 --form humanoid `
  --scene "天文台で星図を見ているシーン" `
  --style "soft watercolor with starry highlights" `
  --composition "three quarter view, waist up" `
  --background "domed observatory at night"

# 出力先を一時的に変える
python -m src.gemini.generate --badge 49 --out "C:\tmp\gen-test"
```

---

## 3. OpenAI — `src.openai.generate`

OpenAI スクリプトは **2 モード** ある。`--mode` で切替 (デフォルト `dalle`)。

### 3-1. `--mode dalle` (画像生成)

```powershell
python -m src.openai.generate --badge 57 --form corefolder [オプション]
```

#### OpenAI dalle 専用フラグ

| フラグ   | 既定値      | 役割                                             |
| -------- | ----------- | ------------------------------------------------ |
| `--size` | `1024x1024` | `1024x1024` / `1792x1024` / `1024x1792` から選択 |
| `--mode` | `dalle`     | `dalle` or `prompt-assist`                       |

#### モデル選択ロジック

- 単体 CLI では `.env` の `DALLE_MODEL` に対応するモデル（例 `gpt-image-2.6-sunburst`）を指定する。
- モデルが `gpt-image-` 系で **ローカル参照画像が 1 枚以上ある** 場合、自動的に `images.edit` 経由 (i2i) で投入される。
  - 添付した画像ごとに `Image N: 役割`（修正対象・公式の設定画・番号や尾などの部位図）をプロンプトの先頭へ付ける。番号は実際に添付した並びで振り、読めずに外した画像は数えない。Stage 4 の部分修正も同じ。
  - 修正対象の画像が読めないときは失敗として記録し、どちらのプロバイダーでも部分修正を実行しない。OpenAI の API エラーに対する Stage 4 の Gemini フォールバックは、有効な起点画像があるときに使う。
  - 起点画像が無ければ `images.generate` (純テキスト→画像) にフォールバック。
- `OPENAI_IMAGE_QUALITY`:
  - GPT Image 2.6 は `auto` / `low` / `medium` / `high` / `xhigh` / `max` に対応する。`standard` は単体 CLI で `medium` に読み替える。

#### 使用例

```powershell
# 基本
python -m src.openai.generate --badge 57 --form corefolder

# サイズ変更 + シーン指定
python -m src.openai.generate --badge 73 --form humanoid `
  --size 1024x1792 --scene "工房の作業机に向かう様子"
```

### 3-2. `--mode prompt-assist` (GPT-4o プロンプト改善提案)

API キーで GPT-4o (env `GPT_MODEL`) を呼び、現状のプロンプトに対する改善案を **テキストで** 返してもらうモード。
画像は生成しない。

```powershell
python -m src.openai.generate --badge 57 --mode prompt-assist `
  --scene "図書館で本を読んでいるシーン"
```

出力先は `output/.../{ts}_openai_{form}_num{NNN}_prompt-assist/` で、
通常の `prompt.txt` / `run_meta.json` / `notes.md` に加えて `gpt_response.md` も保存される。

---

## 3.5 Adobe Firefly / Canva プロバイダ

ローカル CLI から API で動かす追加プロバイダ。Claude(Cowork) 経由の対話的連携は
[`usage-mcp-canva-adobe.md`](usage-mcp-canva-adobe.md) を参照 (2 ルートの使い分けはそちらに整理)。

### 3-5-1. Adobe 非 Firefly — `src.adobe.image_ops` (構図ガイド生成)

Firefly での text-to-image **ではなく**、Adobe Lightroom / Photoshop API で
DB 参照画像を加工して構図ガイドを作成するモジュール。
パイプライン Stage 3 から内部的に呼び出されるほか、単体実行も可能。

```bash
# 単体で構図ガイド確認
python -m src.adobe.image_ops --badge 57 --form corefolder \
    --scene "図書館で本を読んでいるシーン" --background "図書館" --out output/test_guide
```

| env                     | 役割                                          |
| ----------------------- | --------------------------------------------- |
| `FIREFLY_CLIENT_ID`     | IMS 認証 Client ID (Lightroom/Photoshop 共通) |
| `FIREFLY_CLIENT_SECRET` | IMS 認証 Client Secret                        |
| `ADOBE_STORAGE_TYPE`    | `local` (PIL fallback) / `dropbox` / `s3`     |

出力は指定 `--out` 配下に `num{NNN}_{form}_composition_guide_NN.png`。

> **Firefly 単体生成スクリプト** (`src.adobe.generate`) は引き続き単独プロバイダとして使用可能。
> ただしパイプライン Stage 2 では使用しない（Adobe の役割を非 Firefly 構図ガイドに変更済み）。

```bash
# Firefly 単体 (パイプライン外で使う場合)
python -m src.adobe.generate --badge 57 --form corefolder --count 1 --dry-run
```

通常の単体・合同では清書を標準でCanvaに書き出す。認証未設定、HTTP 402・429の利用制限、書き出しの失敗（アクセストークンの期限切れなど）では元の清書を返し、理由を `pipeline_summary.json` の `stage5_canva_skipped` に残す。今回だけ省くには `--skip-canva` を使う。分割CLIの `stage5` も `--skip-canva` と `--no-tripo-check` を受け付ける。

### 3-5-2. Canva — `src.canva.generate` (デザイン化・書き出し)

**Canva Connect API にテキスト→画像生成は無い**ため、すでに生成済みの画像を入力に取り、
Canva へアップロード → デザイン作成 → PNG/JPG/PDF 書き出しする **後段ツール**。`--from-image` が必須。

```bash
# Gemini 出力を Canva デザイン化して書き出す
python -m src.canva.generate --badge 57 --form corefolder \
    --from-image output/20260615/20260615_06/20260615_060000_gemini_corefolder_num057/num057_corefolder_01.png

# 予定確認だけ (課金ゼロ)
python -m src.canva.generate --badge 57 --from-image <path> --dry-run
```

| env                  | 役割                                  |
| -------------------- | ------------------------------------- |
| `CANVA_ACCESS_TOKEN` | Canva Connect の user OAuth トークン  |
| `CANVA_EXPORT_FORMAT`| 書き出し形式 (`png`/`jpg`/`pdf`)      |

| Canva 専用フラグ | 役割                              |
| ---------------- | --------------------------------- |
| `--from-image`   | (必須) Canva に取り込む画像のパス |
| `--title`        | Canva デザインのタイトル          |

出力は `output/.../{ts}_canva_{form}_num{NNN}/num{NNN}_{form}_canva_NN.png`。

> Canva で「新規生成」したい場合は MCP ワークフロー ([`usage-mcp-canva-adobe.md`](usage-mcp-canva-adobe.md)) を使う。

### 3-5-3. SDXL + 作風LoRA — `src.sdxl.generate` (B案・GCE VM SSH バッチ)

Illustrious-XL v0.1 + コアフォルダ作風LoRA (`nt-corefolder-v1-000004.safetensors`, エポック4) で
ラフを生成するプロバイダ。推論は GCE VM `lora-l4-trial` 上で行い、gcloud ssh/scp で結果を回収する。
計画書: `_ideas/sdxl-provider-plan-v1.md`

```powershell
# dry-run (gcloud コマンド列の確認のみ・VM 操作なし・課金ゼロ)
python -m src.sdxl.generate --badge 57 --form corefolder --count 2 --dry-run

# 本番 (VM 起動を伴う = スポットL4課金。事前に RUN 予定を共有すること)
python -m src.sdxl.generate --badge 57 --form corefolder --count 3 `
    --scene-tags "reading a book, library"
```

| env | 役割 |
| --- | --- |
| `SDXL_GCP_PROJECT` | GCP プロジェクト (未設定なら gcloud の既定のプロジェクト) |
| `SDXL_VM_NAME` / `SDXL_VM_ZONE` | 推論 VM (default: `lora-l4-trial` / `asia-east1-b`) |
| `SDXL_REMOTE_WORKDIR` | VM 上の作業ディレクトリ (default: `/home/s-chi/sdxl-infer`) |
| `SDXL_REMOTE_BASE_MODEL` | (必須) VM 上の Illustrious-XL チェックポイント絶対パス |
| `SDXL_REMOTE_LORA` | (必須) VM 上の LoRA 重み絶対パス |
| `SDXL_LORA_SCALE` | LoRA 適用強度 (default: `0.8`) |
| `SDXL_REMOTE_PYTHON` | 推論に使う VM 上の python (default: `python3`)。diffusers/peft 入りの venv 絶対パスを推奨 (例: `/home/s-chi/sd-scripts/venv/bin/python`) |

| SDXL 専用フラグ | 役割 |
| --- | --- |
| `--scene-tags` | シーンのタグ列 (英語推奨。WD14 タグ体系) |
| `--seed` | 乱数シード固定 |
| `--keep-vm` | 生成後に VM を停止しない (連続実行用・課金継続注意) |
| `--dry-run` | gcloud コマンド表示のみ (課金ゼロ) |

- プロンプトは `src/sdxl/prompt_map.py` が「trigger word (`nt-corefolder`) + 既定タグ +
  DB 定義色タグ (ColorPalette → `yellow arms` 等へ自動変換) + シーンタグ」に変換する。
- 生成後は VM を**自動停止**する (失敗時は手動停止コマンドを警告表示)。
- v1 は `corefolder` 形態のみ (humanoid の作風LoRAは未学習)。
- VM 側前提スクリプト: `scripts/sdxl_vm/infer_sdxl_lora.py` (client が自動転送)。
- **VM 初回セットアップ (一度きり)**: 推論は diffusers + peft が必要。kohya 学習環境の venv
  (`/home/s-chi/sd-scripts/venv`) に torch/diffusers が同居しているので、これを
  `SDXL_REMOTE_PYTHON` に指定して流用する。venv に peft が無い場合は一度だけ
  `<venv>/bin/python -m pip install peft` を実行する (2026-07-15 に `peft 0.19.1` 導入済み)。
  システムの `python3` には diffusers が無いため、既定のままだと `ModuleNotFoundError` になる。

**パイプライン統合 (`--rough-provider sdxl-guide`)**: `src.pipeline.image_pipeline` に
`--rough-provider {auto|gemini|sdxl-guide}` を用意 (既定 `auto` は `GENERATORS_IMAGE_PROVIDER` に従う)。
`sdxl-guide` は SDXL でコアフォルダの **アタリ(構図/作風の下敷き)** を生成し、Gemini ラフの
追加参照 (`extra_ref_locals`) として渡す。個体の色・番号・固有アクセサリなどの正確性は
Gemini + DB 公式参照が担い、SDXL アタリは構図/作風の下敷きに徹する。

- SDXL アタリ自体は `stage3_rough/sdxl_guide/` に保存され、**Stage 4 (違反修正) / Stage 5 (合成) には流さない**
  (個体を描き分けられない SDXL が最終画の作風アンカーに化けるのを防ぐ)。
- Adobe 構図ガイド (PIL/Lightroom) も同じ追加参照チャネルで Gemini に渡る。
- 旧 `--rough-provider {sdxl|both}` (併走ピア) は非推奨。指定すると警告のうえ `sdxl-guide` に読み替える。
- 合同生成 (`--nums`) は未対応 (gemini 固定)。

```powershell
# アタリ式: SDXL のコアフォルダアタリを Gemini ラフの構図参照に使う
python -m src.pipeline.image_pipeline --badge 57 --form corefolder `
    --scene "図書館で本を読んでいるシーン" --rough-provider sdxl-guide --skip-canva
```

> `python -m src.sdxl.generate` (単体) は raw アタリを直接得る用途 (「コアフォルダはどんな見た目か」の
> ベース組み立て) として据え置き。パイプラインの個体生成に組み込むときは `--rough-provider sdxl-guide` を使う。

---

## 4. バッチ実行 — `src.batch_generate`

複数キャラクター × 形態 × プロバイダを順番に流すラッパー。

### コマンド

```powershell
python -m src.batch_generate --nums 15,22,49,57 --forms both --provider both [オプション]
```

### バッチ専用フラグ

| フラグ               | 既定値      | 役割                                                                         |
| -------------------- | ----------- | ---------------------------------------------------------------------------- |
| `--nums`             | (必須)      | カンマ区切りキャラ番号 (例: `15,22,49,57`)                                   |
| `--forms`            | `both`      | `corefolder` / `humanoid` / `both`                                           |
| `--provider`         | `gemini`    | `gemini` / `openai` / `adobe` / `canva` / `both` / `all` (both=gemini+openai, all=+adobe) |
| `--count`            | 1           | Gemini のみに有効                                                            |
| `--size`             | `1024x1024` | OpenAI のみに有効                                                            |
| `--sleep`            | `0.0`       | 各実行間に挟む秒数 (rate-limit 回避用)                                       |
| `--no-skip-no-hints` | OFF         | デフォルトでは ai_hints が無い形態は自動 skip。これを付けると強制実行        |
| `--dry-run`          | OFF         | 実 API を呼ばずに RUN/SKIP 予定と capability だけ出力。 **本番前に必ず実行** |

`--scene` / `--style` / `--composition` / `--background` も使え、 **全実行に同じ値が共通で差し込まれる**。

### 推奨ワークフロー

```powershell
# 1. 必ず dry-run で RUN/SKIP 件数と各キャラの capability を確認
python -m src.batch_generate --nums 15,22,49,57 --forms both --provider both --dry-run

# 2. 問題なければ本実行 (課金発生)
python -m src.batch_generate --nums 15,22,49,57 --forms both --provider both

# 3. rate-limit が心配なら間隔をあける
python -m src.batch_generate --nums 15,22,49,57 --forms both --provider both --sleep 1.5
```

### 出力

実行ごとに通常通り `output/{YYYYMMDD}/{ts}_{provider}_{form}_num{NNN}/` が切られる。
バッチ自体に専用のサマリ JSON は出ないが、最後にコンソールへ `BATCH SUMMARY` (total / ok / skipped / failed の件数) が表示される。

---

## 5. プロンプトの内部構造

`src.utils.dataset.build_dalle_prompt` / `build_gemini_prompt` が組み立てる本文の主要ブロックと、Stage 2 後に加わる尾の要点。

| 順序 | ブロック名                                            | 内容                                                                                                          | 出典フィールド                                                                 |
| ---- | ----------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ |
| 0    | **`[画像内テキスト規則]`**             | 資料の説明文・注釈・署名は禁止。公式番号・紋章・衣装文字は例外として字形と指定位置を再現し、汎用フォントへ置換しない | (固定文、`build_gemini_prompt` 先頭 + `gemini/generate.py` 末尾サフィックスで二重適用) |
| 1    | 導入文                                                | 「このキャラクターを描いてください」「同じキャラクターを別ポーズで〜」                                        | (固定文)                                                                       |
| 1.4  | `[入力画像の扱い]` (入力画像があるときのみ) | 依頼者が渡した画像の役割ごとの使い方。外見は公式の参照画像と設定資料を正とする。詳細は [`usage-iterate.md`](usage-iterate.md) | `--images` |
| 1.6  | `[作者指定の設計メモ]` (`--design-brief` 指定時のみ) | 原作者がその実行のために書いた設計メモ。DB の外見記述が無い部分は、これを外見の正典とする。書かれていない名前・文字・紋章は足さない。`[DB部位別仕様]` の直前に置き、Stage 2 の観察と Stage 4 の検査にも同じ文面を渡す | `--design-brief` |
| 1.5  | `[修正指示]` (i2i 時のみ)                             | iterate-from の修正項目を最優先で適用させる。詳細は [`usage-iterate.md`](usage-iterate.md)                    | `--revisions`                                                                  |
| 2    | `[参照画像]` / `[参照画像URL]` / `[参照画像ローカル]` | URL とローカル添付の存在告知 (尾構造参考画像 `images.tails_unit` も含む。humanoid は全体図の枠、corefolder は 2026-11-22 から部位図の枠で渡す)                       | `ai_hints.*.reference_images`, レコード `images`（`concept`/`corefolder`/`humanoid`/`arts`/`design_alt`/`catalog`/`tails_unit`）および `AppearanceDetail[].img_PNGName` |
| 2.5  | `[参照N｜役割]` (API 送信時・各画像の直前)             | 添付画像ごとに「起点画像（前回生成）」「下絵・ラフ」「公式原典」の役割ラベルをテキストパートとして挟む。原典以外の配色・崩れ・蛇足を引き継がせないための明示。Stage 5 の清書では、白黒で渡したラフ・レンダー・構図ガイドを「白黒」と明記し、色付きで渡したものには描き込みを借りる旨を書き、合同では各キャラクターの「公式画像: 作風・線・塗り・配色の正典」を添える | `gemini/generate.py` の `REF_LABEL_*` / `extra_ref_label` (プロンプト本文ではなく `contents` に差し込む) |
| 3    | `[素体特徴]`                                          | 不変特徴 (耳・尻尾・髪色・瞳色)                                                                               | `ai_hints.common.immutable_traits` / `identity_tags`                           |
| 4    | `[今回の姿]`                                          | 現在形態のタグ（未収録時のみ旧自然文記述） | `ai_hints.forms.{form}.ai_tags` → `natural_language_description` |
| 5    | **`[番号印字仕様 (必須・最優先)]`**                   | 番号の位置・個数・色・原典の字形（線幅・間隔・切れ目・装飾）を保持。NumberTales のみ（他作品は出さない）。`Num` が数字だけでないレコード（`2-alt` など）では、識別子を番号として渡さず、「表記は原典指定のとおり。識別子は描かない」と指定する。番号の表示箇所が原典で別の形態にだけある子（58・85・333。番号が人型の衣装にだけ付く）は、その形態では「番号を描かない」と指定し、`[形態固定ルール]` と Stage 4 の維持項目からも番号を外す。原典が「この形態では番号の印字なし」と宣言している子（29・58・85・92・333 のコアフォルダ。位置・色・表記を持たない NumberMark の行）も同じ扱い | AppearanceDetail の NumberMark / identity_tags / immutable_traits / ai_tags（未収録時は outfit_features / silhouette_notes）から抽出 |
| 6    | `[形態固定ルール]`                                    | 形態固有の immutable_constraints / 形態共通データセット (`required_shape_keywords[]`)。NumberTales 以外は共通の文言で、`race_profiles.<RaceType>.form_lock` があればそれに置き換える | `Works_NumberTales.json` + `ai_hints.forms.{form}.immutable_constraints` / `Works_{Work}.json` の `race_profiles` |
| 6.8  | **`[配色仕様 (DB実測値・遵守すること)]`**             | 作者が設定画に描いたカラーチップ由来の HEX を Role (主色/補助色/差し色/副色) 別に列挙し、`AppliesTo` の適用部位を併記 (例: `- 主色 #E8F152 : arm, foot`)。参照画像と矛盾して見える場合は参照画像を優先させる | `db_record.ColorPalette` / `data.ColorPalette`（不在時は `ai_hints.common.palette_priority` へフォールバック） |
| 7    | `[現在形態の重点要素]`                                | `ai_tags` 未収録時のみ旧 `outfit_features` / `silhouette_notes` を提示 | `ai_hints.forms.{form}.outfit_features` / `silhouette_notes` |
| 8    | `[禁止語]` / negative                                 | 形態共通データセットの `disallow_cross_form_keywords[]` + `negative_keywords`                                 | `Works_NumberTales.json` + `ai_hints.forms.{form}.negative_keywords`           |
| 6.5  | `[形態共通データセット]`                              | 形態定義・シルエット要約・共通装備 + **DB原典/識別モチーフ(en)** (両形態) / **DB原典/尾の構造(en)・尾の立体解釈(en)（サソリ型のみ）・種別・身長** (humanoid 限定) | `_ideas/form_common_datasets/{Work}.json` + `db_record.AppearanceDetail`(`#Element_Motif`/`#Element_CostumeItem`、旧 `IdentityMotif.Motif_EN` 廃止済み) / `db_record.TailsUnit`（構造化） / `db_record.RaceType`・`Height_cm`（曖昧フィールド解決） |
| 9    | `[シーン・追加要望]`                                  | `--scene` / `--style` / `--composition` / `--background` の指定値                                             | CLI フラグ                                                                     |
| 追加 | `[尾の要点]` (Stage 2 後) | ラフ・単体と合同の清書・ラフと清書の検査に渡す。humanoid には尾の本数・節・分岐・注記を渡す。corefolder で DB から渡すのは分岐のないサソリ型の日本語注記に限る。どちらの形態も尾に触れた観察を補助に用い、分岐や束ね方は原典どおりにする | DB 原典の `TailsUnit`（corefolder は `Note_JP`）、Stage 2 の公式部位図・設定画の観察 |

**2026-11-19: AIHints 構造再同期への追従**

`forms.{form}.ai_tags` がある場合は、構造再同期で更新されたその文面を優先する。
旧 Vision 由来の `outfit_features` / `silhouette_notes` / `natural_language_description` を混在させず、
`ai_tags` と一致する負指定（前後空白・英字大小は無視）も生成用文面から除く。
`TODO:` で始まる未充填タグは送信せず、残る有効タグを維持する。形態を明示したタグは衣装語フィルタで削らない。
原文レコードは変更せず、画像生成・Stage 2 の観察・Stage 4 の検査・テキスト生成で同じ生成用文面を使う。
`ai_tags` が無い形態は従来の説明へフォールバックする。尾の数は各キャラクターの AIHints / TailsUnit に従う。

キャラクター列挙は引き続き `ai_training.allowed=true` のレコードだけを対象とする。
バッジ解決・個別検索は全件 manifest のキャラクターを参照するため、制作途中の `10D` 等もローカルで同定できる。
既知の権利拒否レコードは API で補完せず生成ゲートで拒否し、制作途中は用途別の警告・拒否を維持する。

**2026-10-01: 公式部位図と番号字形の保持**

`[DB部位別仕様]` に、対象形態（`Formation` が対象形態または null）の
`AppearanceDetail` を平文に圧縮して渡す（生 JSON・語彙トークン・null は送らない）。部位・左右・全 `Attrs`・注記・画像名を含み、
AIHints を補助する。番号の装飾を一律禁止する指示は使用しない。
`Attrs` は `value_EN`/`value_JP`、辞書コード（`vdict_*` は末尾の語）、辞書コードに添えた個体差の補足（`about_*` は括弧書き。例: `Fox (left ear droops)`）、
本数（`value_Num` は `count: 1`）を読む（2026-11-19: 補足と本数を追加）。
番号仕様の1行が複数部位を表す場合（666の光輪・ブローチ・翼など）は、行数を表示箇所数に変換せず、原典の位置・個数・回転配置を保持する。
Stage 1 の要約や i2i の `prompt_override` でも、Gemini/OpenAI の送信時に番号仕様と部位仕様を保持する。
部位図が付いた部位は部位図の形と配色を写し、説明文の「〜 motif」をその物の絵（アイコン・小物・記号）として描き足さない、とブロックの冒頭に書く（2026-11-22: 333 の光輪の「dial telephone ... motif」が受話器のアイコンとして描かれたため）。
部位の左右は `character's Left` のように本人の左右と書き、ブロックの冒頭に「左右はすべて本人の左右。正面・斜め前では本人の右側は画面の左側、左側は画面の右側、背面では逆。片側だけの特徴は参照画像と同じ側に描き、鏡写しにしない」を日英で書く（`LATERALITY_RULE`。2026-12-02: 「Left」だけを画面の左と読み、25 の番号が合同で 3 回とも本人の右胸に描かれたため。ShapeChangerAI と同じ文面）。

- Stage 2: 原点全体図と公式部位図を役割付きで観察する。部位図では字形、全体図では位置を確認。
- Stage 3/5: 部位図は `attr/...` の拡大資料として添付。部位図の分だけ通常の添付枠を増やす。
- Stage 4: 全体図に加えて部位図そのものを Vision へ添付し、字形・線幅・間隔・切れ目の違いも修正対象にする。
- 合同のラフ: 場面は全員で共有するので、キャラ別のラフのプロンプトの先頭に `[このラフに描く人数]`（そのキャラ 1 体だけ、番号・ラベル・タグは原典の指定部位と数を維持し、指定外へ重複しない）を添える。Stage 4 の修正・描き直しにも同じ指定が渡る。
- 合同合成: 各キャラの部位仕様・部位図を明示添付する。通しCLIと分割CLIで共通。単体レンダーと部位図のラベルには持ち主の名前を入れ、プロンプトの `[識別要素の持ち主]` で「番号・ラベル・タグは持ち主にだけ描き、原典指定外へ重複しない」と指定する（持ち主の書かれていない参照から、別のキャラクターへ写るのを防ぐ）。
- 合同の構図ラフと完成画像は、体数・識別要素の取り違えを検査し、検査を通った単体レンダーで配色を照合する。構図ラフは、部位の仕様にある片側だけの特徴（番号など）が本人の正しい側にあるかも同じ呼び出しで検査し、反転していれば 1 回だけ描き直す（2026-12-02: 25 だけが反転した構図ガイドを清書がそのまま写したため）。検査を通った構図ラフを合成ガイドに使い、候補がない場合はガイドなしで合成する。清書は人物ごとの検査も行い、修正の採否と残った指摘を [出力とログ](output-and-logs.md#6-パイプライン固有のディレクトリ構造) に従って記録する。
- 合同の完成画像は、検査を通った構図ラフ 1 枚につき 1 枚（最大 2 枚）。同じ構図ラフをガイドに繰り返し合成すると、ほぼ同じ絵が並ぶため。検査を通った構図ラフが無いときは、ガイドなしで 2 枚を合成する。
- 構図ラフ 2 枚には、1 枚ずつ別の構図の指示を足す（1 枚目は正面からの引き、2 枚目は斜め上からの寄りで、左右の並びを入れ替える）。同じ指示で 2 枚描くと、ほぼ同じ構図になるため。`composition` を指定したときは、その指定を守って寄り引きだけを変える。場面の指定は変えない。
- 検査に落ちた構図ラフは、指摘を添えて 1 回だけ描き直す（生成が最大 2 回増える）。描き直した絵が検査を通れば、ガイドにする。検査できなかった構図ラフは描き直さない。
- Stage 4 の検査は、公式画像があるとき、首輪・札・髪飾りなどのアクセサリと髪・耳・尾の色相も公式画像と照らす（例: 橙の首輪が黒）。
- Stage 4 の初回検査と修正後の再検査には場面指定も渡す。場面に沿った家具、閉眼で見えない虹彩、重なって本数を判別できない尾は欠落・蛇足の対象から除く。
- 配色の検査が挙げるのは、そのキャラクター自身の単体レンダーと別の色相になった部位だけ。明るさや彩度だけの差、閉じた目や隠れた部位、ほかのキャラクターの持ち物は挙げない。
- 参照を添付できても、生成モデルの完全な字形再現は保証されない。Stage 5 の出力を検査して描き直す自動ループはない。

> **重要**: 番号印字ブロック (5) と禁止語ブロック (8) は2026-06-09に再強化済み。詳細は [`AGENTS.md`](../AGENTS.md) の `output レイアウト規約` セクションを参照。

> **2026-06-13 更新**: `[形態共通データセット]` (ブロック 6.5) に `_creations-db` 英語フィールド拡張対応の DB原典補足行を追加。`IdentityMotif.Motif_EN`（形態別英語モチーフタグ、89キャラ対応）は両形態で注入。humanoid 形態には `TailsUnit_EN`（英語表記の尾構造、32キャラ対応）を優先使用し、未設定時は日本語版にフォールバック。corefolder 形態の Motif_EN には humanoid 衣装フィルタを通してから注入する。
> **2026-06-29 更新**: ブロック 6.5 の DB原典補足行に **AppearanceDetail フォールバック** を追加（src 側 `src/utils/dataset.py`）。`IdentityMotif.Motif_EN` 不在時は `db_record.AppearanceDetail` の `#Element_Motif` / `#Element_CostumeItem` エントリの `#DesignAttr_Overview.value_EN`（旧形式 `Value_EN` も可）から識別モチーフを収集してフォールバックする。humanoid 形態で `TailsUnit_EN` が空の場合は `#Element_TailsUnit` の Shape / Count / Branch 属性から英語の尾構造文字列を再構築してフォールバックする。既存フィールドが存在する間は従来動作を維持（非破壊）。AppearanceDetail の有無は ai-dataset 側 `has_appearance_detail` フラグで確認できる。
> **2026-07-10 更新**: DB 側で `TailsUnit_JP`/`TailsUnit_EN`（単純文字列）が廃止され、構造化フィールド `TailsUnit`（`$Def_TailsUnit[]`: `TailShapeType`/`Count`/`Branches[]`/`Note_JP`/`Note_EN`）へ全面移行（2026-07-07）。`src/utils/dataset.py` の `_extract_tails_unit_texts()` が `TailShapeType` の列挙値（`_TAIL_SHAPE_TYPE_LABELS`）と `Branches[].Laterality` から JP/EN 文字列を再構築する。優先順位: 旧 `TailsUnit_JP`/`TailsUnit_EN`（残っていれば）→ 新 `TailsUnit` 構造からの再構築 → 旧 `AppearanceDetail(#Element_TailsUnit)` フォールバック。
> **2026-07-10 追加更新（addon-ai-tag 側の TailsUnit 拡張フィールド追従）**: `TailsUnit` に `Segment`（節数。Scorpion/Nekomata(Special)/CaudalFin 等の型で使用）と `LayoutDirection`（`LayoutFrom`/`LayoutTo`、分岐配置の起点→終点。例: Periphery→Center）が追加されたのに追従し、`_describe_tails_unit_entry()` を拡張（例: 「サソリ型2本11節」「上→下の配置」）。`Branches[].Laterality` が `null`（Upper/Lower に挟まれた中間層等）の場合も「中間 / middle」で欠落させず表記する。また `TailsUnit[*].TailsUnit_PNGName` 由来の尾構造参考画像（レコード `images.tails_unit[]`、DB 上のパスは `DB_Primary/attr/tailsUnit/`）を `collect_reference_images()` が収集するようになった。既存の「corefolder に TailsUnit を注入すると球体型への枝分かれシッポを誘発する」方針を踏襲し、この参考画像も **humanoid 形態限定**（corefolder では `_is_path_compatible_with_form()` が除外）。`collect_record_capabilities()` の `has_tails_unit` で有無を確認できる。

> **2026-12-07 追加（尾の部位図の向き）**: 尾の部位図（`attr/tailsUnit`）は、キャラクターを背面から見た向きで描いてある（User 確認）。背面から見た図では画面の右が本人の右になる。生成（Gemini の添付・合同のラベル）、Stage 2 の観察、検査の添付ラベルに `detail_view_note()` でこの向きを書き足す（`TAILS_UNIT_VIEW_NOTE`）。
> **2026-12-09 更新（サソリ型尾とヘイローの誤解釈対策）**: `corefolder` の固有装飾は形態別の `silhouette_notes.attached_items` を使う。旧 `body_description` の人型混入フィルターを維持し、 `[DB部位別仕様]` に、`Scorpion-type` などの尾タイプ名は分類ラベル（taxonomy）であり、生物そのものを描き足す指示ではない旨を追記した。尾の形・節・分岐は部位図と属性値を優先する。
> **2026-11-22 更新**: 尾構造参考画像を corefolder にも渡す。全体図の枠ではなく部位図の枠（`attr/` の拡大資料）で添付するので、コアフォルダの全体図の枚数と並びは変わらない。外していたあいだ、333(トリニティア) の房状の尾が「scorpion」の語どおりの節と毒針の尾で描かれたため。ブロック 6.5 の尾の構造テキストは humanoid 限定。Stage 2 後の `[尾の要点]` は上の表にある形態別の条件で注記を渡す。

> **2026-12-09 更新（Issue #103）**: サソリ型の尾（22 / 3x11 / 333 など）は humanoid のブロック 6.5 に「DB原典/尾の立体解釈(en)」を足す。個体の本数・節数・束ね方と形態に合う部位図を優先し、姿勢は場面に合わせる。

> **2026-07-11 更新（IdentityMotif / NumberMarkLocation 廃止）**: creations-db 側で `AppearanceDetail` への情報集約が完了し、旧フィールド `IdentityMotif`（識別モチーフ）と `NumberMarkLocation`（番号印字位置、ブロック 5 で使用）が完全廃止された（DB・API大幅整備 その18）。`IdentityMotif.Motif_EN` は 2026-06-29 実装済みの `AppearanceDetail(#Element_Motif/#Element_CostumeItem)` フォールバックが常時経路として機能するため追従不要。`NumberMarkLocation`（`Marks[].MarkPosition_EN`/`MarkColor_EN`/`MarkNotation_EN`）は新設の `_extract_number_mark_from_appearance_detail()` が `AppearanceDetail` の `#Element_NumberMark` エントリ（`#DesignAttr_Position`/`Color`/`Notation`、Formation が対象 form または null＝両形態共通のエントリを収集）からフォールバック値を再構築する。複数箇所印字（例: Num28 の胸+左肩+右肩+イヤリング）にも対応。
> **2026-07-13 更新（`ColorPalette` 新設への追従 / ブロック 6.8）**: creations-db に構造化フィールド `ColorPalette`（`$Def_ColorPalette[]`: `Role`/`Hex`/`ColorName_JP`/`ColorName_EN`/`AppliesTo[]`/`Formation`/`Note_JP`/`Note_EN`）が新設され、設定画のカラーチップから実測した**作者指定の HEX** が NumberTales/Primary の 94 件に投入された。あわせて AIHints の `common.palette_priority` が `ColorPalette` からの機械導出値となり、従来 **全件 `null`** だった配色が 91 件で 3 色確定した。
> これを受けて `src/utils/dataset.py` に `extract_color_palette()` / `_build_color_palette_block()` を新設し、**Gemini・DALL-E の両ビルダーへ `[配色仕様]` ブロックを注入**する（従来の Gemini 限定 `[パレット参考]`（3 スロットの裸 HEX・プロンプト末尾）は本ブロックに統合・置換。DALL-E 側は配色情報を一切持っていなかった）。`Formation` が対象 form または `null`（両形態共通）のエントリのみを採り、Role を 主色 → 補助色 → 差し色 → 副色 の順に整列する（副色は最大 4 件）。`ColorPalette` 不在のレコード・作品では `ai_hints.common.palette_priority` の 3 スロットへフォールバックし、いずれも無ければブロックごと省略する。`Hex` は DB の `#Hexcode_Color` 型（`#RRGGBB` / `#RRGGBBAA`）で検証し、不正値は捨てる。
> パイプライン側は Stage 2 (`db_collector`) の `character_spec.color_palette` に配色を載せ（`db_summary.json` に記録）、Stage 4 (`correction_generator`) の違反分析へ配色照合を追加した（**明らかな色相ズレのみ違反**とし、陰影・ハイライト・照明差は違反としない）。i2i 修正プロンプトの「維持すること」にも配色を明記し、修正で色が飛ぶのを防ぐ。Stage 1 (`prompt_refiner`) はリファイン時に HEX と適用部位を**逐語で保持**するようシステム指示を強化した。
> `ColorName_JP` / `ColorName_EN` / `Note_*` は**創作内容にあたるため上流のツールも Claude も埋めない**（先輩が手入力する領域）。値が入れば `- 主色 #E8F152 (Izuna Yellow) : arm, foot — 補足` の形で自動的にプロンプトへ載る。テキスト生成（`src.pipeline.text_pipeline`）は散文・キャプション用途のため HEX は注入しない。
>
> **2026-07-10 更新（曖昧フィールド解決）**: `RaceType` / `Height_cm` のように DB 側で複数候補
> （`#DictIndex_withAbout[]` 型: `[{"value":...,"about_JP":...,"about_EN":...}, ...]`）を持ちうる
> フィールドは、`src/utils/dataset.py` の `_AMBIGUOUS_FIELD_SPECS` レジストリ + `_resolve_ambiguous_field()`
> が汎用的に解決する。シーン文（`--scene` / `--natural` 抽出値 / i2i 時は `--revisions` をフォールバック）
> の文脈が候補の `about_JP`/`about_EN` の示す非日常的な状態を明示的に示唆していればその候補を、
> 示唆が無ければ既定・平常状態を表す候補を LLM（OpenAI→Gemini の順）が選ぶ。判定結果と理由は
> `stage1_meta.json` の `field_resolutions` に記録される。`--field-override FIELD=VALUE`
> （複数回指定可）で明示的に上書きでき、実ターミナル (TTY) 実行時は候補が複数ある場合に対話確認
> プロンプトが出る（`--non-interactive` でスキップ可）。詳細は [`AGENTS.md`](../AGENTS.md) と
> `src/utils/dataset.py` の `_AMBIGUOUS_FIELD_SPECS` を参照。新しい対象フィールドを追加する場合は
> レジストリに1行足すだけでよい（対象外: `Weight_kg` は「基本値+装備品加算」という別の意味構造のため
> 対象外）。

### 状態と衣装の指定（2026-11-20）

`--state` / `--costume`（合同は `--states`。MCP は `state` / `costume` / `states`）で、描く状態と衣装を選ぶ。

| 指定 | 扱い |
|---|---|
| DB にある状態の名前（`afterChanged`、`beasted` など） | その状態の項目を通常の項目として描き、ほかの状態の項目に「今回の絵には描かない」を付ける。参照画像は、別の状態だけを描いた画像（`images` の項目の `form` が別の状態のもの）を、共通の枠に入っていても外す。`form` の無い画像は共通の資料として残す |
| DB にある衣装の名前（`miko`、`otaku`、`jacketless` など） | その衣装の項目と AIHints の文面を残し、通常衣装のものを落とす。LLM へ衣装差分としては渡さない |
| 名前に当たらない文 | 自由な指定。変えてよいのは体型と衣装・着用物だけで、耳・尾・髪・瞳・番号は設定のまま。状態の文で外せる着用物は、DB で `Detachable` の印が付いた品目だけ。状態の文はシーンにも足し、身長などの曖昧フィールドの選び方に効かせる |

- 指定は `[DB部位別仕様]` の後ろの `[状態と衣装の指定]` ブロックとして、Stage 1 のベースプロンプト、Stage 2 の観察、Stage 3 の生成、Stage 4 の検査仕様に入る。ブロックには「公式の参照画像は通常の状態・通常衣装の姿。指定で変えた体型と衣装は違反や欠落に数えない」と書く。
- 実装: `src/utils/dataset.py` の `character_selection()`（実行のあいだだけ有効な指定）と `find_character()`。`run_image_pipeline(state=…)` / `run_combined_pipeline(states=…)` が指定を有効にする。選べる名前は `state_names()` / `costume_names()`。
- 第三者がデザインした衣装（NumberTales 61 の `idol`）は選べない（`ValueError`）。
- 表情の切り替えは、これまでどおり `--scene` で指定する。衣装ごとの参照画像の選び分けは、上流の画像の区分（CreationsDB #63）が入ってから。

> **2026-11-20 更新（衣装の絞り込みと AI に渡さない衣装）**: `find_character()` は、`AppearanceDetail` の `Costume` が `usual` 以外の項目と、AIHints に写されたその項目の文面を落として返す（`drop_costumes()`）。指定が無いときは通常衣装だけを描き、別衣装（35 の `miko`、60 の `otaku` など）の特徴を混ぜない。`Costume` を持たない項目は、これまでどおりどの衣装でも描く。あわせて、権利上 AI に渡さない衣装と画像（`_AI_EXCLUDED_COSTUMES` / `_AI_EXCLUDED_IMAGE_STEMS`。NumberTales 61 のアイドル衣装）を、`load_manifest()` の時点でレコードから外し、`collect_reference_images()` でも参照画像の候補から外す。上流で衣装・画像の単位の AI オプトアウトを指定できるようになるまでの下流側の除外（CreationsDB #62）。DB の値で衣装を選ぶ機能はまだ無い。

---

## 6. 失敗時の挙動

### Stage 2: デザイン参照の事前観察

Stage 2 で OpenAI Vision が利用許可された公式 DB の設定画像を観察する（追加の API 利用が発生）。
`GPT_MODEL` と既存の `OPENAI_API_KEY` を使う。CreationsAI の AIHints の共通部・対象形態の文面を
ログでは原文のまま保持し、モデルには上記の `ai_tags` 優先の生成用文面を渡す。観察・不明点・矛盾を分離し、`[キャラクターデザイン遵守]` ブロックを
Stage 3 の生成プロンプト（ラフ再生成を含む）と Stage 4 の検査へ追加し、最終生成にも引き継ぐ。
画像観察の対象は DB 内の設定画カテゴリで、外部の原点アンカーや生成済み画像は含めない。
状態ごとの姿が設定画に無いキャラクター（獣爾騎兵の巳刻カミツ）は、観察する状態の代表として上流が指定した画像
（`preferred_reference_images.forms.<状態>`）も観察する。指定の無い年賀絵やイラストは観察しない。
現状は最大3画像を観察し、遮蔽された部位は不明として扱う。特徴の完全遵守を保証する検査ではない。

取得・観察失敗時は Stage 3 前に停止し、理由と「AIHints と既存参照画像だけで続行するか」を尋ねる。
対話 CLI では `y` のみ続行する。入力端末を保持できないエージェントは最初から分割 CLI を使う。
EOF の場合は exit 2 で止まり、分割 CLI は同じ run の Stage 2 に回答できる。

```powershell
# 警告を利用者に提示し、明示回答を得た後にだけ実行する
python -m src.pipeline.stage_cli stage2 --run-dir <run-dir> --reference-decision continue
# 中止する場合
python -m src.pipeline.stage_cli stage2 --run-dir <run-dir> --reference-decision cancel
```

合同では `--badge` で警告対象も指定する。作品をまたぐ合同は、分割 CLI の `stage1` でも
`--nums NTS-78,SCG-NNE` のように作品コード付きバッジで指定できる。
`stage2` の個別実行・回答と `stage3` / `stage4` でも、対象を `--badge SCG-NNE` のように指定できる。
続行回答後に Stage 3 以降を実行する。
未提示の警告への事前回答は拒否する。回答待ちの再開では観察 API を再実行しない。
通し CLI は対話端末で回答できるが、EOF 終了後の同一 run 再開には対応せず、再起動は新規実行になる。
古い分割 state に観察情報がない場合は、Stage 3 の前に Stage 2 を実行し直す。
MCP の確認待ちと回答ツールは [mcp-server.md](mcp-server.md) を参照。

- API エラーや認証失敗で生成が落ちても、 **`prompt.txt` と `run_meta.json` は必ず残る**。
- `run_meta.json` の `status: "failed"` + `errors[]` で原因が辿れる。
- 同じプロンプトで成功した過去 run と diff を取ると、何が悪化したか分かりやすい。

### API コストの抑え方（ハイブリッド運用）

- **試行はチャット、量産は API。** 新しい構図・キャラクターのプロンプト検証とリテイクは定額枠の Gemini チャットで行い、確定したプロンプトとパラメータだけを本リポジトリへ渡す。
- **受け渡し形式。** 確定した構図は prompt-pack（YAML）で渡す（[usage-prompt-pack.md](usage-prompt-pack.md)、`--from-pack` / MCP の `pack`）。`--dry-run` を確認してから本実行する。自然文の解釈には LLM 課金が発生する。
- **テキスト補助は Flash-Lite 系。** 自然文解析・プロンプト整形は `GEMINI_TEXT_MODEL`（既定 `gemini-2.5-flash-lite`）を使う。
- **リトライ上限。** `src.gemini.generate` の 429 リトライは `GEMINI_MAX_RETRIES`（既定 2、上限 4）回まで。4 を超える値は 4 に丸める。429 は課金されないので、費用を抑えるのは次の上限のほう。
- **1 回の実行の画像上限。** `GEMINI_MAX_IMAGE_CALLS_PER_RUN` は、同じ実行内で Gemini と OpenAI の画像生成が共用する。空・0 は上限なし。429 の再試行は枠を増やさない。上限で省いた画像は各ステージの `run_meta.json` の `skipped_limit` と、`pipeline_summary.json` の `errors` に記録する。
- **呼び出しの記録。** 1 回の実行の Gemini 呼び出し（画像・テキスト）を、`pipeline_summary.json` の `gemini_usage` に残す。`calls` は 1 件ずつ（`kind`・`model`・`stage`・`ok`・`usage_metadata` のトークン数）、`totals` と `by_model` は集計。各ステージの `run_meta.json` の `gemini_usage` には、そのステージの画像呼び出しだけを残す。請求と見比べて上限の値を決める材料にする。
- **Batch API。** 即時性の不要なバリエーション量産は Gemini Batch API（標準の半額）が候補だが、現行のステージ検査（Stage 4 / 5）は生成結果を同期で受け取る前提のため未対応。導入時は Stage 3 のラフ量産から切り出す。

---

## 7. レビュー → 改善ループ

1. 生成完了後、 [`output-and-logs.md`](output-and-logs.md) のテンプレに従って `notes.md` を埋める (`観察` / `気になった点` / `改善案`)。
2. 必要なら `--iterate-from` で当該 run を起点に改稿 ([`usage-iterate.md`](usage-iterate.md))。
3. 構造的な悪化を発見したら、形態共通データセット ([`tools.md`](tools.md#形態共通データセット works_jsondisallow--required-shape の編集)) や プロンプト builder 側の調整を検討。
