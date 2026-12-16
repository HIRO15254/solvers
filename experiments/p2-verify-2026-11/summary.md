# 今までの結果のまとめ（2026-12-06）

この検証で分かったことを、問いごとにまとめる。詳しい数と手順は、各実験のREADMEにある。言葉の意味は[用語](glossary.md)にある。
外部の解の値と、外部の解と比べた数値は、ここには書かない（[入口](README.md#書かないもの)）。その結果は向きと大小だけを書き、数値のある記録の場所を各節の終わりに示す。

## 結論

- 解の選び方（seed）は、Preflopの判断を左右しない。seedだけが違う2つの解でPreflopを席ごとに入れ替えたときの値の変化は、最大で約0.05 bb/100である。NashConv（約2 bb/100）の約40分の1にあたる。
- 判断を左右しうるのは、leafの誤差である。leafの誤差による損失の期待値は2.5〜6.2 bb/100で、seedの誤差による損（0.28 bb/100）の約10倍以上あり、NashConvより大きい。
- 外部のICMの解との差は、収束不足ではない。1回目のpass、2回目の1000 iteration、最後の3点で、外部の解との距離は同じだった。
- 差は、blindがcallして3人以上でflopに進む判断に集まる。原因は、3人以上のflopをcheckdownで終える決まりである。checkdownはcallの値を高く出すので、私たちの解は外部の解よりずっと多くcallする。
- この差は3人に固有ではない。外部の解の値で採点すると、2人のflopでもcheckdownは同じ向きに同じ程度ずれる。「Postflopを打たない」ことの誤差である。
- 2人のleafの「flopの近似 − checkdown」を3人以上のleafへ読み替える実験用のmodeは、先に決めた基準を全部満たした。ただし引きすぎて、3人以上でflopに進むlineが外部の解より少なくなった。平均を取るrangeを替えても直らない。利用者の選択で、原因の確認までで区切った（判断「3人以上のleafの引きすぎの扱い」）。製品の3人以上のflopをcheckdownで終える決まりは変えていない。
- 3人のflopのleafを学習の中で粗い3人のPostflopで解く実験用のmodeは、外部の解の戦略（cold callの頻度と3人以上でflopに進む割合）に近づけた。callの値の基準は外れたが、外れは打たない手の値の測り方から来ており、実際に打たれる手ではoffより外部の解に近い。NashConvはoffより大きく、主に収束が遅いためとみられる。利用者の判断で、いったん閉じた（判断「学習の中で3人のflopを解く形の閉じ方」）。製品の3人以上のflopをcheckdownで終える決まりは変えていない。
- 片側だけsizeを増やした木で挟む方法は、不等式は成り立つが、classごとの差を測れない。range全体の値の差は小さいのに、classごとの差はその約10倍ある。
- SRPのsizeの差は、複数sizeの正解を直接解いて測った。SRPのKPIはsizeの差と同じ大きさで、3bet・4betの記録の値より小さい。記録の1 sizeの正解の粗さは、SRPの1本（6-max Cash Preflop Symmetric 100bb Product の BTN open・BB call）の手のまとめ方の誤差を動かさなかった。
- 製品の組の決め方と固定の組の比べ直しは、正解12本の解き直し、固定の組の選び直し、128 boardでの比べ直しと手札だけの組まで済んだ。正解の精度を上げても、製品の組の決め方と固定の組の優劣はほぼ変わらない。選び直しで変わるのは、SPRの低い5 lineだけである（4 × 8、低SPRの規則なし）。8 × 4は128 boardで4 × 8より悪く、選択は4 × 8で確かめられた。選び直した固定の組は、SPRの低い5 lineでは128 boardで製品の組の決め方より良い。12本全体では、128 boardでの製品の組の決め方との差が範囲内になった。lineごとには、6-max Cash Preflop Symmetric 100bb Productと6-max Cash Preflop Asymmetric ProductのSRP・3betで製品の組の決め方のほうが良いままである。手札だけの組は4本のうち3本で製品の組の決め方と固定の組の両方より悪く、床として振る舞った。
- flopの近似は、flopとturnで手を組に分けるとき、まだ配られていない札の影響を受けていた（11-27に見つけた）。見えている札だけで分ける決め方は、組の決め方の比べ直しと同じ12本で今の製品の組の決め方より悪くならず、128 boardでは少し良い。HU Cash Preflop Symmetric 20bb Benchでは、Preflopの戦略はseedのゆれより小さくしか動かない。標本を増やすと悪くなる現象は、この修正では直らない。利用者の判断で、製品の決め方にした（判断「見えている札だけで組を決めるmodeを、製品の既定にするか」、11-28。製品計画の見えている札だけで組を決める決まり）。
- cloudの費用は約$58.1である（[費用](budget.md)）。
- 11-28から、精度の見直し（11-27）で挙げた6つの方策を本線にした（判断「検証の進め方」）。組の決め方の比べ直しは固定の組の選び直しと比べの結果で閉じ、sizeの傾きはflop以降のbet sizeを見直す方策に寄せ、残りの案は保留にした。方策と、その元にした誤差の源の順位は、[計画](plan.md#本線の方策)にある。
- 札の配り方の近似は、席の値を高く見せる。6-max Cash Preflop Symmetric 20bb Benchを実際の配り方で採点すると、modelとの差はBBで−2.7 bb/100、6席の和で5.6 bb/100だった。6-max Cash Preflop Symmetric 100bb Product（2,000 iteration）でも、BBで−1.9、SB・BTN・COで−1.0〜−1.3、6席の和で6.1 bb/100だった。中心は、hole card同士の重なりを見ないことによる、全員foldの回数の見積りである。戦略への効き方は、実際のgameで付け込める量の下限が、それぞれ0.32、0.90 bb/100だった。前者ではmodelのNashConvと同じくらいで、後者ではそれより小さい。大きいとは示せていない（測る道具をそろえる方策、11-29）。
- 学習の中で3人のflopを解く形で3人のflopの値が低く出た原因を、leafごとに測った（3人のflopを学習の中で解く方策の手元の段、11-29）。その席がそのleafへ来ない手（範囲の外の手）の値が低すぎ、手をまとめずに直接解いた値との共通の差は、potの1.5〜3.6%だった。来る手（範囲の中の手）の共通の差は、0.3〜0.8%である。leafの解は足りている。範囲の外の手を直す形（classごとに打ち方を変えた値と混ぜる。既定はoff）を作り、leaf 1本の値では、3つの木のうち2つで先に決めた条件を満たした。Preflopの解への効き方は、まだ測っていない。
- foldした席の札を残りの席の配り方に入れる近似の補正を、保存した解の上で測った（札の配り方を補正する方策の試し、11-29）。全員foldで終わる所では、modelの誤差の約9割が消えた（6-max Cash Preflop Symmetric 100bb Productで6席の和4.12 → 0.44 bb/100、6-max Cash Preflop Symmetric 20bb Benchで3.31 → 0.34）。続けて、補正をsolverに実験用のmode（既定はoff）で入れ、両方の木を解き直した（11-29）。modelの値の誤差は、6席の和で、20bbの木が5.59 → 0.61 bb/100、100bbの木が6.05 → 0.69に減った。後ろの席ほど、先頭でraiseする頻度が減った（それぞれ0.5〜1.5点、0.5〜2.6点）。100bbの木の今の解は、補正を入れたmodelで作った応じ方に、実際の配りで3.60 ± 0.64 bb/100付け込まれる。解き直すと2.48 ± 0.56に下がったが、差は、どちらの木でも先に決めた基準では示せなかった。外部の解との距離は、全体では変わらなかった。
- 利用者が、この補正を製品に入れる方向で進め、もう少し正確にすると決めた（判断「補正を製品に入れるか」、11-30）。残った相手同士の札の重なりを数える実験用のmodeを足し、3人以上で残る所の誤差を直した。6-max Cash Preflop Symmetric 20bb Checkdownでは、今の解は補正を入れた応じ方に0.50 ± 0.15 bb/100付け込まれ、補正を入れた解では付け込めなかった。残る誤差でいちばん大きいのは、foldした席の札がboardに出ない分である（2人で残る所で、6席の絶対値の和1.7 bb/100）。狭いrangeで始めると、solverに入れた形の補正は解を悪くする。製品の動きと仕様は、まだ変えていない。
- 狭いrangeの形とboardの分を直し、補正をchip EVのtrunkの既定にした（判断「補正の続き（既定の向き、狭いrange、boardの分、S3に残ったもの）」、12-01。`[solver] bunching`）。同じ木では、modelの値の誤差が測定のゆれの中に入った。boardの分まで入れて解いた解は、`disjoint_hands`で解いた前の解より良かった（boardの分まで見る相手に、前の解は実際の配りで1.00 ± 0.16 bb/100付け込まれ、新しい解は付け込まれなかった）。6席とも約2割の手で始める木では、付け込める量の下限が62.63（今のmodelの解）から1.94 bb/100になった。時間は、boardの分で約1%増え、3つを合わせると今のmodelの約1.9倍である（20bb、Postflopを打たない木）。
- 製品の既定の設定（`bunching`をon）の解を、外部の解と同じ選択肢の100bb cashの木（6-max Cash Preflop Symmetric 100bb Simple）で確かめた（判断「物差しの整理と、100bb cashの物差し」、12-03）。外部の解との距離は、選択肢が合わなかった6-max Cash Preflop Symmetric 100bb Productの段より縮んだが、先に決めた線では「両方」（前に見えた差には、木の選択肢の違いとsolverの側の両方がある）だった。値は1つの係数では合わない。実際の配りとの値の差は6席の絶対値の和で2.12 bb/100（「一部」）だが、Spotの回収で採点が1,024 boardになり、雑音と区別できない。
- flop以降のbetとraiseに、その場所から残りの街でall-inになるsize（`e`）とall-inを置き、`e`がpotの100%より大きい所に50%を足した木（eの木）を、条件の木と50%の木と比べた（flop以降のbet sizeを見直す方策、12-06、手元のPC）。eの木のKPIは、2つの卓の5つの帯のどれでも50%の木と「同じ」で、木は約2割重い。小さいsizeの木がsuited connectorの値を低く見る向きは見えたが、eの木では縮まなかった（問い16）。
- suited connectorを低く見る差のうち、3bet・4betの大半は、flopの近似の手の扱いの分だった。その分は、手の組を細かくしても縮まず、学び直しの標本の総数（iteration × board数）を増やすと縮んだ。boardを4倍にすると、100bb cashの3bet・4betではほぼ消えた（12-08、問い17）。組の細かさではなく、標本の量の問題である。
- 製品の学習のboardを64にして6-max Cash Preflop Symmetric 100bb Simpleを解き直すと、Preflopの解はseedのゆれの約2倍動き、suited connectorは多く続ける向きに動いた。ただし、外部の解からは遠のき、1 iterationの時間は1.85倍になった（12-08、問い18）。
- 学習のboardを等間隔に取る今の配り方は、学習を悪くしていなかった。配り方を数えると、偏りは無く、riverの特徴だけ、1 iterationの中のばらつきが独立に引く形より大きかった（分散で最大約1.28倍）。50%の木の17本を、boardを独立に引く形で学び直しても、手のまとめ方の誤差は、どの帯でも違わなかった（12-09、[記録](board-sampling-20261209/README.md)）。

## 問い1：解の選び方は、判断を左右するか

10月の設定で、seedだけが違う2つの解（seed 0とseed 1、2000 iteration）を使った。値の単位はbb/100である。

| 測ったもの | 結果 |
|---|---|
| NashConv | seed 0の解 1.974、seed 1の解 1.901 |
| 席ごとの値の差（seed 1の解 − seed 0の解） | −0.071〜+0.044 |
| 戦略の距離（到達確率で重み付けたTV） | 全体0.80%。最大はBBのvs openの2.69% |
| Preflopだけを入れ替える | 自分の値の変化は−0.012〜+0.004。ほかの席への影響は最大−0.046 |
| leafを解き直す（500 iteration） | 入れ替えの効果は最悪−0.048。雑音の床（RMS 0.038、最大0.065）と区別できない |
| Postflopの戦略も入れ替える | 自分の値の変化は−0.022〜−0.008。ほかの席への影響は最大−0.047 |
| 1000 iterationでの効果 | 最大0.15。2000 iterationの約3倍 |

- 大半の値は、対の評価の雑音（RMS 0.015）の内側にある。最大の2つ（約−0.05）は、評価のseedとstoreを替えても同じ場所に同じ大きさで出るので、雑音ではない。
- 判断に届く誤差は、到達確率1e-4以上の178の判断点（全判断の99.94%）で測った。最善と次善のEVの差（gap）は中央値0.19 bbで、0.05 bbより小さい判断が17.0%、0.2 bbより小さい判断が50.8%ある。
- seedで最善と次善が入れ替わった判断は1.13%（open 0.61%、vs open 1.32%、vs 3bet 2.15%、vs 4bet+ 6.16%）で、損は0.28 bb/100だった。
- 記録済みのleafの誤差（classごと、2〜4% pot）を当てはめると、損失の期待値は2.5〜6.2 bb/100になる。
- 計算は手元のPCだけで、3.85時間、記憶の山は2.40 GBだった。

限界：seedの対は1つだけで、設定は10月のものである。今の製品の設定（`olh`）のseedの対は手元に無い。leafの誤差の当てはめ（帯ごとの定数、正規分布、actionの間の相関）は仮定である。

詳しくは[seedの入れ替え](n6-crossplay-20261119/README.md)と[seedの入れ替えと6人の決勝卓での外部の解との比べの報告](REPORT.md)にある。

## 問い2：外部の解と同じ卓を解くと、どこが違うか

6人でstackが不揃いのICMの卓を、外部の解と同じ木、6-max Tournament ICM Preflop Asymmetric Generalで解いた。外部の解に合わせる調整は何もしていない。

- 木を作るgeneratorを作り、外部の解が示す全node（188）で、行動者、行動の集合、all-inでないraiseの額が一致した。木はPreflopの判断5,142、flopの近似のleaf 272、slot 4.79億である。
- 手元のPCでは記憶の上限に収まらないので、cloudのSpotで解いた。1回目のpassは2000 iterationで2時間17分（64 thread、記憶の山29.7 GiB）、2回目は2000 iterationで3時間40分（32 thread、20.7 GiB）だった。
- 最後の解のNashConvは0.00205、heldは0.00135である（単位は条件の`payouts`と同じ）。補助の値`auxiliary_nash_conv`は0.535である。これは、Postflopのleafでも最善応答の値を使ったときのgainの和で、NashConv（Postflopの平均戦略を固定した、Preflopの逸脱のgainの和）とは別の診断である。
- 比較は3点（1回目のpass、2回目の1000、最後）で行った。外部の解との距離は3点でほぼ同じで、変化は2回目の1000から最後までの自分の動きより小さい。追加のiterationは要らないと判断した。
- 距離が大きいのは、cold callの後の判断（BB、SB）と、openを受けたSBである。どちらも、callすると3人以上でflopに進む。私たちの解では、3人以上でflopに進むlineが全handの13.5%ある。
- showdownだけで決まる判断と、all-inへの応答は、外部の解に近い。

限界：賞金表は推定である。外部の解のPostflopのmodelと精度は見えない。外部の解はfoldした席のcardを配る（bunching）が、私たちのPreflopの部分は配らない。先に決めた対照（callとall-inの値の比べ）は、1回目のpassの比較で通らなかった。原因の読みは、その後に組んだ測定に基づく。BTNのopenでall-inが外部の解より多い原因は確かめていない。

詳しくは[6-max Tournament ICM Preflop Asymmetric General](w-wizard-icm-20261119/README.md)にある。外部の解と比べた数値は`E:\solvers-data\p2-verify\w\compare.md`と、`.cache\p2-verify-handoff\reports\`の`2026-11-19-step2-w-final-report.md`にある。

## 問い3：3人以上のflopのleafは、どこまで直せるか

6人の決勝卓での外部の解との比べの結果を受けて、利用者の選択（判断「外部のICMの解との比べの後の作業」）で次の作業にした。外部の解の値は採点にだけ使い、leafの定数や重みを外部の解に合わせて決めない。

### 採点（2026-11-19）

- 的は、callすると必ず3人のflopに進むBBの6 nodeである。外部の解のcallのEVで、候補の値を採点した。
- 今のcheckdownは、callの値を高く出す。callかfoldかをcheckdownの符号で決めると、「いつもfold」より損が大きい。
- 同じ計算を2人のflop（BBがopenを1人で受けるnode）で行うと、checkdownは同じ向きに同じ程度ずれる。私たちのsolverは2人のflopではflopの近似を使うので、そこではこの差を自分で埋めている。
- 1つのstreetだけbetを許す形は、差の一部しか埋めなかった。外部の解との差は、複数のstreetにまたがって出る。
- 2人のflopでの「checkdown − flopの近似」を3人の値から引くと、損の大半が消えた。引く量は私たちのflopの近似の値だけで作れて、外部の解の値は入らない。

### 読み替えのmode（2026-11-21）

実験用のmode `--l1-leaf3-transfer`（既定はoff）を作った。3人以上のflopのleafの値に、相手になる2人のleafでの「flopの近似 − checkdown」の平均を足す。

- 点検1：modeがoffのとき、solveの出力はbyte単位で変わらない。`cargo test --workspace`は失敗0だった。
- 点検2：chip EVの3席の合成の木で、両席の読み替え量の和は1e-7未満だった。実物の表を使った小規模な木では、和は−0.09〜+0.02 bbで、厳密な0にはならない。
- 点検3：6-max Tournament ICM Preflop Asymmetric Generalでは、3人以上のflopのleafは1,013個で、reachの合計は全handの13.5%である。読み替えが全部の組に付くleafは60個で、そのreachの99.71%を占める。
- 点検4：6人の決勝卓での外部の解との比べの最後の解にmodeを付けると、BBのcallの値はclassによらず一定の量だけ下がる（openの席がHJで−0.1442、COで−0.1316、LJで−0.1290。単位は賞金総額の%）。modeがoffの出力は、6人の決勝卓での外部の解との比べの出力と全5,142 nodeで一致した。

### 解き直し（2026-11-21）

6-max Tournament ICM Preflop Asymmetric Generalで、2回目のpassをmodeを入れて0 iterationから1000 iteration解いた（54分 + 54分、Spotの回収なし）。

- 先に決めた3つの基準（cold callの後のBBの距離、cold callの後の全体の距離、外部の解のEVで測った損）を全部満たした。守りの4群（open、vs open、vs 3-bet+、vs all-in）は、どれも悪化しなかった。
- ただし引きすぎた。callの値の差（私たち − 外部の解）の符号が逆になった。3人以上でflopに進むlineは、私たちの解で全handの13.5%から0.24%に減り、外部の解より少なくなった。2人のflopに進むlineは12.1%から18.8%に増えた。
- 転送した量（BBの側）は、50 iterationで−0.22〜−0.26、1000 iterationで−0.145〜−0.170だった。raiserの側はほぼ0である。
- 評価のNashConvは0.00321、heldは0.00227である。これは転送を最後のprofileに固定して測った値で、6人の決勝卓での外部の解との比べのNashConvと並べて比べる値ではない。

### 引きすぎの出どころ（2026-11-21、solveなし）

- 平均を取るrangeを「3人以上のleafに届くrange」に替えても、BBの転送の量はほとんど変わらない（−0.143が−0.150、−0.144が−0.133）。この疑いは引きすぎを説明しない。
- open、cold call、BBのcallのleafでは、3席の転送の和が−0.24〜−0.29になる。相手のleafが2つあり、2人の差を2回分足すためである。引きすぎの元としては、こちらを先に疑う（推測）。
- 外部の解に合わせずに引きすぎを埋める決め方は、見つかっていない。

限界：raiserの側の読み替え（相手のleaf 2つ分を足す形）が妥当かは、外部の解から採点できず、確かめていない。2人のleafの両席の読み替え量の和が0でない（約−0.13）理由も確かめていない。SBとraiserについては、rangeを替えた平均を計算していない。

詳しくは[leaf3](leaf3-transfer-20261121/README.md)にある。外部の解と比べた数値は`E:\solvers-data\p2-verify\leaf3\`と、`.cache\p2-verify-handoff\reports\`の`2026-11-19-leaf3-scoring-1.md`、`2026-11-21-leaf3-transfer-result.md`にある。

## 問い4：複数sizeとの差を、安く測れるか

2人のzero-sumのgameでは、片方の選択肢を増やしてもその席の値は下がらない。1 sizeの木（1,1）、片側だけsizeを増やした木（m,1）と（1,m）の3本で、両側を増やした木（m,m）の値を挟める。これを自前の入れ子のmenu（rakeなし）で試した。

### 準備と手元の比べ（手元のPC）

- 入れ子とzero-sumは成り立った。3 sizeの（m,m）はrainbowのflopでPCに載らないので、mの側は2 size（33%と50%）にした。
- 手元の比べでは、6-max Cash Preflop Symmetric 100bb Product の BTN open・BB 3bet・BTN callの9 flopで36本を解いた（2026-11-21、139分）。全部が目標に届き、NashConvは0.17〜0.20% potだった。
- 不等式は9 flopすべてで成り立った。

| 量（% pot、9 flopの平均） | 値 |
|---|---:|
| 挟む幅（解の誤差の区間から） | 0.34（8 flopは0.26〜0.38、monotoneは0.53） |
| 挟む幅（点の値から） | 0.14 |
| 両側を増やした木と1 sizeの木の値の差の絶対値 | 0.07（区間の半幅0.20。9 flopとも0を含む） |
| classごとの差（BB、BTN） | 0.84、0.67 |
| 同じ木を0.1%と0.05%で解いたときのclassごとの差 | 0.04〜0.17 |

- range全体の値では、1 sizeの木と2 sizeの木の差は小さい。区間の幅のうち約0.20は解の誤差である。
- classごとの差は、range全体の差の約10倍ある。解の誤差によるclassごとの差は、その約1/10である。挟む幅が狭いことは、classごとの差が小さいことを意味しない。
- 2本目（残りのflop）は解かず、挟む方法をSRPには使わないことにした。

### SRPのsizeの差の直接測定（cloud、2026-11-21）

6-max Cash Preflop Symmetric 100bb Product の BTN open・BB callの16 flopで、1 size（条件の木）、複数size、1 size（50%）の正解を、目標0.1% potまで直接解いた（判断「SRPのsizeの差の測り方」）。

- 48本すべてが目標に届いた。NashConvは0.19〜0.20% pot（2席の和）である。
- 記録の1 sizeの正解は粗かった（16 flopのうち15が時間の上限で止まっていた）。それでも、この行動の並びでのflopの近似の手のまとめ方の誤差は、記録の正解で測っても解き直した正解で測っても同じだった。
- SRPのKPI（flopの近似 − 複数sizeの正解）は、sizeの差（1 sizeの正解 − 複数sizeの正解）とほぼ同じ大きさである。
- 同じ定義で並べると、SRPのKPIは3bet・4betの記録の値より小さい。
- SRPでも、50%の1 sizeのほうが、条件の木の1 sizeより複数sizeの正解に近い。

限界：手元の比べの平均は解いた9 flopの平均で、帯の標本の平均ではない。3bet・4betの列は記録の正解のままで、その大半は時間の上限で止まっている。複数sizeのmenuは帯ごとに違う。

詳しくは[sizeを挟む方法](n4-size-bracket-20261119/README.md)にある。SRPのsizeの差の直接測定の数値は`E:\solvers-data\p2-verify\n4\stage-c\eval\report-final.md`と、`.cache\p2-verify-handoff\reports\`の`2026-11-21-step3-n4-stage-c.md`にある。

## 問い5：組の決め方は、比べ直しても変わらないか

前の作業は、新しい6-max Cash Preflop Symmetric 100bb Productで製品の組の決め方が固定の組より正確だったので、基準を製品の組の決め方に戻した（前の作業の判断「基準の組の決め方を製品の組の決め方に戻す」）。監査は、固定の組の大きさ・prior・levelの境が製品の組の決め方のために選んだ値のままだった点を挙げた。組の決め方の比べ直しでは、固定の組に自分用の設定を選び直して比べる。

### 記録の棚卸し（2026-11-21、記録を読むだけ）

- 製品の組の決め方の3つの選択（16 × 4、prior 10、SPRが低いleafでlevelを2にする境）は、どれも古い木で製品の組の決め方を使って選ばれていた。
- 前の作業の記録では、6-max Cash Preflop Symmetric 100bb Productで固定の組 − 製品の組の決め方は基準の段で+0.44 ± 0.11、128 boardで+0.28 ± 0.11である。全員50bbのcashの卓と6-max Cash Preflop Asymmetric Productでも悪く、全員25bbのchip EV、6人でstack 25/60/15/40/10/20のchip EV、6人の決勝卓（自前の条件）はばらつきの範囲内である（[資源の段を作る](../p2-abstraction-2026-11/phase2.md)、[条件を替える](../p2-abstraction-2026-11/phase3.md)）。
- 固定の組も、6-max Cash Preflop Symmetric 100bb Product の UTG open・SB 3bet・UTG callで128 boardの崩れない基準に不合格だった（+0.39 ± 0.14）。前の作業の本文には書かれていなかった。
- 比べるlineを12本選んだ。6-max Tournament ICM Preflop Asymmetric ProductのHJ open・BB call、UTG open・HJ 3bet・UTG call、UTG open・HJ 3bet・BTN 4bet・HJ call、6-max Cash Preflop Asymmetric ProductのUTG open・BB call、HJ open・BTN 3bet・HJ call、6-max Cash Preflop Symmetric 100bb ProductのHJ open・BB call、BTN open・BB 3bet・BTN call、CO open・BB 3bet・CO call、UTG open・SB 3bet・UTG call、HJ open・CO 3bet・HJ call、UTG open・CO 3bet・UTG 4bet・CO call、HJ open・BB 3bet・HJ 4bet・BB callである。
- 記録の正解は、深いSRPと複数sizeで粗い（時間の上限で止まっている）。固定の組 − 製品の組の決め方の差は、flopごとに見て正解の粗さと一緒には動いていない。ただし、正解の誤差が手のまとめ方の誤差のどれだけを占めるかは、記録からは決められない。

### 正解の解き直し（2026-11-21）

順番は、正解の解き直し（正解を0.1% potで解き直す）、計画の側の合図、固定の組の選び直し（今の設定の再現の段から始めて、固定の組の候補を1因子ずつ学習する）、128 boardの比べ（選んだ設定を128 boardで学習する）である。範囲と上限は承認済みで（判断「固定の組の選び直しと比べの範囲と上限」）、判断「固定の組の選び直しと比べの起動」で起動した。

- 最初に5本（深いSRPの6-max Cash Preflop Symmetric 100bb Product の HJ open・BB call、6-max Cash Preflop Asymmetric Product の UTG open・BB callと、抜き取りの6-max Tournament ICM Preflop Asymmetric Product の UTG open・HJ 3bet・UTG call、6-max Cash Preflop Symmetric 100bb Product の UTG open・SB 3bet・UTG call、同じ木のUTG open・CO 3bet・UTG 4bet・CO call）を解き直した。6-max Tournament ICM Preflop Asymmetric Product の UTG open・HJ 3bet・UTG callで、基準の段の手のまとめ方の誤差が製品の組の決め方・固定の組とも約+0.17動いた。先に決めた基準（0.05）を超えたので、残りの7本も解き直した。
- 今日のbuildは記録の正解を再現した（6-max Cash Preflop Symmetric 100bb Product の UTG open・SB 3bet・UTG callの1 flop、記録の設定で、classごとの差は0.0000% pot）。
- 6-max Cash Preflop Symmetric 100bb Productと6-max Cash Preflop Asymmetric Productは、全flopが新しい目標に届いた。6-max Tournament ICM Preflop Asymmetric Product の UTG open・HJ 3bet・BTN 4bet・HJ callは、64 flopのうち8 flopが届かなかった（下）。
- 固定の組 − 製品の組の決め方が「SEの2倍を超えるか」は、12本・2段のうち1か所だけ変わった。6-max Cash Preflop Symmetric 100bb Product の HJ open・BB 3bet・HJ 4bet・BB callの128 boardが、範囲内から「悪い」になった（+0.49 ± 0.33 → +0.67 ± 0.31）。
- 新しい正解の基準の段では、固定の組が製品の組の決め方より悪いlineが7本（6-max Cash Preflop Symmetric 100bb Product の HJ open・BB call、同じ木のBTN open・BB 3bet・BTN call、同じ木のHJ open・CO 3bet・HJ call、同じ木のHJ open・BB 3bet・HJ 4bet・BB call、6-max Cash Preflop Asymmetric Product の UTG open・BB call、6-max Tournament ICM Preflop Asymmetric Product の UTG open・HJ 3bet・UTG call、同じ木のUTG open・HJ 3bet・BTN 4bet・HJ call）、良いlineが2本（6-max Cash Preflop Symmetric 100bb Product の UTG open・CO 3bet・UTG 4bet・CO call、6-max Tournament ICM Preflop Asymmetric Product の HJ open・BB call）、範囲内が3本（6-max Cash Preflop Symmetric 100bb Product の CO open・BB 3bet・CO call、同じ木のUTG open・SB 3bet・UTG call、6-max Cash Preflop Asymmetric Product の HJ open・BTN 3bet・HJ call）である。古い正解のときと同じ分かれ方である。
- 崩れない基準の合否は、12本とも変わらなかった。
- 深いSRPの2本は、記録の正解が全flopで時間の上限に当たっていた（NashConv 約3.6% pot）。新しい正解では、製品の組の決め方の手のまとめ方の誤差が約0.26下がり、固定の組は約0.07上がった。固定の組 − 製品の組の決め方は+0.65から約+0.98に広がった。
- 6-max Tournament ICM Preflop Asymmetric Product の HJ open・BB callと、同じ木のUTG open・HJ 3bet・UTG callは、製品の組の決め方と固定の組が同じ幅で動いたので、差は変わらなかった。

同じ木のUTG open・HJ 3bet・BTN 4bet・HJ callの8 flopは、27,000〜42,000反復してもNashConvが0.007〜0.018% prizesのままで、目標（0.00667）に届かなかった。pairのboardと高い札のboardに多い。この木はICMで2人の利得の和が0にならないことが原因かもしれないが、確かめていない。この8 flopは、1 solveの上限を10分にして止めた。固定の組の選び直しと128 boardの比べでは、届いた56 flopを主にして採点し、64 flop全部の値を並べる。

限界：正解の解き直しは1 sizeの正解だけである。3bet・4betの複数sizeの正解は、記録のままである。

### 固定の組の選び直し（2026-11-21〜22）

固定の組の設定を、今の値（16 × 4、prior 10、SPRが低いleafの規則`2.5:2`）から1因子ずつ動かし、基準の段で学習して、新しい正解の手のまとめ方の誤差で比べた。替える基準は先に決めてあった：その候補が変えるlineで、今の固定の組より、flopの対の差のSEの2倍を超えて良いこと。

- 再現の段は通った。今日のbuildの診断（6-max Cash Preflop Symmetric 100bb Product の UTG open・SB 3bet・UTG callと6-max Tournament ICM Preflop Asymmetric Product の UTG open・HJ 3bet・UTG call、製品の組の決め方と固定の組）は、記録とbyte単位で同じだった。今の設定は学習し直していない。
- 本体は学習111本で、失敗もSpotの回収も無かった。
- priorの3つ（0、30、rangeの10%）は、どれも通らなかった。
- SPRの高い7 lineの大きさの3つ（16 × 2、8 × 4、8 × 8）は、どれも通らなかった。16 × 2は悪化した。
- SPRの低い5 line（6-max Cash Preflop Symmetric 100bb Product の UTG open・CO 3bet・UTG 4bet・CO call、同じ木のHJ open・BB 3bet・HJ 4bet・BB call、6-max Cash Preflop Asymmetric Product の HJ open・BTN 3bet・HJ call、6-max Tournament ICM Preflop Asymmetric Product の UTG open・HJ 3bet・UTG call、同じ木のUTG open・HJ 3bet・BTN 4bet・HJ call）の3つは、どれも通った。今の固定の組との差は、4 × 8が−0.53 ± 0.12、8 × 4が−0.39 ± 0.10、規則を外すだけが−0.22 ± 0.07である（lineの数で重み付け）。
- 同じ因子の値どうしなので1つを選ぶ。最も良いのは4 × 8である。変わる因子は1つなので、組み合わせの学習は要らなかった。
- **固定の組の自分の選択は、SPRの低い5 lineで4 × 8・規則なし、ほかは今の設定のままである。**
- SPRの低い5 lineでは、今の製品の組の決め方 − 4 × 8の固定の組は+0.18 ± 0.13である。基準の段では、選び直した固定の組は今の製品の組の決め方より悪くない。

限界：

- 条件をまたぐまとめ方は、先に決めていなかった。2通り（lineの数で重み付け、条件の単純平均）で同じ判定になった。6-max Cash Preflop Symmetric 100bb Product・6-max Cash Preflop Asymmetric Productと6-max Tournament ICM Preflop Asymmetric Productは単位が違う。
- 改善は6-max Cash Preflop Symmetric 100bb Product の HJ open・BB 3bet・HJ 4bet・BB callと6-max Tournament ICM Preflop Asymmetric Product の UTG open・HJ 3bet・UTG callから来ている。同じ木のUTG open・HJ 3bet・BTN 4bet・HJ callは3つの候補ともSEの2倍を超えて悪化した。lineごとに設定を変える選び方は、規則に無いので採っていない。
- 4 × 8と8 × 4は、基準の段では分かれない（8 × 4 − 4 × 8 = +0.14 ± 0.10）。
- 8 × 8は、6-max Cash Preflop Symmetric 100bb Product の CO open・BB 3bet・CO callと、同じ木のHJ open・CO 3bet・HJ callでSEの2倍を超えて良いが、reachの大半を持つSRPのHJ open・BB callに引かれて、まとめでは通らない。

### 128 boardの比べ（2026-11-22、128 board）

SPRの低い5 lineで、選び直した固定の組（4 × 8・規則なし）を128 boardで学習した。比較の基準は、固定の組の選び直しで作った基準の段の製品の組の決め方のstoreである。SPRの高い7 lineは今の設定のままなので学習せず、記録の128 boardの診断を正解の解き直しの新しい正解で採点したものを使った。固定の組の選び直しで分かれなかった8 × 4も、同じ5 lineで128 boardに学習した。起動は判断「128 boardの比べの起動」と判断「組の決め方の比べ直しの結果のまとめ方」による。

- 128 boardの比べの学習は4 × 8と8 × 4で各5本、手札だけの組は試しの1本と4本で、失敗もSpotの回収も無かった。128 boardの比べと手札だけの組で約$0.75掛かった。
- 128 boardでも、4 × 8は今の固定の組より良い。5 lineのまとめで−0.59 ± 0.15（lineの数で重み付け）、条件の単純平均で−0.62 ± 0.15である。lineごとには、6-max Cash Preflop Symmetric 100bb Product の HJ open・BB 3bet・HJ 4bet・BB call、6-max Cash Preflop Asymmetric Product の HJ open・BTN 3bet・HJ call、6-max Tournament ICM Preflop Asymmetric Product の UTG open・HJ 3bet・UTG callで良い。6-max Cash Preflop Symmetric 100bb Product の UTG open・CO 3bet・UTG 4bet・CO callは範囲内で、6-max Tournament ICM Preflop Asymmetric Product の UTG open・HJ 3bet・BTN 4bet・HJ callは悪い（+1.80 ± 0.86）。
- 8 × 4は、128 boardで4 × 8より悪い（+0.26 ± 0.12。条件の単純平均で+0.33 ± 0.12）。基準の段では分かれなかった2つが、128 boardで分かれた。6-max Cash Preflop Asymmetric Product の HJ open・BTN 3bet・HJ callと6-max Tournament ICM Preflop Asymmetric Product の UTG open・HJ 3bet・UTG callで4 × 8が良く、6-max Cash Preflop Symmetric 100bb Productの2本は範囲内である。8 × 4 − 製品の組の決め方は、5 lineのまとめで範囲内である（−0.04 ± 0.15）。
- SPRの低い5 lineでは、4 × 8の固定の組は128 boardで製品の組の決め方より良い（−0.30 ± 0.15。条件の単純平均で−0.38 ± 0.17）。lineごとには、6-max Cash Preflop Symmetric 100bb Product の UTG open・CO 3bet・UTG 4bet・CO callで良い（−0.72 ± 0.27）。6-max Tournament ICM Preflop Asymmetric Product の UTG open・HJ 3bet・BTN 4bet・HJ callで悪く（+2.53 ± 0.90）、ほかの3本は範囲内である。
- 12本全体で、選び直した固定の組 − 製品の組の決め方は、128 boardで+0.16 ± 0.12（条件の単純平均で+0.11 ± 0.15）で、どちらのまとめでも範囲内である。今の固定の組では+0.23 ± 0.11で、lineの数で重み付けると「悪い」だった。基準の段では、選び直した固定の組 − 製品の組の決め方は+0.28 ± 0.12で、lineの数で重み付けると「悪い」のままである（条件の単純平均では+0.18 ± 0.14で範囲内）。
- lineごとに128 boardで見ると、選び直した固定の組が製品の組の決め方よりSEの2倍を超えて悪いのは5本（6-max Cash Preflop Symmetric 100bb Product の HJ open・BB call、同じ木のBTN open・BB 3bet・BTN call、同じ木のHJ open・CO 3bet・HJ call、6-max Cash Preflop Asymmetric Product の UTG open・BB call、6-max Tournament ICM Preflop Asymmetric Product の UTG open・HJ 3bet・BTN 4bet・HJ call）、良いのは2本（6-max Cash Preflop Symmetric 100bb Product の UTG open・CO 3bet・UTG 4bet・CO call、6-max Tournament ICM Preflop Asymmetric Product の HJ open・BB call）、範囲内は5本である。今の固定の組で悪かった7本のうち、6-max Cash Preflop Symmetric 100bb Product の HJ open・BB 3bet・HJ 4bet・BB callと6-max Tournament ICM Preflop Asymmetric Product の UTG open・HJ 3bet・UTG callが範囲内に移った。
- 条件ごとに見ると、128 boardで6-max Cash Preflop Symmetric 100bb Product（+0.44 ± 0.10）と6-max Cash Preflop Asymmetric Product（+0.87 ± 0.23）では選び直した固定の組が製品の組の決め方より悪く、6-max Tournament ICM Preflop Asymmetric Product（−0.98 ± 0.38）では良い。SPRの高いlineの差は、今の固定の組と同じである。
- 崩れない基準（基準の段から128 boardへ資源を増やして悪化したら不合格）：4 × 8と8 × 4は5本とも不合格にならなかった。今の固定の組で不合格だった6-max Cash Preflop Asymmetric Product の HJ open・BTN 3bet・HJ call（+0.50 ± 0.18）は、4 × 8では−0.31 ± 0.16である。選び直した固定の組で残る不合格は、今の設定のままの6-max Cash Preflop Symmetric 100bb Product の UTG open・SB 3bet・UTG call（+0.37 ± 0.14）である。

手札だけの組（固定した組だけで、戦略の分け方を使わない床）：

- 試しの1本（6-max Tournament ICM Preflop Asymmetric Product の HJ open・BB callの基準の段）では、手札だけの組の手のまとめ方の誤差が製品の組の決め方より低く、今の固定の組とほぼ同じだった。先に決めた条件（手のまとめ方の誤差が製品の組の決め方と製品の組の決め方の約3倍の間）から下側に外れたが、利用者の判断（判断「組の決め方の比べ直しの結果のまとめ方」）で4本の学習に進んだ。
- 4本のうち6-max Cash Preflop Symmetric 100bb Product の HJ open・BB call、同じ木のUTG open・SB 3bet・UTG callと6-max Cash Preflop Asymmetric Product の HJ open・BTN 3bet・HJ callでは、手札だけの組は製品の組の決め方と今の固定の組の両方より悪い。基準の段で手札だけの組 − 製品の組の決め方は+1.10〜+1.97、手札だけの組 − 今の固定の組は+0.68〜+2.05である（後者の128 boardだけ範囲内）。床として期待どおりに振る舞う。
- 6-max Tournament ICM Preflop Asymmetric Product の HJ open・BB callだけは、手札だけの組が製品の組の決め方より良く（基準の段で−1.48 ± 0.56）、今の固定の組と同じである。このlineは、製品の組の決め方そのものが固定の組よりSEの2倍を超えて悪い。試しの外れはこのlineの性質によると読める。ただし確かめてはいない。
- 手札だけの組は基準の段から128 boardで4本とも悪化せず、崩れない基準に不合格は無い。

限界：

- 12本全体のまとめは、SPRの低い5 lineに4 × 8、残りの7 lineに今の固定の組を当てて作った。条件をまたぐまとめ方は、固定の組の選び直しと同じく先に決めていなかった。
- 6-max Tournament ICM Preflop Asymmetric Product の UTG open・HJ 3bet・BTN 4bet・HJ callは、4 × 8でも8 × 4でも、基準の段と128 boardのどちらでも悪化する。lineごとに設定を変える選び方は、規則に無いので採っていない。
- 手札だけの組は4本だけである。
- 16倍の段と全体の解はしていない。行わずに、固定の組の選び直しと比べの結果で組の決め方の比べ直しを閉じた（判断「検証の進め方」）。

詳しくは[組の決め方の比べ直し](step4-sb-20261121/README.md)と[計画](plan.md#組の決め方の比べ直し)にある。記録の棚卸しの集計は`E:\solvers-data\p2-verify\step4\`と、`.cache\p2-verify-handoff\reports\`の`2026-11-21-step4-stage-a.md`、`2026-11-21-step4-b0-pre.md`にある。正解の解き直しの採点は`E:\solvers-data\p2-verify\step4\b0\REPORT-b0.md`、固定の組の選び直しの採点は`E:\solvers-data\p2-verify\step4\b1\REPORT-b1.md`、128 boardの比べと手札だけの組のまとめは`E:\solvers-data\p2-verify\step4\b2\REPORT-b2.md`（採点は`b2\score\final\b2-score.md`）にある。

## 問い6：3人のflopのleafを、学習の中で解くとどうなるか

3人以上のflopのleafのうち3人のものを、100 iterationごとに粗い3人のPostflop（16 bucket、1 size）で解き直し、その値をleafに使う実験用のmode（`--l1-leaf3-transfer d`、既定はoff）を作った。

- 6-max Tournament ICM Preflop Asymmetric Generalでは、主の基準、守りの4群、3人以上のflopの割合は満たしたが、callの値の基準は3群とも外れた。3人のPostflopを細かくしても（raise、2 size、64 bucket）、blindの値はほとんど動かない。
- 6-max Cash Preflop Symmetric 100bb Productでは、NashConvの基準は満たしたが、3人以上でflopに進む割合がoffの約7倍になった。
- cold callのある外部のcashの解を取り、同じmenuの木で比べると、学習の中で3人のflopを解く形は戦略の距離と3人以上でflopに進む割合を外部の解に近づけた。callの値の基準は外れた。
- 原因の調べで、callの値の外れは、打たない手の値の測り方から来ていた。Preflopで打たない手はその後の判断を学ばない。また3人のPostflopでは、範囲の外の手が範囲の中の手の打ち方をまねて損をする。実際に打たれる手では、学習の中で3人のflopを解く形のcallの値はoffより外部の解に近い。
- NashConvはoffより大きい。3人の表を作り直すのを止めても少ししか縮まず、iterationを増やすとoffとの比が縮むので、主に収束が遅いとみられる（推測）。
- cloudの費用は約$9.8（学習の中で3人のflopを解く形の$4.07、6-max Cash Preflop Symmetric 100bb Generalの$3.28、原因の調べの$2.45）である。

限界：比べた外部の解は2つ（ICMの6-max Tournament ICM Preflop Asymmetric Generalとcashの1つ）だけである。外部の解のPostflopのmodelは見えない。範囲の外の手の値を外部の解と同じ形で出す方法は作っていない。

詳しくは[学習の中で3人のflopを解く形](leaf3-d-20261123/README.md)にある。外部の解と比べた数値は`E:\solvers-data\p2-verify\leaf3d\k1ref\NOTE.md`にある。

## 問い7：見えている札だけで組を決めるとどうなるか

判断「見えている札だけで組を決める修正と、checkdownの木での測定」を受けて測った。Preflop solverの精度の見直し（11-27）で、flopの近似がflopとturnで手を組に分けるとき、まだ配られていないturnとriverの札の影響を受けていることが分かった。組を決める母集団を「引いた5枚のboardと重ならない手」にしていたので、同じflop・同じ手・同じrangeでも、後から出る札によって組が変わっていた。実際のpokerでは打てない戦略である。見えている札だけで分ける実験用のmode（`--l1-relative-population public`、そのときの既定は`board`）を作って測った。

- 確かめ：別の書き方の計算と値が一致する。同じflopを持つboardでflopの組が一致する。既定のままの学習は、記録とbyte単位で一致する。
- 組の決め方の比べ直しと同じ12本・同じ正解で、`public` − 製品の組の決め方は、基準の段で−0.13 ± 0.07（範囲内）、128 boardで−0.20 ± 0.07（良い）である。条件の単純平均でも同じ読みになる。悪くなったlineは無い。
- HU Cash Preflop Symmetric 20bb BenchをPreflopごと解くと、分け方を替えたときのPreflopの戦略の違い（平均1.37%）は、seedを替えたときの違い（1.97%）より小さい。解の中で測ったNashConvは`public`のほうが約1割小さく、席の値はseedのゆれの中で同じである。
- 標本を増やすと悪くなる現象（崩れない基準）は直らない。製品の組の決め方で不合格の6-max Cash Preflop Symmetric 100bb Product の UTG open・SB 3bet・UTG callは、`public`でも不合格である。この現象の原因が後の札の漏れだという推測は、支持されなかった。
- 手元のPCだけで行った（$0）。
- 利用者の判断（判断「見えている札だけで組を決めるmodeを、製品の既定にするか」、11-28）で、この決め方を製品の決め方にした（製品計画の見えている札だけで組を決める決まり）。flagなしの学習が`public`の記録と、`board`を与えた学習が記録の製品の組の決め方と、byte単位で一致する。前の決め方で作ったtrunkのcheckpointは、再開すると明示のerrorで止まる。学習の時間の差は、1本の測定で約1%だった。

限界：正解は1 sizeの木である。`board`のflopの近似の値は後の札を使える分だけ良く出ている可能性があり、2つの手のまとめ方の誤差は厳密には同じものを測っていない。学習のseedは1つである。Preflopへの影響はHU Cash Preflop Symmetric 20bb Benchでしか見ておらず、3人以上の卓では測っていない。

詳しくは[記録](public-cards-20261127/README.md)にある。lineごとの採点は`E:\solvers-data\p2-verify\public-cards\score\score.md`にある。

## 問い8：札の配り方の近似は、どれだけ効くか

測る道具をそろえる方策として、判断「測る道具をそろえる方策の、手元でできる部分」と判断「測る道具をそろえる方策の、cloudの部分」を受けて測った。solverのmodelは、相手同士の札の重なりを見ず、foldした席の札を山に残す。この誤差は、6-max Cash Preflop Symmetric 20bb Checkdownでしか測っていなかった。2人でflopへ行くleafのある木でも、解を実際の配り方（全員の手とboardが重ならない）で採点できるようにして、手元で解ける木で測った。

- 道具：評価のboardごとに、hole cardを実際の配り方で何度も配り、保存したPostflopの戦略をそのままたどる。modelの値と同じboardの上で比べる。実験用で、製品の動きは変えていない。
- 確かめ：HU Cash Preflop Symmetric 20bb Benchでは、modelの配り方が実際と同じである。差は+0.13 ± 0.16 bb/100で、どの終わり方でもSEの3倍以内だった。
- 6-max Cash Preflop Symmetric 20bb Bench（1,000 iteration）では、modelはどの席の値も高く見る。差はBBで−2.67 ± 0.21、SBで−1.06 ± 0.18、6席の和で5.59 bb/100である。6-max Cash Preflop Symmetric 20bb Checkdownでの前の測定（BBで−2.9、和で4.7）と、向きも桁も同じだった。
- 内訳：和の約6割は「全員fold」で終わる所から来る。foldした席は弱い手を捨てているので、残りの席には強い札が残りやすい。modelは、後ろの席がfoldする割合を高く見ている。foldした席の札がboardに出なくなる分は、席の間の移し替えで、はっきり出たのはBB（−1.03 ± 0.34）だけである。
- 戦略：modelの中で最善の応じ方（Preflopのclass単位）を実際の配り方で採点すると、損になった（−0.50 ± 0.14）。実際の配り方に合わせて決めた応じ方の得は、いちばん大きいもので+0.32 ± 0.08で、modelのNashConv（0.4前後）と同じくらいである。先に決めた「1 bb/100以上大きければ、補正を設計する理由になる」には当たらなかった。
- 製品の大きさの木（6-max Cash Preflop Symmetric 100bb Product、rakeあり。cloudで2,000 iteration、seedは1つ）でも、modelはどの席の値も高く見る。差はBBで−1.89 ± 0.24、SBで−1.30 ± 0.24、BTNで−1.24 ± 0.26、COで−1.03 ± 0.20、6席の和で6.05 bb/100である。向きは6-max Cash Preflop Symmetric 20bb Benchと6席とも同じで、和も同じ程度だった。和の68%は「全員fold」から来る。foldした席の札がboardに出なくなる分は、どの席でもSEの中で、見えなかった。
- 6-max Cash Preflop Symmetric 100bb Productの戦略：modelの中で最善の応じ方を実際の配り方で採点すると、得は+0.87 ± 0.58で、modelの中で見えている得（2.59）の約3分の1だった。実際の配り方に合わせて決めた応じ方の得は、いちばん大きいもので+0.90 ± 0.15である。modelのNashConv（2.6〜3.6）より小さく、先に決めたとおり、この木の答えは「示せない」である。
- 6-max Cash Preflop Symmetric 100bb Productの解は、今の組の決め方（見えている札だけで組を決める決まり）で解いた。NashConvは1,000 iterationで5.55、2,000で4.10 bb/100である。前の決め方（学習の中で3人のflopを解く形、同じseed）は、1,000で6.06だった。
- 手元の部分は$0、6-max Cash Preflop Symmetric 100bb Productのcloudは約$2.46だった（上限$5）。

限界：6-max Cash Preflop Symmetric 20bb Benchはcold callの多い木である。6-max Cash Preflop Symmetric 100bb Productでは、seedは1つ、2,000 iterationで、製品の既定（2回解き、回数も多い）より粗い。NashConvが4 bb/100残るので、配り方の効き方は収束の粗さに隠れうる。応じ方を変えたのはPreflopだけである。実際の配り方に合わせた応じ方の得は下限で、HU Cash Preflop Symmetric 20bb Benchでは真の得の3〜7割しか拾えなかった。下限が小さいことは、付け込める量が小さいことを示さない。

詳しくは[記録](real-deal-20261128/README.md)にある。

## 問い9：3人のflopの値は、どこが、どれだけずれているか

判断「次に進める方策」を受け、3人のflopを学習の中で解く方策の手元の段で測った。学習の中で3人のflopを解く形（問い6）は、3人でflopへ行くleafを学習の中で解くと、戦略は外部の解に近づくが、値が低く出る所で閉じた。その原因を、保存してある解からleafを1本ずつ取り出して、手元で測った（3つの木、14本）。

- 見直しで見つかった指摘（配れないclassがあると、その席の残りのclassも飛ばす）は直した。保存してある学習の中で3人のflopを解く形の表には、これに当たる所が無かった。過去の結果は変わらない。
- leafの解は足りている。席ごと（組の単位）に打ち方を変えたときの得は、42席のうち37席でpotの1%未満で、残りの5席も、学習を5倍にすると0.3%以下になった。学習の中で3人のflopを解く形のNashConvが大きい原因は、leafの解の不足ではない。
- 範囲の外の手（その席がそのleafへ来ない手）の値は、低すぎる。42席のうち30席で、先に決めた基準に当たった。手をまとめずに直接解いた値と比べると、どのflopにも共通の差がpotの1.5〜3.6%（6-max Tournament ICM Preflop Asymmetric Generalで0.04〜0.05）ある。
- 範囲の中の手は、flop 1枚ごとにはpotの2〜5%ずれるが、flopで平均するとほとんど消える。共通の差は、potの0.3〜0.8%（6-max Tournament ICM Preflop Asymmetric Generalで0.004〜0.015）である。
- classごとに打ち方を変えた値（自分だけの応じ方の値）をそのまま表に使うと、範囲の中の手の値が高く出る（potの+0.5〜1.4%）。そこで、classがrangeに入っている割合で2つの値を混ぜる形にした（`--l1-leaf3-d-own`、既定はoff）。別のleafとflopで確かめると、範囲の外の共通の差は、6-max Cash Preflop Symmetric 20bb Benchで3.6% → 1.1%、6-max Tournament ICM Preflop Asymmetric Generalで0.043 → 0.006に減り、範囲の中は悪くならなかった。6-max Cash Preflop Symmetric 100bb Generalでは1.5% → 0.9%で、先に決めた「半分以下」に届かなかった。
- 組を増やすだけでは、範囲の外の手は直らない。64や256の組では、範囲の外の差はかえって大きくなった（6-max Cash Preflop Symmetric 20bb Benchで2.2% → 4.9% → 12.7%）。範囲の中の手が1つも入らない組が増え、その組は学習されないからである。範囲の中の手のflop 1枚ごとの差は、小さくなる（4.2% → 2.9% → 1.4%）。
- 学習はflopを同じ回数ずつ使うが、実際には、rangeの手とぶつかるflopは出にくい。席の平均は最大でpotの4.8%動くが、classごとの値はほとんど動かない（39席のうち35席で、基準の中か、SEの2倍の中）。直す選択肢（`--l1-leaf3-d-dealt-flops`）を足し、既定はoffのままにした。
- 表の値は、標本の揺れが大きい。学習の中で3人のflopを解く形の設定（classごとに評価4,000回）では、classの値のSEがpotの約1.7%、6-max Tournament ICM Preflop Asymmetric Generalで約0.014ある。組の粗さによる共通の差と比べて、cashの木では2倍以上大きく、この木では同じか大きい。callの値の基準（0.02）の約7割にあたる。
- 手元の段は、手元のPCだけで行った（$0）。製品の3人以上のflopをcheckdownで終える決まりは変えていない。
- cloudの段（12-04、約$4.2）で、6-max Cash Preflop Symmetric 100bb General を2つを混ぜた値で解き直し、学習の中で3人のflopを解く形の前の解と比べた。callの値は外部の解に少し近づき、先に決めた線（0.05 bb）を超えて改善した。戦略の距離と3人以上のflopの割合は外部の解からわずかに離れたが、先に決めた線の内だった。NashConv（0.135と0.134）も先に決めた線の内で変わらなかった。先に決めた読み方では「有望」である。ただし、callの値の差は大半が残り、raise・all-inの値もほぼ同じだけ低いままだった。値の差の大半は、3人のPostflopの中の分ではないと見る（推測）。製品の既定は変えていない（[記録](leaf3-m3-20261129/README.md#結果)）。外部の解と比べた数値はlocal-onlyの`E:\solvers-data\p2-verify\m3-cloud\`にある。

限界：leafを1本ずつ、保存した解のrangeのまま測った。Preflopの戦略と基準への効き方は、cloudの段で6-max Cash Preflop Symmetric 100bb Generalだけを、1 seedで測った。自分だけの応じ方の得は下限で、1巡の配りを増やすと、得はまだ増える。直接解いた値との比べは、flopを1枚に固定してbetをflopだけにした小さいgameで行い、flopは4枚を2組だけである。3人のgameは均衡が1つとは限らず、seedだけを替えた対照でも、potの0.7〜0.9%の差が出る。

詳しくは[記録](leaf3-m3-20261129/README.md)にある。

## 問い10：foldした席の札の補正は、どれだけ効くか

判断「foldした席の札の補正の案」に基づく、札の配り方を補正する方策の試しである。問い8で、modelは席の値を高く見ていて、中心は全員foldの回数の見積りだった。これを直す近似の補正を、解は変えずに、保存した解（6-max Cash Preflop Symmetric 100bb Productと6-max Cash Preflop Symmetric 20bb Bench）の上で測った。

- 補正の中身：ある席から見て、他の席を1席ずつ順に見る。札ごとに「まだ山にある確率」を持ち、前の席がその行動を取ったときに持っていそうな札の分を引いてから、次の席の手を配る。
- 全員foldで終わる所の値では、realとの差（6席の絶対値の和）が、6-max Cash Preflop Symmetric 100bb Productで4.12 → 0.44 bb/100、6-max Cash Preflop Symmetric 20bb Benchで3.31 → 0.34 bb/100に減った。残りは約1割で、どの席でも0.14 bb/100以下である。先に決めた読み方の「効く」に当たる。
- 先頭でraiseしたときに後ろが全員foldする確率を、modelはBTNで1.6〜1.7点、SBで1.3〜2.0点高く見ていた。補正の後の差は、0.11点以下である。
- 2人で終わる所（foldした席の払い、all-inの値、flopへ行く所の強さの目安）は、「一部効く」だった。残りは、どれも6席の和で0.3 bb/100より小さい。
- 席を見る順番には、ほとんど依らない（最大0.05 bb/100）。補正は少し引きすぎる（残りが12席とも同じ向き）。
- 計算は軽い。6-max Cash Preflop Symmetric 100bb Productの全部の終わりと席について1回出すのに、12 threadで3.5秒かからなかった。
- 手元のPCだけで行った（$0）。製品の動きと仕様は変えていない。

限界：この段では、解は変えていない。flop以降の値は測っていない。補正を入れて解き直した結果は、問い11にある。

詳しくは[記録](fold-cards-m6-20261129/README.md)にある。

## 問い11：補正を入れて解き直すと、戦略は良くなるか

判断「補正をsolverに入れて、手元で解き直して採点する段」と判断「補正の解き直しと採点をcloudで行うか」に基づく、札の配り方を補正する方策の次の段である。問い10の補正を、solverに実験用のmode（`fold_cards`。既定はoff）として入れ、6-max Cash Preflop Symmetric 20bb Benchを同じ設定で解き直した。今の解と補正を入れて解いた解を比べる。どちらも、補正を入れたmodelで、実際の配りで採点した。値はbb/100で、6席の和である。

- modelの値の誤差（realとの差の絶対値の和）は、今のmodelでの今の解の5.59から、補正を入れて解いた解で0.61に減った（11%が残る）。先に決めた読み方の「直る」に当たる。解き直していない今の解も、採点するmodelを替えるだけで0.60になる。3人以上で残る所の分（合わせて約−0.35）は、残った。
- 今の解が、foldした席の札を知る相手に付け込まれる量は、示せなかった。補正を入れたmodelで作った最善の応じ方は、実際の配りで+0.33 ± 0.22を得たが、SEの3倍に届かない。今のmodelで作った応じ方は、−0.50 ± 0.14（損）だった。
- 解き直しで付け込める量が減るかも、示せなかった。下限は、今の解が+0.33 ± 0.22、補正を入れて解いた解が+0.12 ± 0.14で、差は+0.21 ± 0.26である。応じ方の5つの組のどれでも補正を入れて解いた解の方が小さいが、どれも、単独ではSEの3倍に届かない。
- 戦略は動いた。先頭でraiseする頻度は、HJで0.48点、COで0.69点、BTNで1.00点、SBで1.45点減った。seedだけを変えた解との差は、0.00〜0.22点である。行動の分布の距離は、BB以外の席で、seedのゆれの4.7〜7.5倍だった。量は、いちばん大きいSBで、判断の3.2%である。
- 収束は悪くなっていない。自分のmodelの中のNashConvは、補正を入れて解いた解が0.64、今の解が0.56である。
- 1 iterationの時間は、約3割長くなる。memoryは変わらない。
- 解き直しと採点は、cloudで行った（約$1.75、上限$5）。手元の機械は、memoryの空きが足りなかった。製品の動きと仕様は変えていない。modeがoffのときの解は、bitまで同じである。

限界：ここで測ったのは6-max Cash Preflop Symmetric 20bb Benchだけである（6-max Cash Preflop Symmetric 100bb Productは問い12）。解は設定ごとに1つである。付け込める量の下限はゆるいので、「差は示せない」は、「戦略の良さは変わらない」を意味しない。製品に入れるかどうかは、決めていない。

詳しくは[記録](fold-cards-m6-20261129/stage2.md)にある。

## 問い12：製品の大きさの木でも、補正は効くか

判断「補正を100bb cashの卓でも測るか」に基づき、札の配り方を補正する方策を100bb cashの卓で測る。6-max Cash Preflop Symmetric 100bb Product（rakeあり）を、問い11と同じmodeで解き直した。今の解（測る道具をそろえる方策の解）と補正を入れて解いた解を比べる。どちらも2,000 iterationで、補正を入れたmodelで、実際の配りで採点した。値はbb/100で、6席の和である。外部の解に近づくかも調べる。

- modelの値の誤差は、今のmodelでの今の解の6.05から、補正を入れて解いた解で0.69に減った（11%が残る）。先に決めた「直る」に当たる。解き直していない今の解も、採点するmodelを替えるだけで0.79になる。
- 今の解は、補正を入れたmodelで作った最善の応じ方に、実際の配りで+3.60 ± 0.64付け込まれる。先に決めた「大きい」に当たる。今のmodelで作った応じ方は、+0.87 ± 0.58しか得なかった。多く得るのは、後ろの席（CO、BTN、SB、BB）である。
- ただし、3.60の全部が、札の配り方の分ではない。今の解は収束が粗い（NashConvが4.10）。同じだけ収束した補正を入れて解いた解にも、+2.48 ± 0.56が残った。
- 解き直しで付け込める量が減るかは、示せなかった。差は+1.12 ± 0.84で、SEの1.3倍である。応じ方の5つの組のどれでも補正を入れて解いた解の方が小さく、6-max Cash Preflop Symmetric 20bb Benchと同じ向きである。2つの採点は同じ配りを使ったので、対にした差なら、SEはもっと小さいはずである（推測）。今の出力からは出せない。
- 戦略は動いた。先頭でraiseする頻度は、UTGで0.98点、HJで0.51点、COで0.67点、BTNで1.74点、SBで2.62点減った。行動の分布の距離は、いちばん大きいBBで、判断の2.5%である。この木ではseedのゆれを測っていないので、ゆれとの比べはできない。
- 外部の解（同じ卓、同じ深さ）との距離は、全体では変わらなかった（変化は1割より小さい）。先頭のraiseは、今の解が外部の解より多くraiseしていたBTNとSBで近づき、少なくraiseしていたUTG、HJ、COで離れた。foldした席の札を見ないことは、外部の解との違いの主な原因ではない。外部の解と比べた数値は、local-onlyである。
- 収束は悪くなっていない（自分のmodelの中のNashConvは、補正を入れて解いた解が4.14、今の解が4.10）。1 iterationの時間は、約1.5%長くなるだけである。この木では、補正に関係ないPostflopの学習が、時間のほとんどを占める。
- cloudで行った（約$3.79、上限$5）。途中で、2台ともSpotの回収に遭い、今の解の採点はやり直し、補正を入れて解いた解は保存した状態から続けた。

限界：解は設定ごとに1つで、seedのゆれを測っていない。今の解も補正を入れて解いた解も収束が粗い。付け込める量の下限はゆるい。外部の解のPostflopのmodelと精度は見えず、近いことは正しいことと同じではない。製品に入れるかどうかは、決めていない。

詳しくは[記録](fold-cards-m6-20261129/k1.md)にある。

## 問い13：残った誤差を、もう少し計算を使って減らせるか

判断「補正を製品に入れるか」で、利用者が、札の配り方を補正する方策を製品に入れる方向で進め、もう少し正確にすると決めた。6-max Cash Preflop Symmetric 20bb Checkdownで、3つのmodel（今のmodel、`fold_cards`、それに残った相手同士の札の重なりを数えるmode `disjoint_hands`を足したもの）の値を、実際の配りと比べた。値はbb/100である。

- 3人以上で残る所は、直った。全員が同じ確率で打つ戦略で、3〜5人で残る所の誤差（今のmodelで+22.94、+47.39、+34.13）が、SEの中に入った。解けた戦略でも、3人で残る所の卓全体の誤差が+0.30 → +0.00になった。Postflopのある木（6-max Cash Preflop Symmetric 20bb Bench）の荒い解でも、3人以上のall-inの誤差が−11.84 → +0.19になった。時間は、`fold_cards`に対して約6%増える。
- 解けた戦略への効き方は、小さい。`fold_cards`で解いた解と、`disjoint_hands`で解いた解の間で、付け込める量の差は読めなかった。
- `fold_cards`は、この木でも解を良くした。今のmodelの解は、foldした席の札を見る相手に、実際の配りで+0.50 ± 0.15付け込まれる。補正を入れて解いた解では、SEの3倍に届く応じ方が無かった。
- 補正を2枚の組ごとに持つ形は、今の形と差が無かった。手の配り方の側の残りは、測定のゆれの中にある。
- 残る誤差でいちばん大きいのは、boardの分である。foldした席の札はboardに出ないが、modelは、手と手の勝ち負けを出すときに、これを見ていない。2人で残る所に、6席の絶対値の和で1.7（BBが−0.74 ± 0.25、BTNが+0.40 ± 0.19、COが+0.36 ± 0.15）が残る。6-max Cash Preflop Symmetric 20bb Benchの「2人でflop」にも、SBとBBに出ていた（問い11の採点を席ごとに見直した）。前の段では、終わりの種類ごとに6席の符号付きの和を見ていたので、席の間の付け替えを見落としていた。
- 狭いrangeで始めると、solverに入れた形の補正は役に立たない。6席とも約2割の手で始める設定では、2人で残る所の誤差がほとんど減らず（15.64 → 13.73）、補正を入れて解いた解は、実際の配りに合わせた応じ方に97.20付け込まれた（今のmodelの解は62.63）。最初の試しの形（席を順に見て、rangeの中で配り直す）なら、同じ誤差は2.25に減る。solverに入れた形は、相手の手に、foldした席のrangeと両立する度合いを掛けていない。今のmodelそのものも、狭いrangeでは粗い。
- 手元だけで行った（$0）。製品の動きと仕様は変えていない。

限界：物差しは、6-max Cash Preflop Symmetric 20bb Checkdownである。6-max Cash Preflop Symmetric 100bb Productでは測っていない。解は設定ごとに1つである。boardの分の向きの説明と、狭いrangeの原因は、見立て（推測）である。製品への入れ方（既定の向き、狭いrangeの扱い）と、boardの分を直すかは、決まっていない。

詳しくは[記録](disjoint-hands-20261130/README.md)にある。

## 問い14：狭いrangeとboardの分を直し、製品の既定にできるか

判断「補正の続き（既定の向き、狭いrange、boardの分、S3に残ったもの）」で、利用者が、既定をonにし、狭いrangeはsolverの形を直して同じ物差しで測り、boardの分は保存した解で測ってから解き直す、と決めた。値はbb/100である。

- 狭いrangeの原因は、solverの形だった。どこかの席のrangeが全部の手でないとき、線の確率を、2つの山（線で札が抜けた山と、rangeだけで札が抜けた山）での配りの数の比として数えるように直した。全部の手で始まる木の値は、前とbit単位で同じである。6席とも約2割の手で始める木の今のmodelの解では、席ごとの誤差の絶対値の和が15.25 → 3.45になった（今のmodelは23.54）。
- boardの分は、2人のshowdownの表をboardにある札のrankごとに分けた表（8.9 MB、作るのは1回で約2分）を作り、foldの後のrankごとの出やすさで、Preflopで2人が残るshowdownの値を1次の近似で動かす形（`board_cards`）にした。6-max Cash Preflop Symmetric 20bb Checkdownの保存した今のmodelの解では、席ごとの誤差の絶対値の和が1.88 → 0.74になり、SEの和（1.03）より小さくなった。狭いrangeの今のmodelの解では3.45 → 2.01である。
- 解き直した。同じ木のboardの分まで入れた解は、modelの誤差の和0.83（SEの和0.97）で、3つを合わせたmodelの応じ方に付け込まれなかった（−0.15 ± 0.10）。前の今のmodelの解と`disjoint_hands`で解いた解は、同じ応じ方に1.25 ± 0.17と1.00 ± 0.16付け込まれた。狭いrangeのboardの分まで入れた解は、実際の配りに合わせて決めた応じ方への付け込まれ方が1.94 ± 0.46で、今のmodelの解（62.63）や前の形の解（97.20）より、ずっと小さい。
- 2枚の組ごとに持つ形、2人の手の札を合わせる形、heroの手の重みは、試して入れなかった（効かないか、悪くなった）。
- 製品では、chip EVのtrunkで`[solver] bunching`の既定を`true`にした（3つのmodeを合わせたもの）。このときは、ICMで`true`はerrorだった（12-10に、ICMでも既定を`true`にした。問い20）。前に解いたchip EVのcheckpointは、表のidentityが合わず、明示errorで止まる。`disjoint_hands`も既定に入れることは、利用者に聞かずに仮に決めた。
- 手元だけで行った（$0）。

限界：物差しは、6-max Cash Preflop Symmetric 20bb Checkdownである。2人のflopのleafで配るboardと、3人以上のshowdownには、boardの分を入れていない。Postflopのある木（6-max Cash Preflop Symmetric 20bb Bench、6-max Cash Preflop Symmetric 100bb Product）での確かめは、cloudが要るので伺う。狭いrangeには、BBに約1が残り、原因は分からない。解は設定ごとに1つで、時間は負荷のある機械で測った。

詳しくは[記録](board-cards-20261201/README.md)にある。

## 問い15：製品の既定の解は、選択肢が同じ外部の解とどれだけ違うか

判断「物差しの整理と、100bb cashの物差し」に基づき、GTO Wizardの「Cash 6max NL50、100bb、Simple」と同じ選択肢の木を、製品の既定の設定（`bunching`をon）で、cloudで解いた（seed 0、2,000 iteration）。6-max Cash Preflop Symmetric 100bb Simpleでは、3人以上でflopに行かない。

- 行動を3種類にまとめた外部の解との距離は、札の配り方を補正する方策の100bb cashの卓で補正を入れて解いた解より縮んだが、その解の3分の2までは縮まなかった。先に決めた線で「両方」である。3betより後の判断が一番縮んだ。先頭でraiseする頻度の向き（UTG、HJ、COは外部の解より少なく、BTNとSBは多い）は、6-max Cash Preflop Symmetric 100bb Productと同じである。
- 値は、全体の水準は合うが、nodeによって逆の向きに外れ、1つの係数では合わない。そのため、外部のEVで測った損は読まない。
- 実際の配りとの値の差は、6席の絶対値の和で2.12 bb/100（SEの和2.33）、付け込める量の下限は+2.98 ± 2.34で、6-max Cash Preflop Symmetric 100bb Productの補正を入れて解いた解（0.69、+2.48 ± 0.56）と差は示せない。採点は1,024 boardで、SEは同じ木の約2倍だった。
- 自分のmodelの中のNashConvは、2,000 iterationで4.26 bb/100（同じ比較対象の解は4.14）である。3人以上のflopに行く割合は約0.009%だった。
- cloudで約$3.9（Spotの回収で11台を使った）。

限界：解は1つで、seedのゆれは測っていない。外部の解に近いことは、正しいことと同じではない。採点のboardが少ない。

詳しくは[記録](simple-cash-20261202/README.md)にある。外部の解と比べた数値は、local-onlyの`E:\solvers-data\p2-verify\simple\score\`にある。

## 問い16：flop以降にall-inを目指すsizeを置くと、flopの近似は良くなるか

利用者が決めた木（判断「flop以降のbet sizeを見直す方策の、eの木」）で、flop以降のbetとraiseに`e`とall-inを置き、`e`がpotの100%より大きい所に50%を足した。比べる相手は、条件の木と50%の木である。6-max Cash Preflop Symmetric 100bb ProductのSRP・3bet・4betと、6-max Tournament ICM Preflop Asymmetric Productの3bet・4betで、HU Postflop solverの正解と学び直しを、どれも手元のPCで作った（$0）。

- stackが違う2人では、Preflop solverの`e`とHU Postflop solverの`e`が一致しなかった。利用者の判断で、Preflop solverの`e`と`Ne`を、`%effective`と同じ基準（相手が合わせられる額）へ向けるように製品を変えた（判断「Preflop solverの`e`の目指す額」）。変えた後は、2つのsolverの木の選択肢が一致した。
- eの木のKPIは、50%の木に対して、5つの帯のどれでも「同じ」だった。条件の木に対しては、3betで2つの卓とも「良い」。
- SRPでは、eの木の1 sizeの正解は50%の木の正解より複数sizeの正解に近かったが、手のまとめ方の誤差が増え、KPIは縮まなかった。
- suited connectorの値の差は、小さいsizeの木で負に出る帯があり、利用者の見立ての向きに合う。eの木では縮まず、2つの帯では50%の木より広がった。
- この差を、手のまとめ方の分（flopの近似 − その木の1 sizeの正解）とbet sizeの木の分（その木の1 sizeの正解 − 複数sizeの正解）に分けると（12-08）、3bet・4betの差はほぼ全部が手のまとめ方の分だった。bet sizeの木の分が大きく負に出たのは、100bb cashのSRPの条件の木だけで、50%の木で消えている。eの木で広がった分も、手のまとめ方の分だった。
- 製品の大きさでは、eの木は50%の木より戦略のslotが約2割多い。

限界：Preflopの解の動きは測っていない。3bet・4betの複数sizeの正解の多くは粗い。SRPは1本・16 flopだけである。

詳しくは[記録](e-tree-20261206/README.md)にある。複数sizeの正解で測った数値は、local-onlyの`E:\solvers-data\p2-verify\e-tree\eval\`にある。次の手として、flopの近似の手のまとめ方を細かくして学び直した（問い17）。

## 問い17：suited connectorを低く見る差は、flopの近似の手のまとめ方を細かくすると縮むか

問い16の内訳で、3bet・4betのsuited connectorの差は、ほぼ全部が手のまとめ方の分（flopの近似 − その木の1 sizeの正解）だった。利用者の判断（判断「suited connectorの値の差の内訳の後の手」）で、50%の木とeの木を、手のまとめ方を変えた3つの形で学び直した（12-08。手元のPCで始め、残りをcloudで解いた。約$0.87）。

- drawを細かく分ける形（backdoor flush draw、gutshot、flopのdrawの有無をturnとriverでも覚える）は、どちらの木でも効かなかった。差はむしろ広がる向きで、eの木では手のまとめ方の誤差全体も悪くした。
- 強さの組と標本を倍にする形（32 × 4組、1 iterationのboard 64）は、どちらの木でも「一部」だった（50%の木では100bb cashの3bet、eの木では100bb cashの3betと決勝卓の3betで縮んだ）。
- 標本だけを倍にする形（1 iterationのboard 64）は、50%の木で「効く」だった。100bb cashの3betの差は−1.78から−0.76に、4betは−1.15から−0.63になり、どちらもばらつきの2倍の内に入った。100bb cashの3betでは手のまとめ方の誤差全体も良くなり（2.51 → 2.21）、KPIはどの帯でも悪くならなかった。
- 先に決めた読み方では、この差は組の細かさではなく、学び直しの標本の量の問題である。組を倍にすると1つの組の標本が減るので、標本を倍にした効きが一部消えるとみる（推測）。
- eの木は、同じ形どうしでも50%の木より良くならず、決勝卓の3betでは悪い向きだった。

続きの確かめ（12-08、cloud、約$0.91、判断「手のまとめ方を細かくした比べの後の手」）では、50%の木を、iterationを倍にする形、boardを4倍にする形、今の形のseedを変えた形でも学び直した。

- seedを変えただけでは、100bb cashの3bet・4betの差は動かなかった（+0.02、−0.04）。標本だけを倍にする形の効きは、seedの偶然ではない。
- iterationを倍にする形も、標本だけを倍にする形と同じだけ縮めた（100bb cashの3betで−1.01、4betで−0.78）。効いているのは、1 iterationのboard数ではなく、標本の総数（iteration × board数）である。
- boardを4倍にする形では、100bb cashの3betが+0.01、4betが+0.08になり、差はほぼ消えた。手のまとめ方の誤差全体とKPIは、どの形でも悪くならなかった。決勝卓の3betでは、suited connectorを高く見る側へ少し行き過ぎた（+1.31（±0.63））。
- suited connectorを低く見る差は、標本の少なさから来る偏りとみる。suited connectorの値は、まれにしか来ないrunoutから来るので、標本が少ないと低く出やすい（推測）。

限界：50%の木でしか解いていない。Preflopの解の動きは測っていない。製品の学習で標本を倍にすると、時間は約2倍になるとみる（推測）。

詳しくは[記録](hand-split-20261208/README.md)にある。KPIの数値は、local-onlyの`E:\solvers-data\p2-verify\hand-split\eval\`にある。次の手として、製品の学習のboardを64にして、6-max Cash Preflop Symmetric 100bb Simpleを解き直す（[記録](boards64-simple-20261208/README.md)）。

## 問い18：製品の学習のboardを増やすと、Preflopの解は動くか

問い17で、suited connectorを低く見る差は学び直しの標本の総数で縮んだ。利用者の判断（判断「手のまとめ方を細かくした比べの後の手」）で、6-max Cash Preflop Symmetric 100bb Simpleを、製品の学習の1 iterationのboardを32から64にした形と、seedだけを変えた形で解き直し、12-03の解からの動きを比べた（12-08、cloud、約$6.2）。

- 全部の手の戦略の確率の違いは、seedを変えた解が0.64%、boardを64にした解が1.25%で、seedのゆれの1.97倍だった。先に決めた読み方では「少し動く」（2倍の線のすぐ下）である。openが減り、openに対して続ける手が増え、3betより後のraiseが減った。
- suited connectorの確率の違いは、seedのゆれの1.38倍で「seedのゆれと同じくらい」だった。ただし向きは揃っていて、foldしない確率が+1.13点、raiseする確率が+1.01点で、どの群でも多く続けた。問い17の、標本の少なさがsuited connectorを低く見せていたことと同じ向きである。
- 外部の解からは、2つの距離のどちらでも、どの群でも遠のいた。suited connectorだけで見ると外部の解の方へ動いたが、差の大半は残った。
- 自分のmodelの中のNashConvは、4.26（今の解）、3.99（seedを変えた解）、3.63（boardを64にした解）bb/100だった。1 iterationの時間は1.85倍になった。
- 先に決めた製品への読みは「それ以外」で、製品の既定を変えるかを伺っている。

限界：seedのゆれは、seedを変えた解1つで測った。木は1つだけである。外部の解に近いことは、正しいことと同じではない。

詳しくは[記録](boards64-simple-20261208/README.md)にある。外部の解と比べた数値は、local-onlyの`E:\solvers-data\p2-verify\boards64\`にある。

## 問い19：ICMの木では、札の配り方の近似で、席の値はどれだけずれるか

ICMでは、foldした席の札の補正（`[solver] bunching`）が使えず、実際の配り方での採点もchip EVの木だけだった。利用者の判断（判断「ICMの扱いを先にする」）で、ICMの木を実際の配り方で採点する道具を作り、flop以降を誰も賭けない6人の決勝卓（6-max Tournament ICM Preflop Asymmetric Checkdown）で測った（12-09、手元、$0）。数は、100 handあたりの賞金総額の%である。

- 300 iteration解いた戦略で、modelの値は6席のうち5席で実際の配りの値より高かった。差はBTNが+1.30 ± 0.08、SBが+0.98 ± 0.10、BBが+0.59 ± 0.10で、6席の絶対値の和は3.43（標準誤差の和0.43）である。modelの中のNashConv（0.051）の約70倍で、収束の残りではない。
- modelの6席の値を足すと+3.22になる（本当は0）。そのうち+1.36は、全員が降りて1席が残るhandで出る。chip EVで、foldした席の札の補正が直した誤差と同じ形である。
- 降りた席の値の分は、差の11%（0.38 ± 0.13）だった。ICMにしか無い近似（降りた席の賞金の値を、その席自身の札で条件付けない）は、この戦略では主な分ではない。
- 全員が同じ確率で打つ戦略では、3人以上で残るhandで、残った席の値が高く出た。chip EVの同じ測定と同じ形で、残った相手同士の札の重なりを数えていない分である。
- 目安のchipに直すと、6席の絶対値の和は約10 bb/100になる。chip EVの同じ木（stackは違う）の4.56 bb/100より大きい。
- 先に決めた読み方で「値がずれる」と読み、補正をICMに入れる段へ進む。

限界：木は1つで、flop以降を誰も賭けない。戦略がどれだけ悪くなるか（付け込める量）は、PCのmemoryが足りず測れていない。chipへの換算は、ICMの式で別に計算した目安である。

詳しくは[記録](icm-deal-20261209/README.md)にある。

## 問い20：札の配り方の補正は、ICMでも効くか。補正の無い解は、どれだけ付け込めるか

chip EVの3つの補正（foldした席の札、残った相手同士の札の重なり、boardの分）を、賞金のある木でも使えるようにし、問い19と同じ木で測った（12-09〜12-10。評価し直しは手元、解き直しと採点はcloudで約$0.27（推測））。数は、100 handあたりの賞金総額の%である。

- 同じ戦略を、補正を入れたmodelで評価し直すと、席の値の差の絶対値の和は3.43から0.27になり、どの席の差も標準誤差の2倍以内になった。先に決めた読み方で「補正はICMでも効く」と読んだ。
- 降りた席は、その下のterminalごとに、残っている席と同じように扱う形にした。降りた所までの補正だけを使う初めの形では、降りた席の差が残った。
- 補正の無いmodelの解に対して、補正を入れたmodelが作る応じ方は、実際の配りで、6席の和で+1.13 ± 0.08を得た。「今の解は、札の配り方のせいで付け込める」と読んだ。補正の無いmodelの中でのNashConv（0.051）の約22倍である。
- 補正を入れて解き直した解は、値の誤差が0.30だった。補正の無いmodelが作る応じ方は、この解に対して、実際の配りで0.83 ± 0.08を失った。
- 利用者の指示で、3つ全部の補正を、ICMでも製品の既定にした（12-10。判断「ICMの補正の製品の既定」）。flopのleafがある木でも通るように、降りた席の値をflopのleafでも同じ形にした。

限界：木は1つで、flop以降を誰も賭けない。flopのある決勝卓では測っていない。解き直した解を、補正を入れたmodelの応じ方で採点することは、していない。seedは1つである。

詳しくは[記録](icm-fold-cards-20261209/README.md)にある。

## 問い21：flopのある決勝卓では、補正でPreflop rangeと値はどう変わるか

製品が実際に解く形（2人のflopを解く木）で確かめた。6-max Tournament ICM Preflop Asymmetric Generalを、補正あり（製品の既定）と補正なしで、今のcodeで1,000 + 1,000 iteration解いた（12-10、cloud、約$8.3）。実際の配りで採点する道具は、賞金のある、flopのleafがある木へ延ばした。数は、100 handあたりの賞金総額の%である。

- 補正で、後ろの席が狭くなった。前の席が全員降りた後に最初に入る頻度は、BTNが52.2%から47.3%、SBが67.2%から62.3%になった。減った分は、ほぼall-inである。SBのall-inに対するBBのcallは、37.5%から33.3%になった。
- 外部の解との距離は、補正ありのほうが小さい。差は、解き方の揺れ（同じ解の1回目と2回目のpassの間の距離）より大きい。先に決めた読み方で「補正は、rangeを外部の解の向きへ動かす」と読んだ。数値はlocal-onlyである。
- 値の誤差（modelの値と実際の配りの値の、6席の差の絶対値の和）は、補正なしが2.50 ± 0.26、補正ありが0.27 ± 0.35だった。「補正は、flopのある木でも値を合わせる」と読んだ。
- 補正なしの解は、補正を入れたmodelの応じ方に、実際の配りで+0.98 ± 0.08を取られた。「補正なしの解は、flopのある木でも付け込める」と読んだ。補正ありの解では、同じ測り方で得を示せなかった（+0.06 ± 0.09）。
- 補正なしのmodelは、実際の配りを使わなくても、ずれが見える。6席の値の和は、実際には0だが、補正なしのmodelでは+2.49、補正ありのmodelでは−0.007だった。
- 2人のflopで終わるhandには、標準誤差の3倍を超える差は無かった。3人以上のflopで終わるhandには、補正の後にも差が残った（6席の絶対値の和で0.5〜0.6）。

限界：木は1つ、seedは1つである。付け込める量は下限である。実際の配りに合わせて作った応じ方は、補正ありの解からも+0.30 ± 0.01を得ていて、収束の残りとmodelに残る誤差のどちらかは分けていない。外部の解は、賞金表が推定で、Postflopのmodelも違う。

詳しくは[記録](icm-flop-20261210/README.md)にある。

## まだ分かっていないこと

- seedのゆれの物差し。指示書の`s_seed`は実測に合わなかった（予測27.4%、実測1.13%）。gapの区分ごとの`s_seed_bin`を足し、2026-12-03に、これを物差しにすると決めた（判断「物差しの整理の後の手」）。
- 今の製品の設定（`olh`）でのseedの入れ替え。2つ目のseedの解は、手元のPCの記憶に収まらない。
- 3人以上のleafで、外部の解に合わせずに引きすぎを埋める方法。学習の中で3人のflopを解く形は戦略を近づけたが、値の測り方とNashConvの課題を残して閉じた。3人のflopを学習の中で解く方策の手元の段（問い9）で、値の課題のうち3人のPostflopの中の分を直す形を作り、cloudの段で6-max Cash Preflop Symmetric 100bb Generalを解き直した。callの値の差は先に決めた線を超えて縮んだが、値の差の大半は残った。残りの出どころは分かっていない。学習の中で3人のflopを解く形のNashConvが大きい原因は、leafの解の不足ではない所まで分かった。
- 3bet・4betの複数sizeの正解を解き直すと、KPIとsizeの差がどう変わるか。
- 選び直した固定の組の、資源の多い16倍の段と全体の解での結果。測らずに組の決め方の比べ直しを閉じた（判断「検証の進め方」）。
- 6-max Tournament ICM Preflop Asymmetric Product の UTG open・HJ 3bet・BTN 4bet・HJ callだけが、SPRの低いlineの選び直しで悪化する理由。
- 同じlineの8 flopが、正解を詰めても収束しない理由。
- 見えている札だけで組を決める決め方の、3人以上の卓でのPreflopの解。測らないまま製品の決め方にした。6-max Cash Preflop Symmetric 100bb Productを今の決め方で解くと、1,000 iterationのNashConvは5.55で、前の決め方の6.06（同じseed）より大きくはなかった（問い8）。Preflopの戦略の違いと、時間の差は比べていない。
- 標本を増やすと悪くなる現象（6-max Cash Preflop Symmetric 100bb Product の UTG open・SB 3bet・UTG call）の原因。後の札の漏れではなかった。
- sizeを動かしたときの傾き（flop以降のbet sizeを見直す方策に寄せた）と、残りの案（保留）。eの木の比べでは、Preflopの解の動きを測っていない。
- 本線の測る道具をそろえる方策の残り（評価のboardを増やした比べ、seedを3つ以上にすること）と、3人のflopを学習の中で解く方策、2人のflopをHU Postflop solverの解で置き換える方策、flop以降のbet sizeを見直す方策、札の配り方を補正する方策で測るもの（[計画](plan.md#本線の方策)）。
- 札の配り方の近似が、戦略をどれだけ悪くするか。近似の補正は、値の誤差の中心を消す（問い10）。補正を入れたmodelの応じ方で測ると、6-max Cash Preflop Symmetric 100bb Productの今の解の下限は3.60 ± 0.64で、今のmodelの応じ方で測った0.90より大きい。補正を入れて解いた解は、6-max Cash Preflop Symmetric 20bb Benchでも同じ製品の木でも下限が小さい側に出たが、差は示せなかった（問い11、問い12）。同じ配りで対にした差と、seedのゆれは、測っていない。よく収束した製品の解でも、測っていない。
- ICMの木で、3人以上のflopで終わるhandの値に、補正の後にも残る差の出どころ（問い21）。候補は前の記録に3つあり、今は確かめない（判断「3人以上のflopに残った値の差の扱い」）。8人の決勝卓の採点で、残った席の数ごとに見る。8人の決勝卓では、札の配り方の補正の効きを測っていない。
- 実際のgameで付け込める量の上限。測れたのは下限だけである。
