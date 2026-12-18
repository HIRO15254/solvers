# 学習のboardを64にした解き直し（6-max Cash Preflop Symmetric 100bb Simple、2026-12-08）

- 段：flop以降のbet sizeを見直す方策の続き。利用者の判断（判断「手のまとめ方を細かくした比べの後の手」）の2つ目で、製品の学習のboard数を増やしてPreflopを解き直し、解の動きを測る。
- 状態：済み（12-08。cloud、約$6.2）。読み方は、結果を見る前にこの記録に書いた。先に決めた読み方では、全部の手は「少し動く」（比1.97）、suited connectorは「seedのゆれと同じくらい」（比1.38）だった。suited connectorは多く続ける向きに動いた。外部の解からは「遠のく」。製品への読みは「それ以外」で、結果を伝えて伺う（[読み](#読み)）。

## 経過

- 12-08 9時31分（UTC）に2つを起動し、どちらもus-east-2aの`c6i.8xlarge`（1時間$0.425）が取れた。木の大きさは、2つとも今の解と同じだった（Preflopの判断654、終わり783、leaf 173）。
- 1 iterationの時間（初めの100 iteration）は、seedを変えた解が6.74秒、boardを64にした解が12.48秒（1.85倍）だった。そのうちPostflopの学習は6.47秒と12.22秒である。
- seedを変えた解は、10時10分にSpotとして回収され、保存した状態（100 iterationの辺り）から、us-east-2bの`c6a.8xlarge`（1時間$0.380）で続けた。12時19分に2度目の回収があり（1,000 iterationの評価の後）、us-east-2cの`c6i.8xlarge`（1時間$0.468）で続けている。5時間の打ち切りに間に合わない見込みになったので、起動する側だけを止めて同じ機械に付け直し、打ち切りを延ばした。
- boardを64にした解は、10時21分に回収され、保存した状態（50 iterationの辺り）から、us-east-2cの`c7i.8xlarge`（1時間$0.412）で続けている。回収のため、1 iterationの時間の比べは、同じ`c6i.8xlarge`だった初めの100 iterationで行う。
- 12時30分ごろ、手元のツールの側で、起動する側の2つが片付けなしに止まった。計算機は2台とも解き続けていた。12時35分に、ツールの外の独立したprocess（`start_simple.ps1`の付け直し）で2台に付け直した。打ち切りは、seedを変えた解が15時35分、boardを64にした解が18時35分である。計算機の時間の和は2つで最大約15時間で、上限$8の内に収まる（推測）。
- seedを変えた解は、3度目の回収（14時15分、us-east-2aの`c7i.8xlarge`で続けた）の後、15時16分に2,000 iterationに達し、15時24分に値の段まで終えた。機械とlaunch templateは起動する側が消した。
- boardを64にした解は、16時37分に2度目の回収があった（1,900 iterationの辺り）。そのときus-east-2では、3つの型のどれも取れず（`InsufficientInstanceCapacity`、`UnfulfillableCapacity`）、起動する側は片付けて止まった。学習の状態（16時30分）はS3に残った。型を広げて（`c7a`、`m6a`、`m6i`、`m7i`の`.8xlarge`と、`c6i`、`c6a`、`c7i`、`m6a`の`.16xlarge`）、取れるまで5分ごとに起動し直す形で、16時42分にus-east-2cの`c6i.8xlarge`（1時間$0.469）が取れ、保存した状態（1,865 iteration）から続けた。17時14分に3度目の回収があり、us-east-2cの`m6a.16xlarge`（1時間$1.045）で続けて、17時40分に値の段まで終えた。機械とlaunch templateは起動する側が消した。
- 費用は、機械ごとの時間と値段から、seedを変えた解が約$2.4、boardを64にした解が約$3.6、diskとIP addressが約$0.2で、計約$6.2（推測）。
- 付け直しの間、こちらの見張りのprocessが起動の記録のfile（`launchers.log`）を開いたままにしていて、起動用のscriptがそこへ書けずに1回止まった。見張りはそのfileを読まない形に直した。

## 何を確かめるか

[手のまとめ方を細かくした比べ](../hand-split-20261208/README.md#続きの結果)で、flopの近似がsuited connectorを低く見る差は、学び直しの標本の総数で決まっていた。1 iterationのboardを32から64にすると、100bb cashの卓の3betの差は約半分になった。

- 問い：製品の学習のboard数を64にすると、Preflopの解はseedのゆれより大きく動くか。
- 問い：動くなら、suited connectorをどちらの向きに動かすか。外部の解に近づくか。
- 問い：1 iterationの時間はどれだけ増えるか。

## 解く木と解

木は、100bb cashの主な物差しの6-max Cash Preflop Symmetric 100bb Simple（[記録](../simple-cash-20261202/README.md)）である。製品の既定の設定（`[solver] bunching`をon）で、2,000 iteration解く。

| 解 | 1 iterationのboard | seed | 場所 |
|---|---:|---:|---|
| 今の解（`simple-s0`） | 32 | 0 | 12-03に解いた解（手元の`E:\solvers-data\p2-verify\simple\solve-out\`） |
| seedを変えた解（`simple-s1`） | 32 | 1 | この段で解く |
| boardを64にした解（`simple-b64`） | 64 | 0 | この段で解く |

- seedを変えた解は、seedのゆれの物差しである。この木には、seedだけを変えた解がまだ無い。
- 道具は今の解と同じ[`job_simple.sh`](../simple-cash-20261202/scripts/job_simple.sh)で、1 iterationのboardを選ぶ設定（`L1_BOARDS`、既定32）だけを足した。値の段（`node_ev_cards`）は行い、実際の配りでの採点は行わない。
- 今の解の後のsolverの変更は、`e`の目指す額（stackが違う2人のため）と、学習の中で3人のflopを解く形の状態の保存の2つである。この木は全員100bbで、`e`の額は変わらないとみる（推測）。確かめとして、新しい2つの解の記録の木の大きさ（Preflopの判断654、終わり783、leaf 173）が今の解と同じかを見る。違えば、今の解とは比べず、新しい2つの解だけを並べて書く。

## cloudでの走らせ方

- 計算機：AWSのSpotで、32 vCPU・64 GBの型（`c6i`、`c6a`、`c7i`の`.8xlarge`）を、解ごとに1台。regionは状態を置くS3と同じ`us-east-2`で、全部のzoneから`create-fleet`で取る。今の解と同じ型の組である。
- 12-08の値段は、この3つの型で1時間$0.38〜0.48だった。
- 見込み（推測）：今の解の1 iterationは`c6i.8xlarge`で約6.8秒（うちPostflopの学習が約6.5秒）だった。製品の学習は全部のleafを並べて学ぶのでthreadが埋まっていて、boardを64にすると1 iterationは約2倍になるとみる。seedを変えた解は約4.4時間、boardを64にした解は約8.3時間（評価と値を含む）。費用は約$5である。
- 上限：$8（判断「手のまとめ方を細かくした比べの後の手」。伝えた見積りの上の端と読んだ）。起動する側の打ち切りを、seedを変えた解は5時間、boardを64にした解は9時間とする。計算機もjobの開始から同じ時間で自分を止める。14時間 × $0.48 × 1.15（値上がりの余裕）と、diskなどで、合計は$8を超えない。
- Spotの計算機が回収されたら、学習は保存した状態（20分ごと、S3）から続ける。打ち切りまでに終わらなければ、状態をS3に残し、続きは改めて伺う。

## 先に決めた読み方

結果を見る前に、12-08に書いた。比べの基準は今の解で、重みは今の解の中でその判断に着く頻度である（[`l0_distance.py`](../n6-crossplay-20261119/scripts/l0_distance.py)と同じ）。測る道具は[`scripts/moves.py`](scripts/moves.py)である。

1. 動きの大きさ：判断ごとの確率の違い（total variation）の重みつきの平均を、boardを64にした解とseedを変えた解で出し、その比（boardを64にした解 ÷ seedを変えた解）を、全部の手と、suited connector（54s〜JTs）について見る。
   - 比が2以上なら「boardの数で動く」、1.5以下なら「seedのゆれと同じくらい」、その間なら「少し動く」と書く。
2. suited connectorの向き：foldしない確率の重みつきの変化（boardを64にした解 − 今の解）が、seedを変えた解の変化の絶対値の2倍を超えれば、その向き（多く続ける、少なく続ける）を書く。超えなければ「向きは言えない」と書く。raiseする確率の変化も同じに読む。
3. 外部の解との距離（local-onlyの外部の解で測るので、向きだけを書く）：6-max Cash Preflop Symmetric 100bb Simpleの記録と同じ、手の種類ごとの距離（[`w_compare.py`](../w-wizard-icm-20261119/scripts/w_compare.py)）の全体で、boardを64にした解の距離 − 今の解の距離が、seedを変えた解の距離 − 今の解の距離の絶対値の2倍を超えて負なら「近づく」、正なら「遠のく」、それ以外は「同じ」と書く。行動を3種類にまとめた距離（[`reference_distance.py`](../fold-cards-m6-20261129/scripts/reference_distance.py)）も、同じに読んで添える。
4. ほかに見るもの：自分のmodelの中のNashConv（2,000 iteration、4,096 board）、1 iterationの時間（同じ型の組で、boardを64にした解とseedを変えた解の比）。
5. 製品への読み：
   - 1が全部の手かsuited connectorで「boardの数で動く」で、3が「遠のく」でなければ、製品の学習のboard数の既定を64にする案を、時間の増え方とあわせて伺う（仕様の変更）。
   - 1が全部の手とsuited connectorの両方で「seedのゆれと同じくらい」なら、Preflopの解は時間を倍にするほどには動かないとみて、既定は変えない案を伺う。
   - それ以外は、結果を伝えて伺う。

読めないこと：

- seedのゆれは、seedを変えた解1つで測る。今の解とboardを64にした解はどちらもseed 0だが、boardの数が違うので、配られるboardは揃わない。
- 外部の解に近いことは、正しいことと同じではない。
- 6-max Cash Preflop Symmetric 100bb Simpleの1つの木だけである。ICMの卓や、3人以上でflopに行く木は解かない。

## 結果

動きは、今の解（12-03、seed 0、32 board）からの動きである。確率の違いは、判断ごとの確率の違い（total variation）の重みつきの平均で、foldしない確率とraiseする確率の変化は、重みつきの平均の点（%の差）である。

| 測ったもの | seedを変えた解 | boardを64にした解 | 比 |
|---|---:|---:|---:|
| 全部の手：確率の違い | 0.64% | 1.25% | 1.97 |
| suited connector：確率の違い | 1.71% | 2.35% | 1.38 |
| 全部の手：foldしない確率の変化 | +0.02 | −0.06 | |
| 全部の手：raiseする確率の変化 | +0.03 | −0.35 | |
| suited connector：foldしない確率の変化 | −0.02 | +1.13 | |
| suited connector：raiseする確率の変化 | +0.15 | +1.01 | |

群ごと（boardを64にした解。括弧はseedを変えた解）：

| 群 | 全部の手：確率の違い | 全部の手：foldしない | 全部の手：raise | suited connector：foldしない | suited connector：raise |
|---|---:|---:|---:|---:|---:|
| open | 0.88%（0.40%） | −0.54（+0.03） | −0.54（+0.03） | +0.50（+0.21） | +0.50（+0.21） |
| vs open | 1.61%（0.83%） | +0.52（+0.02） | −0.07（−0.02） | +1.93（−0.43） | +1.91（+0.03） |
| vs 3bet | 1.49%（0.80%） | +0.09（−0.06） | −0.35（+0.10） | +1.09（+0.09） | +0.51（+0.26） |
| vs 4bet+ | 3.30%（2.55%） | +0.25（−0.19） | −1.21（+0.56） | +2.43（+1.37） | −0.42（−0.06） |

- 自分のmodelの中のNashConv（2,000 iteration、4,096 board）：今の解 4.26（held 3.61）、seedを変えた解 3.99（3.35）、boardを64にした解 3.63（2.92）bb/100。どれも、それぞれの学習でできたflopの近似の上で測った値である。
- 1 iterationの時間：同じ`c6i.8xlarge`での初めの100 iterationで、6.74秒と12.48秒（1.85倍）。Postflopの学習の分は6.47秒と12.22秒（1.89倍）。
- 外部の解との距離（向きだけ）：手の種類ごとの距離と、行動を3種類にまとめた距離のどちらでも、boardを64にした解は今の解より遠く、その差はseedを変えた解の差の2倍を大きく超えた。open、vs open、vs 3bet+のどの群でも遠のいた。seedを変えた解は、今の解とほぼ同じ距離だった。

先に決めた読み方の外で見たこと（向きだけ。外部の解で測った）：

- 先頭でraiseする頻度は、UTG・HJ・COでは、今の解がもともと外部の解より低く、boardを64にした解はさらに下がった。BTN・SBでは、今の解は外部の解より高く、boardを64にした解は下がって近づいた。
- suited connectorだけで見ると、foldしない確率とraiseする確率は、全体では、boardを64にした解で外部の解の方へ動いた。ただし、外部の解との差の大半は残った。suited connectorだけの距離の変化は、seedのゆれと区別できなかった。

## 読み

先に決めた読み方での判定：

1. 動きの大きさ：全部の手は「少し動く」（比1.97。2の線のすぐ下）。suited connectorは「seedのゆれと同じくらい」（比1.38）。
2. suited connectorの向き：foldしない確率は+1.13点で、seedを変えた解の変化（−0.02点）の2倍を大きく超えた。「多く続ける」。raiseする確率も+1.01点で、2倍（0.30点）を超え、「多くraiseする」。ただし、seedのゆれの物差しが1つの解から来ていて、foldしない確率の線（0.04点）はとても低い。
3. 外部の解との距離：「遠のく」（2つの距離のどちらでも）。
4. NashConvは、boardを64にした解が一番小さい。1 iterationの時間は1.85倍。
5. 製品への読み：「boardの数で動く」でも「両方ともseedのゆれと同じくらい」でもないので、「それ以外」に当たる。結果を伝えて伺う。

読み：

- 標本を倍にすると、suited connectorは、全ての群で多く続け、vs openでは多く3betするように動いた。学び直しの比べで、標本の少なさがsuited connectorを低く見せていたことと同じ向きである。ただし、suited connectorの戦略の確率の違いは、seedのゆれと区別できるほど大きくはない。
- 全部の手では、openが減り、vs openで続ける手が増え、3betより後のraiseが減った。この動きはseedのゆれの約2倍で、外部の解からは遠ざかる向きだった。どの手の値の変化がこの動きを生んだかは、まだ分からない。
- NashConvが小さいのは、標本を増やしてflopの近似の値の雑音が減り、学習が落ち着いたためとみる（推測）。それぞれのmodelの中の値なので、そのまま比べられるものではない。
- 製品の時間はほぼ倍になる。Preflopの解は少し動くが、外部の解に近づくわけではない。今の結果だけでは、既定を64にする理由は弱いとみる（推測）。

## fileと再現

置き場所は`E:\solvers-data\p2-verify\simple\cloud\`（local-only）である。起動は、今の解と同じ手元の起動用のfile（`launch_simple.sh`、`start_simple.ps1`。bucketの名前を持つので、Gitには入れない）で行う。付け直しと、取れるまでの起動し直しは、同じ場所の`attach_s1.ps1`、`attach_b64.ps1`、`resume_b64.ps1`で行った。持ち帰った結果は`simple-s1\final\`と`simple-b64\final\`に、比べの出力は`E:\solvers-data\p2-verify\boards64\`にある（外部の解で測ったものは`*.local.*`）。

解ごとの設定（`simple-options.env`）：

```sh
# simple-s1（seedを変えた解）
STEPS="solve:simple-s1:1 values:simple-s1"
ITERS=2000
EVAL_EVERY=1000
EVAL_BOARDS=4096
STATE_SECONDS=1200
MAX_MINUTES=300

# simple-b64（boardを64にした解）
STEPS="solve:simple-b64:0 values:simple-b64"
L1_BOARDS=64
ITERS=2000
EVAL_EVERY=1000
EVAL_BOARDS=4096
STATE_SECONDS=1200
MAX_MINUTES=540
```

動きは、次のように出す。

```sh
python scripts/moves.py simple-s0.profile.json simple-s1.profile.json simple-b64.profile.json
```

外部の解との距離は、外部の解のfile（local-only）がある機械で、6-max Cash Preflop Symmetric 100bb Simpleの記録と同じ道具で出す。出力は、Gitに入れない。

```sh
python ../w-wizard-icm-20261119/scripts/w_compare.py --map nodes.json --ends ends.json --reference reference.json \
  s0=simple-s0.profile.json s1=simple-s1.profile.json b64=simple-b64.profile.json
python ../fold-cards-m6-20261129/scripts/reference_distance.py --reference reference.json \
  s0=simple-s0.profile.json s1=simple-s1.profile.json b64=simple-b64.profile.json
```
