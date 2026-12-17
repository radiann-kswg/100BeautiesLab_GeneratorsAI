# usage-prompt-pack.md — 確定済みの構図から生成する（prompt-pack）

定額のチャット（Gemini アプリの Pro 枠など）で試して決まった構図を、パイプラインへ渡すための受け渡し形式です（Issue #112 のハイブリッド運用）。

- **試行と方向決めは定額のチャットで行う。** 場面・構図・言い回しを何度も試すのはチャット側で、API は使いません。
- **確定した構図だけを API で量産する。** 確定済みなので、Stage 3 のラフを既定の 5 枚から減らして節約できます（`run.rough_count`）。
- **チャットで作った画像はパイプラインに入れない。** pack に書くのは文字の指定だけです。キャラクターの見た目は、これまでどおりパイプラインが創作 DB から組み立てます。

## 1. 流れ

1. チャットで構図を試す。チャットに渡す画像は、写っている全員が `ai_training.allowed` のキャラクターの公開画像だけ（[AGENTS.md の実務ルール](../AGENTS.md#エージェント実務ルール)）。
2. 気に入った構図を先輩が選ぶ。エージェントが、その場面・構図・効いた言い回しを pack に起こす。
3. pack を `_ideas/approved/YYYYMMDD_<番号>-<場面>.yaml` に置く。
4. `--dry-run` で内容とラフの枚数を確かめ、先輩の承認を得てから本実行する。

## 2. 形式（`schema: prompt-pack/v1`）

```yaml
schema: prompt-pack/v1
approved_by: radiann          # 確定した人（必須）。確定していない案は渡さない
tested_in: gemini-app         # 試した場所（任意）
target:
  num: 25                     # バッジか番号。v1 は単体生成だけ（1 体）
  form: humanoid              # corefolder / humanoid
scene: "図書館で本を読んでいる"   # 必須。600 字まで
composition: "斜め前から、上半身" # 任意。200 字まで
style: ""                     # 任意
background: ""                # 任意
prompt_additions: |           # チャットで効いた言い回し（任意。600 字まで）
  午後のやわらかい自然光
avoid: ["文字", "背景の人物"]   # 描かないもの（任意）
run:
  rough_count: 3              # Stage 3 のラフの枚数（2〜5。省略すると 5）
  final_count: 1              # 完成画像の枚数（1〜3。省略すると 3）
  observation_cache: true     # 公式画の観察を実行をまたいで使い回す（省略すると使わない）
notes: "Gemini 試行 2026-12-12 の 1 枚目"
```

- **DB の特徴（耳・尻尾の本数・髪色・瞳色・番号）は書かない。** パイプラインが DB から足します。pack に書くと DB と食い違ったときに混乱します。
- `prompt_additions` と `avoid` は、場面の文の後ろに「補足: …」「描かないもの: …」として足します。
- `scene` に `prompt_additions` と `avoid` を足した文は、合わせて 600 字までです（MCP の `scene` と同じ上限。CLI と MCP で同じ pack を使えるように）。
- 知らない項目があると読み込みで止まります。`target` と `run` の中も同じです（`run.rough_counts` のような書き間違いで、ラフが黙って 5 枚に戻らないように）。ShapeChangerAI 用の `sc:` 節は GA では読みません。
- `rough_count` の下限が 2 なのは、Stage 5 の合成がラフを 2 枚まで添付するためです。
- `final_count` と `observation_cache` は、3 段生成との比較（Issue #119）で 5 段側の条件をそろえるための設定です。比較では納品枚数を 1 枚にそろえ、対にする 2 回の実行で同じ観察結果を使います。
- `observation_cache: true` のとき、Stage 2 の公式画の観察（OpenAI Vision）を出力ベースの `_cache/design_reference/<キー>.json` に残し、次の実行で使い回します。キーは観察の指示文（AIHints の生成用文面・部位仕様・観察する状態）、正典の AIHints、形態、番号、観察に渡す公式画像それぞれの中身の SHA-256、観察モデル（`GPT_MODEL`）から作るので、どれかが変われば観察し直します。残すのは観察に成功した結果だけで、観察なしで続行を承認した結果は残しません。画像の中身を固定できるローカル公式画の観察だけに適用し、URL から観察した場合は実行ごとに観察します。観察し直したいときはキャッシュのファイルを消してください。

## 3. 実行

```powershell
# 内容とラフの枚数を確かめる（課金なし）
python -m src.pipeline.image_pipeline --from-pack _ideas/approved/20261212_25-library.yaml --dry-run

# 承認後に本実行（課金あり）
python -m src.pipeline.image_pipeline --from-pack _ideas/approved/20261212_25-library.yaml
```

- `--from-pack` は `--badge` / `--nums` / `--natural` / `--story` と同時に使えません。`--quick` / `--iterate-from` / `--images` とも併用できません。形態・場面・作風・構図・背景は pack に書くため、`--form` / `--scene` / `--style` / `--composition` / `--background` の指定もエラーになります。
- `--state` / `--costume` / `--field-override` / `--skip-canva` などは、ふだんどおり一緒に指定できます。
- MCP は `numbertales_generate_character` の `pack` に YAML の本文（4,000 字まで）を渡します。サーバーのファイルパスは使えません。`num`・`scene` など pack にある項目の個別指定や、`images` との併用はエラーになります。通常の `num` 指定では `rough_count` も指定できます。

## 4. 記録

本実行の `pipeline_summary.json` の `prompt_pack` に、pack の出所（ファイルのパスか `inline`）・`approved_by`・`tested_in`・`notes`・`rough_count`・`final_count`・`observation_cache` が残ります。dry-run の結果にも `rough_count`・`final_count` と、観察キャッシュの置き場・件数が出ます。観察キャッシュを使ったかどうかは、実行フォルダーの `stage2_db/design_reference/run_meta.json` の `observation_cache`（`hit` が true なら使い回し）に残ります。
