# usage-mcp-tripo.md — Claude 経由の Tripo Studio 連携（3D 化）

Claude（Cowork）に接続した **Tripo Studio** コネクタで、GeneratorsAI と ShapeChangerAI の完成画像から 3D モデルを作る手順です。両リポジトリの 3D 化の正本はこのページです。

> 関連: [`docs/README.md`](README.md) / [`usage-mcp-canva-adobe.md`](usage-mcp-canva-adobe.md) / [`output-and-logs.md`](output-and-logs.md) / [`AGENTS.md`](../AGENTS.md)

コネクタは、接続した個人の Tripo Studio アカウントの中だけで動きます。公開ギャラリーのモデルと、ほかのアカウントのモデルは扱えません。

Tripo には経路が 2 つあり、クレジットも履歴も別会計です。

| 経路 | 使う場面 | 正本 |
|---|---|---|
| **Studio**（このコネクタ、Web UI） | 対話での 3D 化、VRM 用のベースメッシュづくり | このページ。VRM 用のベースメッシュは 100BeautiesLab-CharacterVRMs の `AGENTS.md` §12 |
| **API**（`TRIPO_API_KEY`） | 両パイプラインの Stage 5 の構造検査（`--tripo-check`。4 視点・3D の照合） | GeneratorsAI は [生成ガイド](usage-generation.md)、ShapeChangerAI は同リポジトリ `src/README.md` |

このコネクタからは API のタスクと残高を読めません。対話の作業は Studio で行い、API はパイプラインの構造検査のように API キーでの運用が必要な場面に限ります（CharacterVRMs `AGENTS.md` §12.0 と同じ方針）。

---

## 1. 使いどころ

| 用途 | ツールの流れ |
|---|---|
| 作画の完成画像を 3D にする（グッズの試作、Unity での見え方の確認） | `tripo_image_to_model` |
| 形状変化絵の造形を立体で確かめる（球体化、物品化など） | `tripo_image_to_model` |
| 前後左右の見え方を作ってから 3D にする | `tripo_generate_multiview_images` → `tripo_multiview_to_model` |
| リグとモーションを付けて動きを試す | `tripo_rig_model`（`spec: unity` か `vrm`）→ `tripo_text_to_motion` → `tripo_retarget_model` |
| VRM 用のベースメッシュ（Blender で仕上げる叩き台）を作る | CharacterVRMs `AGENTS.md` §12 の手順。成果物の置き場所は [4. 出力と記録](#4-出力と記録) |
| 3D プリント用に書き出す | `tripo_export_model`（`format: stl` か `3mf`） |
| 物品化の変形先（キャラクターではない物）の形を試す | `tripo_text_to_model` |

- キャラクターの 3D は、両パイプラインの完成画像から作る。文章からの生成（`tripo_text_to_model`）は、キャラクターではない物に使う。
- 1 体だけが写った全身の完成画像が 3D 化に向く。合同の画像は、写っている子ごとに 1 体の完成画像を用意する。
- Tripo の出力（3D モデル、多視点画像）は、両パイプラインの入力画像として受け付ける出所（GeneratorsAI は [改稿ガイド](usage-iterate.md)、ShapeChangerAI は同リポジトリ `src/README.md` の「入力画像」）に当たらない。3D の確認と書き出しに使い、作画の入力には戻さない。
- リターゲットのモーションは、骨だけのクリップとしてモデルに付く。`tripo_export_model` はモーションを焼き込まないので、クリップは `tripo_get_model_asset` の `animations` から別に取得する。
- Tripo の出力を Unity プロジェクトの `Assets/` へ直接入れない。Unity に入れるのは Blender で整えた VRM（CharacterVRMs `AGENTS.md` §12.5）。

---

## 2. 渡してよい素材

権利の規則の正典は、[AGENTS.md の「エージェント実務ルール」](../AGENTS.md#エージェント実務ルール)と、ShapeChangerAI の `AGENTS.md`「著作物の扱い」です。ここには Tripo に固有の条件だけを書きます。

- **アカウントのプラン**: キャラクターの画像とモデルを渡すのは、Tripo Studio の有料プランのアカウントだけ。Tripo の[利用規約](https://www.tripo3d.ai/terms)と[料金ページ](https://www.tripo3d.ai/pricing)では、無料プランの入力と出力の権利は Tripo が持ち、モデルは CC BY 4.0 で公開される。CC BY-NC 4.0 のキャラクターがそのまま商用利用可で公開されることになるため、無料プランでは使わない。有料プランはモデルが非公開で、入力と出力を学習に使わないと定めている。プランはコネクタから確かめられないので、最初の 3D 化の前に依頼者に確かめる。プランを変えたときと規約が改定されたときに、この条件を見直す。
- **キャラクター**: 生成ゲート（manifest の `ai_training.allowed`）が許可したキャラクターだけ。パイプラインが拒否したキャラクターと画像は、Tripo にも渡さない。
- **入力画像の出所**: 両パイプラインの生成結果と、依頼者自身の作品。出所は 1 枚ずつ依頼者に確かめ、`run_meta.json` に残す。
- **3D モデルの取り込み**（`tripo_import_model`。例: 公式 VRM を FBX・GLB にしたもの）: ベースモデル、衣装、テクスチャなど、含まれる素材すべての権利条件を確かめてから取り込む。

---

## 3. 手順

確認なしで呼べるのは、名前が `tripo_list_`・`tripo_get_` で始まる読み取りのツールと、アップロードの許可（`tripo_create_image_upload_grant`・`tripo_create_model_upload_grant`）だけです。生成、テクスチャ、リグ、モーション、書き出し、取り込み、分割、リメッシュなど、作業を登録するツールはクレジットか枠を使うので、手順 2 の承認を得てから呼びます。

1. **入力を選ぶ**: 入力画像（PNG・JPEG・WebP、20 MiB まで）と、キャラクター・出所を決める。出力先の run フォルダの名前（[4. 出力と記録](#4-出力と記録)）もここで決める。
2. **事前確認**: 依頼者に、入力画像のパス、キャラクターと出所、呼ぶツールの順番と主なオプション（`family`、`model_version`、`texture`、`texture_quality`、`face_limit`）、見込みの消費クレジットを示して承認を得る。見込みの目安は CharacterVRMs `AGENTS.md` §12.3 の表を使う。コネクタは残高を読めないので、残高は依頼者に Studio の画面で確かめてもらう。5 件以上のバッチ、高品質の設定（詳細なジオメトリ・テクスチャ）、リグ、残高の 30% を超える見込みの作業は、それぞれ個別に承認を得る（§12.3 と同じ）。`model_version` はツールの説明に載っている版から選ぶ。
3. **アップロード**: `tripo_create_image_upload_grant` に実ファイルの `content_type` とバイト数を渡し、返った `upload_url` へ、`required_headers` をすべて付けて `curl -X PUT --data-binary @<ファイル>` で送る。HTTP 200 が返ったら、`object_key` を次の手順の `image_key` に渡す。
   - PC の `output/`・`outputs/` の画像は、ステージせずに device_bash から送れる（2026-12-03 に device_bash と Cowork のサンドボックスの両方から PUT が通ることを確認）。
   - `upload_url`・`object_key`・`required_headers` は署名付きの値なので、ログ・ファイル・チャットに書き写さない。
4. **登録**: 作業を登録するツールには、意図ごとに 1 つの `idempotency_key` を付ける。形は `{run フォルダ名}-{操作}-{連番}`（128 文字まで。例: `20261203_141500_tripo_corefolder_num057_3d-image_to_model-1`）。同じキーで呼ぶと最初のタスクが返るので、条件を変えて作り直すときは連番を進める。
5. **待つ**: `tripo_get_model_task`（多視点画像は `tripo_get_image_task`）で、成功か失敗まで状態を読む。同時に動かせるタスクの数はプランで決まるので、1 件ずつ登録し、終わってから次を出す。登録の結果が分からなくなったら、同じツール名とキーで `tripo_get_model_task_by_idempotency_key` を呼んで探す。見つからないときは、結果を依頼者に伝えて判断を仰ぐ。
6. **受け取る**: 成功したら `task.model_ids` を `tripo_get_model_asset` に渡す。ダウンロードすることを依頼者に確かめてから（CharacterVRMs `AGENTS.md` §12.0 と同じ）、`model_url` を run フォルダへ `curl` で保存する。三角形のモデルは `.glb`、四角形のモデル（Smart Mesh の既定）は `.fbx` で届く。別の形式が要るときだけ `tripo_export_model` を使い（書き出しの枠を使う）、`task.export_id` を `tripo_get_model_export` に渡す。`model_url` は短時間で切れるので、切れたら `tripo_get_model_asset` を呼び直す。
   - device_bash から `model_url` を取得できないときは、サンドボックスで取得し、`device_commit_files` で run フォルダへ戻す。
7. **記録する**: [4. 出力と記録](#4-出力と記録)の 3 ファイルを残し、結果を依頼者に見せる。

---

## 4. 出力と記録

3D 化の結果は、VRM 用の叩き台も含めて、Git の追跡対象外の run フォルダにだけ置きます。1 回ごとに新しい run フォルダを作り、元の run には書き足しません。Git で追跡されるフォルダ（CharacterVRMs の `Corefolder-<N>/TripoGenerated/` など）へは、依頼者が指示したときだけ写します。

| リポジトリ | run フォルダ |
|---|---|
| GeneratorsAI | `output/{YYYYMMDD}/{YYYYMMDD_HHMMSS}_tripo_{form}_num{NNN}_3d/`（[出力とログ](output-and-logs.md)の命名で、provider を `tripo`、接尾辞を `_3d` にしたもの） |
| ShapeChangerAI | `outputs/{YYYYMMDD_HHMMSS}_tripo_{元の run-id の日時より後ろ}/`（例: `20261203_141500_tripo_mixed_mode04_ShauErRiders-Snake`） |

`output/` と `outputs/` は、どちらも各リポジトリの `.gitignore` で除外されています。run フォルダには、受け取ったモデル（とクリップ）のほかに次の 3 ファイルを残します（上書きせず、追記でマージする）。

- `prompt.txt`: `tripo_text_to_model`・`tripo_text_to_motion` に渡した文面。画像からの生成では、入力画像と主なオプションの要約。
- `run_meta.json`: 次の形を基本にする。署名付きの値（`upload_url`・`object_key`・`model_url`）は書かない。

  ```json
  {
    "provider": "tripo",
    "source": {
      "repo": "GeneratorsAI",
      "run": "output/20261202/20261202_101500_gemini_corefolder_num057/",
      "image": "num057_corefolder_01.png",
      "provenance": "own_generated"
    },
    "character": { "work": "NumberTales", "badge": "57" },
    "plan_confirmed": "2026-12-03",
    "operations": [
      {
        "tool": "tripo_image_to_model",
        "idempotency_key": "20261203_141500_tripo_corefolder_num057_3d-image_to_model-1",
        "task_id": "<task UUID>",
        "model_ids": ["<model UUID>"],
        "options": { "family": "hd", "model_version": "<ツールの説明にある版>", "texture": true, "texture_quality": "standard" },
        "status": "success"
      }
    ],
    "files": ["model.glb"]
  }
  ```

- `notes.md`: 見た目の確認結果（見分ける特徴が残っているか、形の崩れ、テクスチャ）と、作り直すときに変える点。

---

## 5. トラブルシュート

| 症状 | 対処 |
|---|---|
| ツールが見当たらない | Claude に「接続中のコネクタを一覧して」と聞き、Tripo Studio が無ければ claude.ai のコネクタ設定から接続する |
| `not_found` が返る | OpenAPI のタスクや、ほかのアカウント・公開ギャラリーの ID を渡していないか確かめる |
| `invalid_asset` で画像の再アップロードを求められる | Tripo が作った画像は `tripo_get_image_asset` で取得し、`tripo_create_image_upload_grant` で上げ直して `image_key` に渡す |
| PUT が 403 になる | `required_headers` をすべて付けたか、`Content-Length` が申告したバイト数と一致するか、許可の期限（約 15 分）が切れていないかを確かめ、許可を取り直す |
| 多視点からの生成・分割・ローポリが使えない | プランの対象外の機能。依頼者にプランを確かめる |
