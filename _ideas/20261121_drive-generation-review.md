# 生成画像と創作DBの照合（2026年11月21日）

11月19〜20日（JST）に共有の出力フォルダーへ保存された完成画像18枚を目視した。GeneratorsAI は3実行8枚、ShapeChangerAI は10実行10枚。照合先は11月21日版の CreationsAI データセット（創作DB `09b475e4`）の形態別 AIHints、AppearanceDetail、TailsUnit と、対象の公式設定画。番号は文字・装着部位・個数まで比較し、隠れた尾や瞳は判定を保留した。日付の後の6桁は画像を特定するファイル名の値。[Drive の出力フォルダー](https://drive.google.com/drive/folders/16IcZF93OXnp9qRrFLBxw2yGuOilijClf)・[照合したDB版](../_creations-ai/ai-dataset/build-info.json)

## GeneratorsAI

| 対象 | 公式設定と一致した点 | 差分・確認できない点 |
| --- | --- | --- |
| 20（ハツカ）＋2B（バイナ）、コアフォルダ3枚 | 3枚とも、20は額のハート形の髪と首の「20」。2Bは銀灰色の髪、白い胸の「Bi 2 nor」と上線、本人の左胸の「試用」。球状の2体がソファで寄り添って眠る指定も再現。 | 110941 と 111012 は20にも「試用」が付く。110957 は札が2Bだけに付き、この項目で原典に最も近い。全画像で両者とも閉眼。設定ではそれぞれ狐尾2本だが、重なりで各個体の2本ずつを追えない。 |
| 50（ナカバ）、コアフォルダ2枚 | 大きな猫耳、猫ひげ、緑のお団子髪、青緑の瞳、胸で結んだミント色のパーカーを2枚とも確認。 | 正式な「50」は本人の左胸に垂れる袖先に深緑で小さく1か所。082927 は番号が手前の大きな布面へ移動し、082945 は袖先の小さな「50」に加えて手前にも大きな「50」が付く。狐尾5本すべては輪郭と重なり、判定保留。 |
| SAR-EZ4 卯刻ハネゝカ（月島みちる）、人姿3枚 | 桃色の外跳ねショート、片耳が立ちもう片耳が垂れる形、黄色の瞳、短い桃色の尾。通常衣装の赤い上着、黄土色のスカート、白い帯、濃灰の手袋・長靴下、黄の縁取りの青い履物を3枚とも確認。 | 正面寄りの072421では本人の右耳が立ち、左耳が垂れるところまで一致。背面寄りの2枚は耳の根元が重なるため、左右は保留。 |

- 20・2Bの比較画像　[110941・札が混在](https://drive.google.com/file/d/1VZb5T5UUdyHsNaK_9khOKFudhbaloQrE/view)／[110957・札が2Bのみ](https://drive.google.com/file/d/12xtJQW6hF2uWCHlTWtRsqWuSOujvWJWj/view)／[111012・札が混在](https://drive.google.com/file/d/1dQX6Jj15NNUL3X1RPJV_PpEExdotwLVH/view)。[20の公式図](../_creations-ai/creations-db/data/Works_NumberTales/Images/DB_Primary/corefolder/20/emstk_corefolderNTS-20-1.png)・[2Bの公式図](../_creations-ai/creations-db/data/Works_NumberTales/Images/DB_Primary/corefolder/2-alt/emstk_corefolderNTS-2B-1.png)
- 50の比較画像　[082927・位置がずれた1個](https://drive.google.com/file/d/1FBhWxgytGDLpXD3iFJBnNWwyF-XTqnbi/view)／[082945・大と小の2個](https://drive.google.com/file/d/1xXjaVfgVufckTXjekPsAkQWUFyVtDIY2/view)。[50の公式図](../_creations-ai/creations-db/data/Works_NumberTales/Images/DB_Primary/corefolder/50/emstk_corefolderNTS-50-1.png)
- SAR-EZ4の比較画像　[072400・横顔](https://drive.google.com/file/d/1wPQi27wHORvGMvGgG9hVjbrhLV6ryFcV/view)／[072421・両耳が見える角度](https://drive.google.com/file/d/1xNAUkVXMr2hfynT7fJ7evNzjOBRYSC8E/view)／[072445・湯飲みを持った後ろ姿](https://drive.google.com/file/d/1iadChXtNRbqpJziTDPWGaxPByBU45yU1/view)。[SAR-EZ4の公式図](../_creations-ai/creations-db/data/Works_ShauErRiders/Images/DB_Primary/concept/cnsp_imgSAR-EZ4.png)

### 合同合成の前から識別札が混在する

1. Stage 3 の個別ラフは各3枚。20用のうち2枚に2体が描かれ、2B用の先頭ラフには「Bi 2 nor」と「試用」が付いた個体が2体いる。2B用の残り2枚には1体ずつが描かれている。[2B用の先頭ラフ](https://console.cloud.google.com/storage/browser/_details/generators-ai-outputs/numbertales/20261120_110606_pipeline_corefolder_nums20_2-alt_s3__20261120_110741_gemini_corefolder_num2-alt_num2-alt_corefolder_01.jpg)・[2B単体の別候補](https://console.cloud.google.com/storage/browser/_details/generators-ai-outputs/numbertales/20261120_110606_pipeline_corefolder_nums20_2-alt_s3__20261120_110741_gemini_corefolder_num2-alt_num2-alt_corefolder_02.jpg)
2. 合同構図ラフの1枚目には、すでに20のハート形の髪・チョーカー・「試用」札が同じ個体にある。2枚目には3つの顔が見える。[合同ラフ1](https://console.cloud.google.com/storage/browser/_details/generators-ai-outputs/numbertales/20261120_110606_pipeline_corefolder_nums20_2-alt_s3comp__20261120_110852_gemini_corefolder_num20_num20_corefolder_01.jpg)・[合同ラフ2](https://console.cloud.google.com/storage/browser/_details/generators-ai-outputs/numbertales/20261120_110606_pipeline_corefolder_nums20_2-alt_s3comp__20261120_110914_gemini_corefolder_num20_num20_corefolder_01.jpg)
3. 実行概要の Stage 4 `best_per_char` は、20・2Bとも各先頭ラフを指す。2体描かれた2B用ラフがここに残った。手元の合成実装は、先頭の合同構図ラフと各キャラの選定画像を Stage 5 の参照に使う。完成3枚中2枚で同じ札の混在を確認。どの入力が結果を決めたかは特定できない。[実行概要（status=ok）](https://console.cloud.google.com/storage/browser/_details/generators-ai-outputs/numbertales/runs/20261120_110606_pipeline_corefolder_nums20_2-alt/pipeline_summary.json)・[合同合成の参照選択](../src/pipeline/image_pipeline.py)
4. 50では、GCS の Stage 4 出力5枚のうち、修正版1枚にすでに大小2個の「50」がある。公式図に近い、小さい番号1個の候補もあった。完成画像に至るまでに使った各参照の寄与は未確認。[番号が重複した修正版](https://console.cloud.google.com/storage/browser/_details/generators-ai-outputs/numbertales/20261119_082626_pipeline_corefolder_num50_s4__20261119_082841_gemini_corefolder_num50_iter1_num50_corefolder_01.jpg)・[袖先1か所の候補](https://console.cloud.google.com/storage/browser/_details/generators-ai-outputs/numbertales/20261119_082626_pipeline_corefolder_num50_s4__20261119_082641_gemini_corefolder_num50_num50_corefolder_01.jpg)

## ShapeChangerAI

ナンバーテールズは変形前の**人姿**から引き継ぐ髪・目・耳・尾・衣装・番号を照合した。14・20・2B は実行ログの `subjects[0].character.form=humanoid` まで確認。20と2Bは人姿の公式イラストも実際に添付され、2Bには尾の部位図も使われた。50と58は形態の既定（選択可能なら `humanoid` 優先）に基づく照合で、この6実行の個別の入力指定は未確認。[形態の解決処理](../../100BeautiesLab_ShapeChangerAI/src/utils/dataset.py)・[20の実行メタ](https://console.cloud.google.com/storage/browser/_details/generators-ai-outputs/shapechange/runs/20261120_110612_gemini_object_NumberTales-20/run_meta.json)・[2Bの実行メタ](https://console.cloud.google.com/storage/browser/_details/generators-ai-outputs/shapechange/runs/20261120_110611_gemini_object_NumberTales-2-alt/run_meta.json)

| 対象 | 人姿から引き継いだ特徴と判定 |
| --- | --- |
| 20・シャチ型フロート | ハート形の銀白髪、狐耳、毛のある狐尾2本、白と橙の配色を確認。人姿で腰ベルトの留め具にある「20」が、フロートでも胴を巡る帯の留め具に1つ残る。水面・映り込み・ビーチボールも依頼と合う。全長4mの実寸は画像から測れない。[完成画像](https://drive.google.com/file/d/1iE6Eu2Ct3h9GmPLLhdUaYuNB7C5aZw-_/view)・[人姿の公式絵](../_creations-ai/creations-db/data/Works_NumberTales/Images/DB_Primary/arts/humanoids/2023/art_imgNTS-20-humanoid.png) |
| 2B・シャチ型フロート | 銀灰色の髪、琥珀色の瞳、狐耳、毛のある狐尾2本が残る。人姿の「2」は左襟に小さく1つ。完成では両耳の間から額にかかる灰色の面に「2」が2つ縦に並ぶ。コアフォルダの「Bi 2 nor」や「試用」は今回の必須項目に含めていない。[完成画像](https://drive.google.com/file/d/1iFhw7M4X5NeYoaJ5aPdMQKXntXSwcYEM/view)・[公式設定画](../_creations-ai/creations-db/data/Works_NumberTales/Images/DB_Primary/concept/cnsp_imgNTS-2B.png) |
| 50・真球 | 猫耳、緑のお団子、青緑の瞳、ミント色の袖の「50」を確認。人姿ではパーカーを腰に巻く。画像は結び目が顔の直下までせり上がる。球面上で腰に相当する位置と尾の根元を特定できず、腰巻き・狐尾5本の完全一致は保留。[完成画像](https://drive.google.com/file/d/1VAHwr7vzGZoLRzjsmD9NlR9ys8-o7-kL/view)・[人姿の公式設定画](../_creations-ai/creations-db/data/Works_NumberTales/Images/DB_Primary/concept/cnsp_imgNTS-50.png) |
| 58（イソヤ）・長方形の板／紙5枚 | 茶色の長髪、水色の瞳とドレスが共通。「58」は人姿では着崩したドレスの左肩にあり、通常は隠れる。4枚はカードの隅に「58」があり、衣服の番号とは区別が必要。042452 は衣服の胸中央に大きく「58」があり、原典上の位置と明確に異なる。設定は上側5本・下側3本の枝分かれ尾。尾先の反復や平面上の重なりがあり、全5枚で枝分かれ構造の一致は確定できない。[035342](https://drive.google.com/file/d/1wKv5ZJwCBO3dEksibNMatDDq8YofkuMY/view)／[035927](https://drive.google.com/file/d/16-tKn2Z85Eh0fvtEkroOSehuW-b4Aj7z/view)／[041613](https://drive.google.com/file/d/1mG7awS5DsBsYFgudRl35-CWl4hF-xx9x/view)／[041950](https://drive.google.com/file/d/1wL-JUa5cdJbtcOPz23PvSlN9tbAP-3JD/view)／[042452・胸に印字](https://drive.google.com/file/d/1N9-v53XmNwZPhLVd57p_A4eKXZnt2LZm/view)・[公式設定画](../_creations-ai/creations-db/data/Works_NumberTales/Images/DB_Primary/concept/cnsp_imgNTS-58.png) |
| 14（トヨ）・膨体 | 青い長髪、赤い瞳と水色のまつげ、ティールの上着・サーモンピンクのインナー・赤いスカート、インナー左胸の「14」が一致。怒って叫ぶ表情と空中に浮く構図は今回の明示指定。Stage 4 はラフの尾先を順に3・5・3本と記録して3枚とも修正。完成絵の尾の根元は胴に隠れ、原典の枝分かれ4本すべての対応は保留。[完成画像](https://drive.google.com/file/d/11GfKkRcyVACXz7GdztMi_ALgtv9OD1gR/view)・[実行メタ](../../100BeautiesLab_ShapeChangerAI/outputs/vm-runs/20261119_044146_gemini_mode03_NumberTales-14/run_meta.json)・[検査ログ](../../100BeautiesLab_ShapeChangerAI/outputs/vm-runs/20261119_044146_gemini_mode03_NumberTales-14/stage4_correct/analysis_log.json)・[公式設定画](../_creations-ai/creations-db/data/Works_NumberTales/Images/DB_Primary/concept/cnsp_imgNTS-14.png) |
| SCG-ENE（扇 零夏・スフィリア）・真球 | 橙色の高いポニーテールと黄色の差し色、尖った狐耳、黄色の瞳、白い先端の大きな尾が一致。白襟・黄色のトップス・赤橙の上着・胸の水色の四角飾りも球面で識別できる。下半身の衣装は短縮と重なりがあり、全体の裁断や丈は保留。[完成画像](https://drive.google.com/file/d/1XYpQ99Pfo0AMSZwuaB1-3sMRVO7I7kGa/view)・[公式設定画](../_creations-ai/creations-db/data/Works_SinisterChangingGirls/Images/DB_PrimaryStabilities/concept/cnsp_imgSCG-ENE.png) |

## Claude の調整後に同じ条件で見る箇所

- 合同絵は、2Bの個別候補に登場する個体数と、合成後に「試用」を持つ個体を数える。今回の110957と110941は、同じ構図で札の所属だけを比較しやすい。
- 番号は部位・個数・大きさを一緒に確認する。50は袖先の小印字、2Bの人姿は左襟の「2」、58の人姿は着崩しで隠れる左肩。「番号が読める」だけでは3件とも差を見落とす。

接続中の NumberTales MCP は実行履歴・保存済み実行とも0件、GCS バケット未設定と返答。生成用 VM は停止中。画像と中間記録は Drive、生成専用 GCS、14の既存ローカルログから取得した。対象は2日間の保存済み画像で、調整中の Claude 側の変更前後で同条件の生成は行っていない。
