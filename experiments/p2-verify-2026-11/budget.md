# 予算と費用

手ごとの上限と、実際に使った費用をまとめる。全体の案内は[入口](README.md)、判断は[判断の記録](decisions.md#判断の記録)を見てほしい。

## 予算

この検証には、全体で1つの上限は無い。cloudを使う手ごとに、見積りを出して上限の承認を受ける。
額は手ごとに別で、互いに回せない。終わった手の残りは、ほかの手に使えない。額は上限であり、目標ではない。
前の作業（[Preflop solver抽象化の作り直し](../p2-abstraction-2026-11/budget.md)）は、上限$50のうち$48.17を使って終わっている。

| 手 | 上限 | 実績・見積り | 状態 | 主な内訳 |
|---|---:|---:|---|---|
| seedの入れ替えの検証 | — | $0 | 済み | 手元のPCだけ。3.85時間 |
| 6人の決勝卓での外部の解との比べのsolve | $11.83（判断「外部のICMの解との比べのsolveの場所と上限」） | 実績 約$4.5 | 済み。残りは使えない | 前の作業の残り$1.83に$10を足した。計時、失敗した起動、2回のpass、評価 |
| leafの解き直し | $2.5（判断「leafの解き直しの費用」） | 実績 約$1.15 | 済み。判断「3人以上のleafの引きすぎの扱い」で区切ったので、残り約$1.35は使わない | modeの確認のrunと、1000 iterationの解き直し |
| sizeを挟む方法の検証の手元での比べ | — | $0 | 済み | 手元のPCだけ。後の比べは139分 |
| sizeを挟む方法の検証の正解の測定 | $5（判断「SRPのsizeの差の測り方」） | 実績 約$2.53 | 済み。残りは使えない | 6-max Cash Preflop Symmetric 100bb Product の BTN open・BB callの16 flop、48本の正解 |
| 組の決め方の比べ直しの固定の組の選び直しと比べ | $5（判断「固定の組の選び直しと比べの範囲と上限」） | 実績 約$3.70（正解の解き直し 約$1.43、固定の組の選び直しの再現の段 約$0.29、本体 約$1.23、128 boardの比べの4 × 8 約$0.20、手札だけの組の試し 約$0.04、手札だけの組の4本 約$0.31、128 boardの比べの8 × 4 約$0.20） | 済み（判断「固定の組の選び直しと比べの起動」、判断「固定の組の選び直しと128 boardの比べの起動」、判断「128 boardの比べの起動」、判断「組の決め方の比べ直しの結果のまとめ方」）。残り約$1.30は使わない | 正解は12本を解き直した（最初の見積りは5本で約$0.6） |
| 3人以上のleafの作り直し | $5（判断「3人以上のleafの作り直しの進め方と上限」） | 実績 約$2.2（2人のleafの差を読み替えるmodeの直しの解き直し 約$1.18、実現率のmodelの解き直し 約$1.0） | どちらも済んだ。基準を全部は満たさず、cashの確かめは行わない。残り約$2.8は使わない | 自前の3人の解は手元だけ（$0） |
| 学習の中で3人のflopを解く形 | $8（判断「学習の中で3人のflopを解く形と上限」） | 実績 約$4.07（止まった1回目 約$0.51、2回目 約$1.75、100bb cashの卓の誤った起動 約$0.21、100bb cashの卓 約$1.60） | 6-max Tournament ICM Preflop Asymmetric General の解き直しと100bb cashの卓は済んだ。細かくした形は手元で効かず、cloudに出さなかった。残り約$3.9は使わない | 手元の確かめは$0 |
| 6-max Cash Preflop Symmetric 100bb General での比べ | $8（判断「cashでの確かめ」） | 実績 約$3.28 | 済み。残り約$4.7は使わない | 外部の解の取得は利用者のChromeから（$0） |
| 判断「6-max Cash Preflop Symmetric 100bb General での、callの値の外れ」の続きの調べ | $4（判断「callの値の外れの続き」） | 実績 約$2.45 | 済み。残り約$1.55は使わない | 手元の調べは$0 |
| 測る道具をそろえる方策のcloudの部分（100bb cashの卓を実際の配り方で採点） | $5（判断「測る道具をそろえる方策の、cloudの部分」） | 実績 約$2.46 | 済み。残り約$2.5は使わない | 学習2,000 iterationと採点。手元の部分は$0 |
| 札の配り方を補正する方策：6-max Cash Preflop Symmetric 20bb Bench の解き直しと採点 | $5（判断「補正の解き直しと採点をcloudで行うか」） | 実績 約$1.75 | 済み。残りは使わない | 止まった3回の起動 約$0.49を含む |
| 札の配り方を補正する方策：100bb cashの卓の解き直しと採点 | $5（判断「補正を100bb cashの卓でも測るか」） | 実績 約$3.79 | 済み。残りは使わない | 回収された2つの起動 約$0.76を含む |
| 6-max Cash Preflop Symmetric 100bb Simple（製品の解を外部の解で確かめる） | $5（判断「物差しの整理と、100bb cashの物差し」） | 実績 約$3.9 | 済み。残りは使わない | 外部の解の取得は利用者のChromeから（$0）。Spotの回収で11台を使った。[記録](simple-cash-20261202/README.md) |
| 6-max Cash Preflop Symmetric 100bb Simple の採点のやり直し（4,096 board） | $1（判断「物差しの整理の後の手」） | 実績 約$0.76 | 止めた。採点の81分目でSpotとして回収され、上限の残りではやり直せない。残り約$0.24は使わない | S3に残した解を採点するだけで、学習はしない。[記録](simple-cash-20261202/README.md#経過回収で終わらなかった) |
| 3人のflopを学習の中で解く方策のcloudの段（6-max Cash Preflop Symmetric 100bb General の解き直し） | $5（判断「物差しの整理の後の手」） | 実績 約$4.2（推測） | 済み（12-04）。残りは使わない | 回収が3回あり、保存した状態を読めない不具合を直して初めから解き直した。[記録](leaf3-m3-20261129/README.md#経過) |
| 手のまとめ方を細かくした比べの、cloudへ移した残り（50%の木とeの木の学び直し61本） | $3（判断「手のまとめ方の学び直しをcloudへ移すか」） | 実績 約$0.87 | 済み（12-08）。残りは使わない | 回収なし。`c7a.16xlarge`、us-east-1b、56分。[記録](hand-split-20261208/README.md#経過) |
| 手のまとめ方を細かくした比べの続きの確かめ（50%の木、iterationを倍にする形、boardを4倍にする形、seedを変えた形） | $2（判断「手のまとめ方を細かくした比べの後の手」） | 実績 約$0.91 | 済み（12-08）。残りは使わない | 回収なし。`c7a.16xlarge`、us-east-1c、61分。[記録](hand-split-20261208/README.md#続きの結果) |
| 学習のboardを64にした解き直し（6-max Cash Preflop Symmetric 100bb Simple、boardを64にした解とseedを変えた解） | $8（判断「手のまとめ方を細かくした比べの後の手」。伝えた見積りの上の端と読んだ） | 実績 約$6.2（推測） | 済み（12-08）。残りは使わない | 回収6回。us-east-2で型が取れない時間が1回あった。[記録](boards64-simple-20261208/README.md#経過) |
| 学習のboardの配り方（等間隔）の確かめ（50%の木の17本を、boardを独立に引く形で学び直す） | $1（判断「等間隔の配り方の確かめ」） | 実績 約$0.71（推測） | 済み（12-09）。残りは使わない | 回収なし。`m7a.16xlarge`、us-east-1a、27分。[記録](board-sampling-20261209/README.md#経過) |
| ICMの解を確かめる方策の段2の、解き直しと採点（6-max Tournament ICM Preflop Asymmetric Checkdown、3つ全部の補正） | $1.5（判断「ICMの段2の解き直しと採点の場所と上限」） | 実績 約$0.27（推測） | 済み（12-10）。残りは使わない | 回収なし。`c7a.12xlarge`、us-east-1b、24分。[記録](icm-fold-cards-20261209/README.md#経過) |
| ICMの解を確かめる方策の段3（6-max Tournament ICM Preflop Asymmetric Generalを、補正ありと補正なしで解く。実際の配りでの採点） | $10（判断「ICMの段3の上限」） | 実績 約$8.3 | 済み（12-10）。残りは使わない | 回収3回（解く側1回、採点2回）。こちらのscriptの不備で止まった採点の起動が1回（約$0.10）。`m7a.8xlarge`と`c7a.8xlarge`、us-east-2。[記録](icm-flop-20261210/README.md#費用) |
| 計 | | 実績 約$58.1 | | |

- 実績は手元のPCの記録からの見積りで、AWSの請求とは突き合わせていない。
- 承認を受けていない見積り：組の決め方の比べ直しの16倍の段 $2.0〜3.7、全体の解 約$9.2、3bet・4betの複数sizeの正解の解き直し$1.8〜5.4。どれも記録からの外挿である。組の決め方の比べ直しの2つは、行わないことになった（判断「検証の進め方」）。
- 本線の方策（[計画](plan.md#本線の方策)）でcloudを使うときは、方策ごとに見積りを出して上限の承認を受ける。2026-12-03に、上の表の最後の2つの上限の承認を受けた（判断「物差しの整理の後の手」）。
- 2026-12-02までの合計は、札の配り方を補正する方策の2つ（6-max Cash Preflop Symmetric 20bb Bench と100bb cashの卓）を足し忘れて約$26.4と書いていた。正しくは約$31.9である。
- 測る道具をそろえる方策のcloudの部分（製品の大きさの木を今の決め方で解き直し、実際の配り方で採点する）は、seedが1つ、上限$5で承認を受けて（判断「測る道具をそろえる方策の、cloudの部分」）、約$2.46で終わった。起動前の見込みは約$2.6、最大は約$4.4だった（[費用と止め方](real-deal-20261128/README.md#費用と止め方)）。
- 3人のflopを学習の中で解く方策のcloudの段の見積り：6-max Cash Preflop Symmetric 100bb General の解き直しが約$3.2（[記録](leaf3-m3-20261129/README.md#cloudの段6-max-cash-preflop-symmetric-100bb-general-の解き直し)）。2026-12-03に、上限$5で承認を受けた。前の案の 6-max Tournament ICM Preflop Asymmetric General（約$2.7）は、同じ日に物差しの木に合わせて外した。実績は約$4.2である。見込みより多いのは、読めない状態の分（約$0.97）と、回収で失った学習の分である。
- cloudはAWSのSpotだけを使う（判断「cloudで使う機械」）。手順は[開発手順](../../docs/development.md)5.5節にある。起動の前に「使った額 + 次の見積り < 上限」を確かめる。機械は決めた分数で自分を止める設定にし、終わったらinstance、volume、launch template、Spot requestが残っていないことを確かめる。

## 費用の台帳

次の表は、実行ごとの費用と累計である。機械は、断りが無ければAWS us-east-2のSpotである。「回収」は、Spotの機械が途中で取り上げられたことを指す。
時間の欄の「—」は、手元のPCの記録（local-only）にあり、ここへ写していないことを示す。

| 日付 | run | 機械 | 時間 | $ | 累計 |
|---|---|---|---:|---:|---:|
| 2026-11-19 | 6人の決勝卓での外部の解との比べの計時（20 iteration、5通り） | `m7a.2xlarge`、`c7a.4xlarge`、`c7a.8xlarge`、`c7a.16xlarge` | — | 0.66 | $0.66 |
| 2026-11-19 | 6人の決勝卓での外部の解との比べの失敗した起動 | — | — | 0.25 | $0.91 |
| 2026-11-19 | 6人の決勝卓での外部の解との比べの1回目のpass（2000 iteration。終わった直後に回収） | `c7a.16xlarge`、64 thread | 2時間17分（solve） | 1.75 | $2.66 |
| 2026-11-19 | 6人の決勝卓での外部の解との比べの2回目のpass（2000 iteration）、行動の値、評価 | `c7a.8xlarge`、32 thread | 3時間40分（solve） | 1.82 | $4.48 |
| 2026-11-19 | 6人の決勝卓での外部の解との比べのdiskとS3 | — | — | 数cent | 約$4.5 |
| 2026-11-21 | leafの1回目の起動（点検4の値の出力まで。PC側の照合の誤りでsolveを始めずに終了） | `c7a.8xlarge`、us-east-2c | — | 約0.21 | 約$4.7 |
| 2026-11-21 | leafの解き直し（1000 iteration、行動の値、評価。回収なし） | `c7a.8xlarge`、us-east-2c、$0.417〜0.423/時 | 2時間10分 | 約0.92 | 約$5.6 |
| 2026-11-21 | leafのdisk | — | — | 約0.02 | 約$5.65 |
| 2026-11-21 | sizeを挟む方法の正解の測定の最初の起動（16分で回収） | `c7a.16xlarge` | 16分 | 0.25 | 約$5.9 |
| 2026-11-21 | sizeを挟む方法の正解の測定の最初のrun | — | — | 0.66 | 約$6.55 |
| 2026-11-21 | sizeを挟む方法の正解の測定の2番目のrun | — | — | 0.73 | 約$7.3 |
| 2026-11-21 | sizeを挟む方法の正解の測定の3番目のrun（rainbowの4 flop。回収なし） | `m7a.16xlarge`、$0.906/時 | 58分 | 0.89 | 約$8.2 |
| 2026-11-21 | 組の決め方の比べ直しの正解の解き直し：確認の1 flop、6-max Tournament ICM Preflop Asymmetric Product の UTG open・HJ 3bet・UTG call、6-max Cash Preflop Symmetric 100bb Product の UTG open・SB 3bet・UTG callとUTG open・CO 3bet・UTG 4bet・CO call、6-max Cash Preflop Asymmetric Product の UTG open・BB call、6-max Cash Preflop Symmetric 100bb Product の HJ open・BB call | `c7a.8xlarge`、us-east-2c、$0.423/時 | 1時間46分 | 0.74 | 約$8.9 |
| 2026-11-21 | 正解の解き直し：設定fileの改行の誤りで、jobの前に止めた起動 | `c7a.8xlarge` | 1分 | 0.01 | 約$8.95 |
| 2026-11-21 | 正解の解き直し：6-max Tournament ICM Preflop Asymmetric Product の HJ open・BB callとUTG open・HJ 3bet・BTN 4bet・HJ callの43 flop（後者が収束しないので手で止めた） | `c7a.8xlarge` | 38分 | 0.26 | 約$9.2 |
| 2026-11-21 | 正解の解き直し：6-max Tournament ICM Preflop Asymmetric Product の UTG open・HJ 3bet・BTN 4bet・HJ callの残り21 flop（1 solveの上限10分） | `c7a.8xlarge` | 22分 | 0.15 | 約$9.35 |
| 2026-11-21 | 正解の解き直し：6-max Cash Preflop Asymmetric Product の HJ open・BTN 3bet・HJ call、6-max Cash Preflop Symmetric 100bb Product の BTN open・BB 3bet・BTN call、CO open・BB 3bet・CO call、HJ open・CO 3bet・HJ call、HJ open・BB 3bet・HJ 4bet・BB call | `c7a.8xlarge` | 32分 | 0.23 | 約$9.6 |
| 2026-11-21 | 正解の解き直しのdiskとIP address | — | — | 約0.04 | 約$9.6 |
| 2026-11-21 | 固定の組の選び直しの再現の段：jobのscriptの誤りで、学習の前に止まった起動 | `c7a.8xlarge`、us-east-2c、$0.429/時 | 10分 | 0.07 | 約$9.7 |
| 2026-11-21 | 固定の組の選び直しの再現の段：学習5本と診断5本（diskとIP addressを含む） | `c7a.8xlarge` | 29分 | 約0.22 | 約$9.9 |
| 2026-11-21〜22 | 固定の組の選び直しの本体：学習111本と診断111本（回収なし。diskとIP addressを含む） | `c7a.8xlarge`、us-east-2c、$0.429/時 | 2時間47分 | 1.23 | 約$11.1 |
| 2026-11-22 | 128 boardの比べ：SPRの低い5 lineの4 × 8、128 board、学習5本と診断5本（回収なし。diskとIP addressを含む） | `c7a.8xlarge`、us-east-2c、$0.441/時 | 26分 | 約0.20 | 約$11.3 |
| 2026-11-22 | 手札だけの組の試し：6-max Tournament ICM Preflop Asymmetric Product の HJ open・BB callの基準の段、学習1本と診断1本（回収なし） | `c7a.2xlarge`、us-east-2c、$0.132/時 | 15分 | 約0.04 | 約$11.3 |
| 2026-11-22 | 手札だけの組の4本：6-max Cash Preflop Asymmetric Product の HJ open・BTN 3bet・HJ call、6-max Cash Preflop Symmetric 100bb Product の HJ open・BB callとUTG open・SB 3bet・UTG callの基準の段と、4本の128 board（学習7本と診断7本。回収なし） | `c7a.4xlarge`、us-east-2c、$0.273/時 | 67分 | 約0.31 | 約$11.6 |
| 2026-11-22 | 128 boardの比べ：SPRの低い5 lineの8 × 4、128 board、学習5本と診断5本（回収なし） | `c7a.8xlarge`、us-east-2c、$0.441/時 | 26分 | 約0.20 | 約$11.8 |
| 2026-11-22 | 3人以上のleaf：2人のleafの差を読み替えるmodeの直しの解き直し（6-max Tournament ICM Preflop Asymmetric General、1000 iteration、行動の値、評価。回収なし） | `c7a.8xlarge`、us-east-2c、$0.441〜0.449/時 | 2時間36分 | 約1.18 | 約$13.0 |
| 2026-11-22 | 3人以上のleaf：実現率のmodelの解き直し（同じ。回収なし） | `c7a.8xlarge`、us-east-2c、$0.449/時 | 2時間11分 | 約1.0 | 約$14.0 |
| 2026-11-23 | 学習の中で3人のflopを解く形：6-max Tournament ICM Preflop Asymmetric General の解き直しの1回目（解き直し3回目に、配れる手が無いleafで止まった。直して起動し直した） | `c7a.8xlarge`、us-east-2c、$0.462/時 | 1時間6分 | 約0.51 | 約$14.5 |
| 2026-11-23 | 学習の中で3人のflopを解く形：6-max Tournament ICM Preflop Asymmetric General の解き直しの2回目（1000 iteration、行動の値、評価。回収なし） | `c7a.8xlarge`、us-east-2c、$0.462/時 | 3時間47分 | 約1.75 | 約$16.3 |
| 2026-11-23 | 学習の中で3人のflopを解く形：100bb cashの卓の1回目（木の無い条件のfileを送った誤り。途中で止めて消した） | `c7a.8xlarge`、us-east-2c、$0.470/時 | 27分 | 約0.21 | 約$16.5 |
| 2026-11-23 | 学習の中で3人のflopを解く形：100bb cashの卓のoffと学習の中で3人のflopを解く形（各1000 iteration、評価。回収なし） | `c7a.8xlarge`、us-east-2c、$0.470/時 | 3時間24分 | 約1.60 | 約$18.1 |
| 2026-11-23〜24 | 6-max Cash Preflop Symmetric 100bb General：offと学習の中で3人のflopを解く形（各1000 iteration、行動の値、評価。回収なし） | `c7a.8xlarge`、us-east-2c、$0.474/時 | 6時間55分 | 約3.28 | 約$21.4 |
| 2026-11-24 | 続きの調べ：offと学習の中で3人のflopを解く形の1000 iterationの読み直しと一番得な続きの値、1500 iterationまでの続き3本（回収なし。PC側のlauncherが途中で止まり、機械は自分を止める設定で終わった。残ったlaunch templateは手で消した） | `c7a.8xlarge`、us-east-2c、$0.489/時 | 約4時間55分 | 約2.45 | 約$23.9 |
| 2026-11-29 | 測る道具をそろえる方策：100bb cashの卓の学習（2,000 iteration）と、実際の配り方での採点（回収なし。diskとIP addressを含む） | `c7a.8xlarge`、us-east-2c、$0.541〜0.537/時 | 4時間28分 | 約2.46 | 約$26.4 |
| 2026-11-29 | 札の配り方を補正する方策：6-max Cash Preflop Symmetric 20bb Bench の解き直しと採点（2台。1台目は、止まった3回の後、4回目の起動で終わった） | `c7a.8xlarge`、us-east-2c | 計3時間17分 | 約1.75 | 約$28.2 |
| 2026-11-29 | 札の配り方を補正する方策：100bb cashの卓の解き直しと採点（2台。回収2回、同じ型とzoneで取り直した） | `c7a.8xlarge`、us-east-2c、約$0.53/時 | 計7時間7分 | 約3.79 | 約$31.9 |
| 2026-12-02〜03 | 6-max Cash Preflop Symmetric 100bb Simple：学習（2,000 iteration）、値、実際の配りでの採点（1,024 board）。11台。回収8回、こちらで止めた起動2回。diskとIP addressを含む | `c6i`、`c6a`、`c7i`の`.8xlarge`、us-east-2、$0.36〜0.42/時 | 計9時間27分 | 約3.9 | 約$35.8 |
| 2026-12-08 | 手のまとめ方を細かくした比べの、cloudへ移した残り（50%の木とeの木の学び直しと診断61本。回収なし。diskとIP addressを含む） | `c7a.16xlarge`、us-east-1b、$0.930/時 | 56分 | 約0.87 | 約$41.7 |
| 2026-12-08 | 手のまとめ方を細かくした比べの続きの確かめ（50%の木の学び直し51本。回収なし。diskとIP addressを含む） | `c7a.16xlarge`、us-east-1c、$0.886/時 | 61分 | 約0.91 | 約$42.6 |
| 2026-12-08 | 学習のboardを64にした解き直し：seedを変えた解（2,000 iterationと値。4台、回収3回。diskとIP addressを含む） | `c6i`、`c6a`、`c7i`の`.8xlarge`、us-east-2、$0.378〜0.468/時 | 計5時間52分 | 約2.5 | 約$45.1 |
| 2026-12-08 | 学習のboardを64にした解き直し：boardを64にした解（2,000 iterationと値。4台、回収3回。diskとIP addressを含む） | `c6i.8xlarge`、`c7i.8xlarge`、`m6a.16xlarge`、us-east-2、$0.412〜1.045/時 | 計8時間3分 | 約3.7 | 約$48.8 |
| 2026-12-09 | 学習のboardの配り方の確かめ（50%の木の学び直し17本。回収なし。diskとIP addressを含む） | `m7a.16xlarge`、us-east-1a、$1.532/時 | 27分 | 約0.71 | 約$49.5 |
| 2026-12-10 | ICMの解を確かめる方策の段2：今の解の採点、3つ全部の補正での解き直し（300 iteration）、解き直した解の採点（回収なし。diskとIP addressを含む） | `c7a.12xlarge`、us-east-1b、$0.646/時 | 24分 | 約0.27 | 約$49.8 |
| 2026-12-10 | ICMの解を確かめる方策の段3：補正ありの解と補正なしの解（各1,000 + 1,000 iteration、行動の値、評価）、実際の配りでの採点（7台、回収3回、止まった起動1回。diskとIP addressと転送の約$0.2を含む） | `m7a.8xlarge`（us-east-2a・2b・2c、$0.657〜0.716/時）、`c7a.8xlarge`（us-east-2b、$0.538/時） | 計11.8時間 | 約8.3 | 約$58.1 |
| 2026-12-10 | 8人の決勝卓、約11bbの卓：製品の既定の解と、3人以上のflopの直しの削った形の解（1,000 + 1,000 + 1,000 iteration、行動の値、評価。4台、回収3回。diskとIP addressを含む） | `c7a.8xlarge`、us-east-2a・2c、$0.503〜0.552/時 | 計4時間11分 | 約2.4 | 約$60.5 |
| 2026-12-10 | 8人の決勝卓、約24bbの卓の最初の2回の起動：起動直後の試しだけで終わった起動（見積りの漏れ。2台、回収1回、こちらで止めた起動1回）と、起動し直して19分で回収された起動（diskとIP addressを含む） | `c7a.8xlarge`、us-east-2a・2b・2c、$0.503〜0.552/時 | 計4時間34分 | 約2.7 | 約$63.2 |
| 2026-12-11 | 8人の決勝卓、約13bbの卓：製品の既定の解と、3人以上のflopの直しの削った形の解（1,000 + 1,000 + 1,000 iteration、行動の値、評価。2台、回収1回。diskとIP addressを含む） | `m7a.8xlarge`、us-east-2b・2c、$0.650〜0.734/時 | 計5時間12分 | 約3.9 | 約$67.1 |
| 2026-12-11 | 8人の決勝卓、約16bbの卓：同じ形（3台、回収2回。diskとIP addressを含む） | `m7a.8xlarge`・`c7a.8xlarge`、us-east-2b・2c、$0.551〜0.734/時 | 計6時間5分 | 約4.6 | 約$71.7 |
| 2026-12-11 | 8人の決勝卓、stackが揃った約15bbの卓：同じ形（2台、回収1回。diskとIP addressを含む） | `m7a.8xlarge`・`c7a.8xlarge`、us-east-2b・2c、$0.551〜0.734/時 | 計14時間55分 | 約11.2 | 約$82.9 |
| 2026-12-11 | 8人の決勝卓、約24bbの卓：3回目の起動（製品の既定の解、行動の値、評価、削った形の800 iterationを過ぎた所まで。1台、回収なし、計算機が自分で止まる時刻まで。diskとIP addressを含む） | `m7a.8xlarge`、us-east-2b、$0.721/時 | 15時間41分 | 約11.5 | 約$94.4 |
| 2026-12-15 | 8人の決勝卓、約16bbの卓：削った形の収束の確かめ（0から2,000 iteration、表を固定した枝2つ、4つの点の行動の値と評価。12-11と12-15、13台、回収11回。diskとIP addressを含む） | `c7a.8xlarge`、us-east-2a・2c、$0.513〜0.547/時 | 計9時間30分 | 約5.3 | 約$99.7 |
| 2026-12-16 | 8人の決勝卓、約24bbの卓の続き：削った形の残りのiteration、行動の値と評価（追加$4の内。12-11、12-15、12-16の4台、回収3回。diskとIP addressを含む） | `c7a.8xlarge`（1台は`m7a.8xlarge`で5分）、us-east-2c、$0.520〜0.642/時 | 計 約5.8時間 | 約3.3 | 約$103.0 |

- 6人の決勝卓での外部の解との比べの内訳は、手元のPCの`E:\solvers-data\p2-verify\w\cloud\`の記録による。leafは`E:\solvers-data\p2-verify\leaf3\cloud\w-leaf3b\`、sizeを挟む方法の正解の測定は`E:\solvers-data\p2-verify\n4\stage-c\cloud\budget.md`、組の決め方の比べ直しの正解の解き直しは`E:\solvers-data\p2-verify\step4\b0\REPORT-b0.md`、固定の組の選び直しは`E:\solvers-data\p2-verify\step4\b1\REPORT-b1.md`、128 boardの比べと手札だけの組は`E:\solvers-data\p2-verify\step4\b2\REPORT-b2.md`（launcherの記録の、instanceの起動から削除までの時間）による。組の決め方の比べ直しは回収が無かった。測る道具をそろえる方策の100bb cashの卓は`E:\solvers-data\p2-verify\real-deal\cloud\k1-s0\`、6-max Cash Preflop Symmetric 100bb Simple は`E:\solvers-data\p2-verify\simple\cloud\simple-s0\aws\`の記録による。
- 12-08の行の累計は、この表に無い2つの手（6-max Cash Preflop Symmetric 100bb Simple の採点のやり直し 約$0.76、3人のflopを学習の中で解く方策のcloudの段 約$4.2）を含む。手のまとめ方を細かくした比べは`E:\solvers-data\p2-verify\hand-split\cloud\out\vm.log`、続きの確かめは`E:\solvers-data\p2-verify\hand-split\cloud-boards\run.log`、学習のboardを64にした解き直しは`E:\solvers-data\p2-verify\simple\cloud\simple-s1\aws\vm.log`と`simple-b64\aws\vm.log`（機械ごとの起動から回収または削除までの時間と、起動時の値段）による。学習のboardの配り方の確かめは`E:\solvers-data\p2-verify\hand-split\cloud-sampling\run.log`による。
- 基準の機械は`c7a.8xlarge`（us-east-2c）である。使える記憶は約52.8 GBで、それを超えるsolve（rainbowのflopの複数size）は`m7a.16xlarge`で解いた。`c7a.16xlarge`は、取りやすさの点数が低いzoneで、起動の直後に回収されやすかった。

## cloudに残っているもの

2026-12-08の確かめ（学習のboardを64にした解き直しの後）で、us-east-2とus-east-1に、instance、volume、開いているSpot request、このrunのlaunch templateは無い（us-east-1の`solvers-build`は前からあるもので、触っていない）。S3には、2026-12-01の確かめ（判断「補正の続き（既定の向き、狭いrange、boardの分、S3に残ったもの）」）で残っていたものと、6-max Cash Preflop Symmetric 100bb Simple の解きのものがある。
それより前に消したもの：2026-11-23に、利用者の許し（判断「S3に残した状態」）を受けて、`p2v-w-main/results/W/B.state`、`p2v-w-leaf3b/results/W/L.state`、`p2v-self3-b/`、`p2v-self3-c/`（計 約32 GB）を消した。学習の中で3人のflopを解く形の`p2v-self3-d/`と`p2v-self3-d2/`（判断「S3の`p2v-self3-d2/`」）、100bb cashの卓の`p2v-k1-d/`、`p2v-k1-d2/`、`p2v-g-d/`（判断「callの値の外れの続き」）も消した。判断「補正の続き（既定の向き、狭いrange、boardの分、S3に残ったもの）」で、学習の状態4つ（100bb cashの卓の2つ、6-max Cash Preflop Symmetric 20bb Bench の2つ）とseedを変えた後者の解を消した（約18 GB）。同じbucketにあった11月7〜8日のprefix（約79 GB）は、その判断で見たときには、もう無かった。

| もの | 大きさ | 費用 | 残している理由 |
|---|---:|---:|---|
| `p2v-k1-s0/`、`p2v-k1fc-c/`、`p2v-b7fc-a/`、`p2v-b7fc-c4/`（100bb cashの卓と6-max Cash Preflop Symmetric 20bb Bench の、今のmodelの解と補正を入れた解） | 計 約8.9 GB | 月 約$0.21 | 採点をやり直すときに要る |
| `p2v-g-c/`（6-max Cash Preflop Symmetric 100bb General の続きの調べの解と記録） | 約94 MB | 月 約$0.002 | 手元に写した。消してよい |
| `p2v-k1fc-a/`（100bb cashの卓の採点の記録） | 約0.2 MB | ほぼ0 | 手元に写した |
| `p2v-simple-s0/`（6-max Cash Preflop Symmetric 100bb Simple の解） | 約3.8 GB | 月 約$0.09 | 学習の状態（7.1 GiB）は、2026-12-03に消した（判断「物差しの整理の後の手」） |
| `p2v-simple-s1/`、`p2v-simple-b64/`（学習のboardを64にした解き直しの解と学習の状態） | 計 約21 GiB（うち学習の状態 7.1 GiB × 2） | 月 約$0.49 | 解は手元に写した。学習の状態を消してよいかを伺っている |
| `p2v-f8-lead11/`（8人の決勝卓の約11bbの卓の解と記録） | 約0.9 GiB | 月 約$0.02 | profileと行動の値は手元に写した。製品の既定の解のflop以降の戦略（0.6 GiB）は、ここにだけある |

**2026-12-17の確かめ。** S3の一覧を取り直した。上の表は12-10までの記録で、今の中身と合っていない。

- 上の表のうち、`p2v-k1-s0/`、`p2v-k1fc-c/`、`p2v-b7fc-a/`、`p2v-b7fc-c4/`、`p2v-g-c/`、`p2v-k1fc-a/`の6つは、一覧に無かった。消した記録は無い。原因は、置いてから14日たったものを自動で消す設定である（同じ日に分かった。下の「消えた理由と、残りが消える日」）。手元には、これらのprofileと記録はあるが、flop以降の戦略の大きいfileは見当たらない（名前で探した範囲）。「採点をやり直すときに要る」とした4つの解は、やり直すなら解き直しになる（推測）。
- 今あるものは、下の表のとおりである。計 約79.6 GiBで、月に約$1.97である（1 GBあたり月$0.023で計算）。うち学習の状態は7つで、計 約53.2 GiB（月に約$1.31）。

| もの | 大きさ | 中身 |
|---|---:|---|
| `p2v-f8-lead11/`、`p2v-f8-short13/`、`p2v-f8-micro16/`、`p2v-f8-eq15/`（8人の決勝卓の約11bb、約13bb、約16bb、stackが揃った約15bbの卓） | 0.9、1.5、1.3、5.8 GiB | 解と記録。大きいのは、製品の既定の解のflop以降の戦略 |
| `p2v-f8-mixed2/`、`p2v-f8-mixed/`（8人の決勝卓の約24bbの卓） | 16.1 GiB、ほぼ0 | 製品の既定の解のflop以降の戦略（4.8 GiB）と、削った形の学習の状態（10.6 GiB） |
| `p2v-keep/`（約24bbの卓の、12-11の途中の学習の状態の写し） | 10.6 GiB | 学習の状態1つ |
| `p2v-f8-micro16x/`（約16bbの卓の、削った形の収束の確かめ） | 5.5 GiB | 学習の状態2つ（2.4 GiB × 2）と記録 |
| `p2v-m3-cloud/`（6-max Cash Preflop Symmetric 100bb General の解き直し） | 13.2 GiB | 学習の状態（13.1 GiB）と、解と行動の値 |
| `p2v-simple-s0/`、`p2v-simple-s1/`、`p2v-simple-b64/`（6-max Cash Preflop Symmetric 100bb Simple） | 3.5、10.6、10.6 GiB | 解（各3.5 GiB）と、学習の状態2つ（7.1 GiB × 2） |
| `p2v-score2/` | ほぼ0 | 小さい記録だけ |

**同じ日の後。** 利用者の許しを受けて（判断「S3の学習の状態を消す（12-17）」）、上の表の学習の状態7つを消した。`p2v-f8-micro16x/`の2つ、`p2v-f8-mixed2/`の1つ、`p2v-keep/`の1つ、`p2v-m3-cloud/`の1つ、`p2v-simple-s1/`と`p2v-simple-b64/`の各1つである。消した後の一覧に、学習の状態は無い。残りは計 約26.4 GiBで、月に約$0.65である。解と記録は残してある。

**消えた理由と、残りが消える日（12-17）。** S3の置き場所は、置いてから14日たったものを自動で消す設定になっている。Spotの途中の状態を置くために作ったときの設定である（[設定の記録](../p2-abstraction-2026-11/bench/aws/s3-ckpt-setup.sh)）。fileごとの情報に、消える日が出る。上の6つが無かったのは、この設定で消えたためである。残っている解と記録も、同じ設定で消える。手元に無いのは、flop以降の戦略のfile 8つ（計 約23.5 GiB）である。

| flop以降の戦略のfile | 大きさ | 消える日（日本時間の9時） |
|---|---:|---|
| `p2v-simple-s0/`（6-max Cash Preflop Symmetric 100bb Simple の解） | 3.53 GiB | 12-31（元は12-17。下の置き直しで延びた） |
| `p2v-simple-s1/`、`p2v-simple-b64/`（同じ木の解き直しの解） | 3.53 GiB × 2 | 12-23 |
| `p2v-f8-lead11/`（8人の決勝卓の約11bbの卓） | 0.61 GiB | 12-25 |
| `p2v-f8-short13/`、`p2v-f8-micro16/`、`p2v-f8-mixed2/`、`p2v-f8-eq15/`（約13bb、約16bb、約24bb、stackが揃った約15bbの卓） | 1.20、0.90、4.81、5.43 GiB | 12-26 |

`p2v-simple-s0/`は、12-17の9時に消えるところだった。同じ場所へ置き直して、消える日を12-31に延ばした（中身と大きさは同じ。S3の中の写しなので、転送の費用は掛からない）。判断「S3の学習の状態を消す（12-17）」の「解は残す」に合わせた一時の手当てで、利用者には伺っていない。残りをどうするかは、[判断とお願い](decisions.md#判断待ち)で伺っている。
