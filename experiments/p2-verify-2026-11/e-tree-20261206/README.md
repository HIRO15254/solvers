# flop以降のbetに、all-inを目指すsizeを足した木（eの木）の比べ（2026-12-06）

- 段：flop以降のbet sizeを見直す方策の、最初の比べ。木と比べ方は利用者が決めた（判断「flop以降のbet sizeを見直す方策の、eの木」）。
- 状態：比べは済み（12-06、手元のPC、$0）。2つの卓の5つの帯のどれでも、eの木のKPIは50%の木と「同じ」だった。条件の木よりは、3betで2つの卓とも「良い」。suited connectorの値の差はeの木で縮まず、2つの帯では広がった（[読み](#読み)）。差を2つに分けると（12-08）、3bet・4betの差は、ほぼ全部が手のまとめ方の分だった（[内訳](#suited-connectorの値の差の内訳)）。続けて手のまとめ方を細かくして学び直すと（12-08）、その分は組の細かさではなく、学び直しの標本の量で決まっていた（[記録](../hand-split-20261208/README.md#読み)）。

## 何を確かめるか

前の作業では、flop以降を50%の木にすると、3bet・4betのKPIが条件の木より下がった（[flop以降の木の比べ](../../p2-abstraction-2026-11/phase5.md)）。
11-21のSRPの直接solveでも、50%の1 sizeの正解は、条件の木の1 sizeの正解より複数sizeの正解に近かった（[問い4](../summary.md#問い4複数sizeとの差を安く測れるか)）。

利用者は、suited connectorのような手の強みは大きなpotで出るので、どこからでもall-inを目指すsizeを使えるようにしたいとして、次の木を決めた。

- 問い：eの木で学び直したflopの近似は、条件の木と50%の木で学び直したものより、複数sizeの正解に近い値を出すか。SRPを含めて、帯（SRP、3bet、4bet）ごとに見る。
- 問い：suited connectorの値は、複数sizeの正解より低く出ていないか。eの木で、その差は縮むか。

## 木

eの木のbetとraiseの選択肢は、次のとおりである。1つの街のbetとraiseは計2回までで、ほかの木と同じである。

| 場所 | 選択肢 |
|---|---|
| どこでも | `e`、all-in |
| `e`がpotの100%より大きい所 | 50%、`e`、all-in |

- `e`は、その場所から残りの街でちょうどall-inになる大きさである（[共通入力のsize](../../../docs/nlh-input-v1.jp.md#size-literalと解決順序)）。flopでは`3e`、turnでは`2e`と同じで、riverではall-inになる。
- betでは、`e`がpotの100%より大きいのは、stackとpotの比が、flopで13、turnで4、riverで1より大きいときである。
- raiseの大きさは、`50%`のraiseと同じく、callした後のpotで測る。規則には変数どうしの計算が無いので、raiseの条件は、相手のbetの大きさ（`facing_pct`）を5点ずつの幅に分けて書いた。境目の誤差は、callした後のpotの2.5%以内である。
- 規則は[`scripts/e_tree.py`](scripts/e_tree.py)が書く。

製品で6-max Cash Preflop Symmetric 100bb Productを丸ごと解くときの大きさ（`solvers validate --resources`）は、次のとおりである。

| flop以降の木 | 戦略のslot | 記憶 |
|---|---:|---:|
| 条件の木 | 4.13億 | 28.8 GB |
| 50%の木 | 3.25億 | 29.6 GB |
| eの木 | 3.95億 | 30.5 GB |

### 手元の試し（12-06）

- HU Postflop solverの木（`solvers tree --node all`）を、6-max Cash Preflop Symmetric 100bb ProductのSRP 1本・3bet 1本・4bet 1本と、6-max Tournament ICM Preflop Asymmetric Productの3bet 1本・4bet 1本で調べた。
  - どのnodeでも、50%があるのは`e`がpotの100%より大きい所だけだった（[`scripts/check_menus.py`](scripts/check_menus.py)）。
  - raiseの境目の近くで、反対側に入ったnodeも無かった。
- Preflop solverのflopの近似の木を、同じlineで短く学習して書き出し、HU Postflop solverの木と比べた（[`scripts/compare_menus.py`](scripts/compare_menus.py)）。
  - 6-max Cash Preflop Symmetric 100bb Productの3本では、全部のnodeで選択肢が一致した（SRP 624、3bet 174、4bet 164）。
  - 6-max Tournament ICM Preflop Asymmetric Productの2本では、一致しなかった。stackが違う2人では、Preflop solverの`e`とall-inは打つ人自身のstackで決まり、HU Postflop solverでは2人の小さい方のstackで決まるためである（共通入力のsizeの決まりどおり）。一方、50%を足す条件のSPRは、どちらも小さい方のstackで測る。
  - Preflop solverの`e`を変えた後（[stackが違う2人の`e`](#stackが違う2人のe)）は、2本とも、相手が合わせられる額を超える額を同じall-inと見なせば、全部のnodeで選択肢が一致した（3bet 164、4bet 100）。4betでは、Preflop solverのnodeが4つ多い。打つ人が相手をcoverするとき、最小のraiseへ引き上げた額が相手が合わせられる額にちょうど届き、Preflop solverでは自分のall-inと別の選択肢として残るためである（例：相手がそのturnで2bbまでしか出せないときの、2bbへのraiseと6bbのall-in）。sizeを最小額へ引き上げる決まりは`e`に依らない。
- 計時（手元のPC、i7-10700KF）：
  - HU Postflop solverの正解は、8 threadで1 flopが、SRP 625秒（目標0.1% pot）、3bet 23秒、4bet 7秒（目標0.3% pot）だった。
  - flopの近似の学び直しは、4 threadで100 iterationが、SRPで条件の木38秒、50%の木61秒、eの木75秒だった。

### stackが違う2人の`e`

手元の試しで、stackが違う2人では、2つのsolverの`e`が一致しないと分かった。利用者は、先にPreflop solverの`e`の決め方を変える案を出すように求めた（判断「eの木の比べの場所と、stackが違う2人の`e`」）。

- 今の決まり（[共通入力のsize](../../../docs/nlh-input-v1.jp.md#size-literalと解決順序)）：Preflop solverの`e`と`Ne`は、打つ人自身が届く額を目指す。HU Postflop solverの木は2人の小さい方のstackで組むので、`e`は小さい方のstackを目指す。
  - 例：6-max Tournament ICM Preflop Asymmetric Productの4bet potで、BBの残りが7bb、COの残りが3bbのとき、flopのBBの`e`は、Preflop solverで約2bb、HU Postflop solverで1bb（最小のbet）になる。
  - 50%を足す条件の`spr`は、どちらのsolverでも小さい方のstackで測る。そのためPreflop solverでは、`e`がpotの100%を超えても50%が無い所が出る。
- 案：Preflop solverの`e`と`Ne`の目指す額を、`%effective`と同じ基準（打つ人自身が届く額と、foldしていない相手が届く最大の額の小さい方）にする。計算した額がその基準に届くなら、all-in（打つ人自身が届く額）を返す。riverの`e`がall-inと別の額にならないためである。利用者が、案のとおり変えると決めた（判断「Preflop solverの`e`の目指す額」）。
- 影響（コードと仕様を読んだ範囲）：
  - HU Postflop solverは変わらない（打つ人が届く額が、既に小さい方のstackである）。
  - Preflop solverで変わるのは、打つ人が残る相手の全員より多くstackを持つ所の`e`と`Ne`だけである。Preflopの`e`（残り4街）も同じ規則で変わる。
  - 製品が既定で書くscriptは`e`を使わないので、既定の解は変わらない。`e`を使うscriptでは木が変わる。
  - 変える物：共通入力の仕様（sizeの表と説明）、`crates/nlh`のsizeの解決とそのunit test、CHANGELOG。CLI referenceと利用の手引きは`Ne`の名前だけを挙げているので、変えなかった。
- 変えたもの（12-06）：[共通入力のsize](../../../docs/nlh-input-v1.jp.md#size-literalと解決順序)に、相手が合わせられる額（`%effective`と同じ基準）を足し、`e`と`Ne`をそこへ向けた。`crates/nlh`の`SizeContext`と`BettingState::size_context`を変え、2つのunit test（打つ人が相手をcoverする2人の場合と、3人で深い相手に合わせる場合）を足した。

## 比べ方

- 比べる木：条件の木、50%の木、eの木。rangeは前の作業の製品の解で固定する。
- 卓とline：複数sizeの正解があるlineを使う。
  - 6-max Cash Preflop Symmetric 100bb Product：SRP（BTN open・BB call）1本・16 flop、3bet 4本・32 flop、4bet 4本・64 flop。
  - 6-max Tournament ICM Preflop Asymmetric Product：3bet 4本・32 flop、4bet 4本・64 flop。Preflop solverの`e`の決め方を変えてから測る（[stackが違う2人の`e`](#stackが違う2人のe)）。
- 学び直し：前の作業と同じ道具（`matrix_run.py`）で、3つの木とも同じ設定にする。2,000 iteration、32 board、seed 1、4 thread。診断は2,048 board、riverは4枚である。前の作業の学び直しは、組の決め方が今と違うので使わない。
- 新しく作る正解：eの木の正解を、HU Postflop solverで作る。SRPは11-21と同じく目標0.1% pot・1 flop 30分まで、3bet・4betは前の作業の1 sizeの正解と同じく目標0.3% pot・1 flop 3分までとする。
- 測るもの：
  - KPI：flopの近似の値と、複数sizeの正解との差。
  - sizeの差：eの木の正解と、複数sizeの正解との差。
  - 手のまとめ方の誤差：それぞれの木の、自分の正解との差。条件の木と50%の木は、記録の正解を使う。
  - suited connector（54s、65s、76s、87s、98s、T9s、JTs）の値：flopの近似の値から複数sizeの正解の値を引いた差を、符号つきで、手の来やすさで重みをつけて平均する。
- 差は、同じflopで対にして、flopについてのjackknifeでばらつきを出す。

## 先に決めた読み方

- 帯ごとに、eの木のKPIから50%の木のKPIを引いた差と、eの木のKPIから条件の木のKPIを引いた差を見る。差が負で、絶対値がばらつきの2倍を超えれば「良い」、正で2倍を超えれば「悪い」、それ以外は「同じ」と読む。
- eの木が、50%の木に対してどの帯でも「悪い」でなく、1つ以上の帯で「良い」なら、Preflopを解き直して確かめる候補にする。解き直すかは、別に伺う。
- eの木が、50%の木に対してどれかの帯で「悪い」なら、この形のままは勧めない。
- 全部の帯で「同じ」なら、製品の重さと、suited connectorの値の差の符号を添えて、扱いを伺う。
- suited connectorの値の差が、条件の木か50%の木で負に、ばらつきの2倍より大きく出て、eの木でその差が縮むなら、利用者の見立て（大きなpotの強みを、小さいsizeの木は低く見る）に合うと読む。

## 結果（6-max Cash Preflop Symmetric 100bb Product）

手元のPC（i7-10700KF、32 GB）で、12-06に測った。複数sizeの正解で測った値は書かず、読みだけを書く（[限界](#限界)）。

- eの木の正解：SRPの16 flopは、どれも目標の0.1% potに届いた（16 threadで1 flop 331〜1,542秒）。3bet・4betの384 flopは、どれも時間の上限に当たらなかった。
  - SRPを2つ同時に解くと（1つ約13 GiB）、PCの記憶が足りずに4 flopが落ちた。1つずつ解き直した。
- 学び直し：9本ずつを4本同時に回し、条件の木52分、50%の木45分、eの木50分だった。

KPI（eの木から相手の木を引いた差の読み）：

| 帯 | 50%の木に対して | 条件の木に対して |
|---|---|---|
| SRP | 同じ（eの木が大きい向き） | 同じ |
| 3bet | 同じ | 良い |
| 4bet | 同じ | 同じ |
| 全帯 | 同じ（eの木が大きい向き） | 同じ |

sizeの差（1 sizeの正解と複数sizeの正解の差）は、50%の木と比べて、eの木がSRPで小さく（ばらつきの2倍を超える）、3bet・4betで大きかった（同じく2倍を超える）。手のまとめ方の誤差（自分の正解との差。単位はflopのpotの%）は次のとおりで、eの木がSRPで最も大きい。

| 帯 | 条件の木 | 50%の木 | eの木 |
|---|---:|---:|---:|
| SRP | 1.52 | 1.68 | 1.84 |
| 3bet | 2.12 | 2.51 | 2.54 |
| 4bet | 2.88 | 1.99 | 1.89 |
| 全帯 | 1.59 | 1.76 | 1.90 |

- SRPでは、eの木の選択肢は複数sizeの木に近づいたが、手のまとめ方の誤差が増え、KPIは縮まなかった（推測：sizeの差の減りを、木が大きくなった分の誤差が打ち消した）。
- 3bet・4betでは、eの木の正解は50%の木の正解より複数sizeの正解から離れたが、KPIは「同じ」だった。この帯の複数sizeの正解の多くは時間の上限で止まった粗いものである。

suited connectorの値の差（flopの近似から複数sizeの正解を引いた差）：

- 条件の木はSRP・3bet・4betで、50%の木は3bet・4betで、負にばらつきの2倍より大きく出た。小さいsizeの木が大きなpotの強みを低く見る、という利用者の見立ての向きに合う。
- eの木も3bet・4betで負に2倍より大きく、SRPでは0に近かった。50%の木との差は、SRP・3betで「同じ」、4betで負の向きに2倍を超えた（差が広がった）。条件の木との差は、どの帯でも2倍に届かなかった。
- 読み：SRPで条件の木に出た差は、50%の木でも消えている。eの木で新しく縮んだ差は無く、3bet・4betの差はどの木でも残った。

## 結果（6-max Tournament ICM Preflop Asymmetric Product）

Preflop solverの`e`の目指す額を変えた後（判断「Preflop solverの`e`の目指す額」）、同じPCで12-06に測った。

- eの木の正解：3bet・4betの384 flopのうち379 flopが目標の0.3% potに届いた。残りの5 flop（3betの1本で1 flop、4betの1本で4 flop）は、時間の上限（1 flop 3分）で止まった。
- 学び直し：8本ずつで、条件の木25分、50%の木10分、eの木22分だった。

| 帯 | KPI：50%の木に対して | KPI：条件の木に対して |
|---|---|---|
| 3bet | 同じ（eの木が大きい向きで、ばらつきの2倍に近い） | 良い |
| 4bet | 同じ | 同じ |
| 全帯 | 同じ（eの木が大きい向き） | 良い |

- 4betでは、3つの木のKPIとsizeの差がほぼ同じだった。stackが浅く、どの木もほとんどの所でall-inに近いsizeしか持たないためである（推測）。
- sizeの差は、3betで、eの木が50%の木より大きい向きだった（ばらつきの2倍に届かない）。
- 手のまとめ方の誤差（自分の正解との差。単位はflopのpotの%）：

| 帯 | 条件の木 | 50%の木 | eの木 |
|---|---:|---:|---:|
| 3bet | 1.58 | 1.29 | 1.42 |
| 4bet | 0.17 | 0.17 | 0.18 |
| 全帯 | 1.57 | 1.28 | 1.41 |

- suited connectorの値の差：3betでは、条件の木とeの木が負にばらつきの2倍より大きく、50%の木は0に近かった。eの木の差は、50%の木とも条件の木とも比べて、負の向きにばらつきの2倍を超えて大きかった。4betでは、どの木も0に近く、木の間の差も無かった。

## 読み

- KPI：eの木は、50%の木に対して、2つの卓の5つの帯（100bb cashのSRP・3bet・4bet、決勝卓の3bet・4bet）のどれでも「同じ」だった。100bb cashのSRPと決勝卓の3betでは、eの木が大きい向きである。先に決めた読み方の「全部の帯で同じ」に当たる。
- 条件の木に対しては、3betで2つの卓とも「良い」で、ほかは「同じ」だった。50%の木も、条件の木に対して、決勝卓の3betで「良い」、100bb cashの3betでばらつきの2倍に近い同じ向きだった。
- 製品の重さ：6-max Cash Preflop Symmetric 100bb Productを丸ごと解くと、eの木は50%の木より、戦略のslotが約2割多く、記憶が0.9 GB多い（[木](#木)）。学び直しの時間も、決勝卓では50%の木の約2倍だった。
- suited connectorの値の差の符号：小さいsizeの木で負に出る差は、条件の木では多くの帯で、50%の木では100bb cashの3bet・4betで見えた。利用者の見立ての向きに合う。ただしeの木では、どの帯でも縮まず、100bb cashの4betと決勝卓の3betでは50%の木より広がった。先に決めた読み方の「eの木でその差が縮む」には当たらない。
- まとめ：この形のeの木は、50%の木より重く、KPIもsuited connectorの値も良くならなかった。扱いは利用者に伺う（判断待ち）。

## suited connectorの値の差の内訳

12-08に、利用者の判断（判断「eの木の比べの後の手」）で、suited connectorの値の差（flopの近似 − 複数sizeの正解）を2つに分けた。今ある結果だけを使い、手元で計算した（$0）。

- 手のまとめ方の分：flopの近似 − その木の1 sizeの正解。
- bet sizeの木の分：その木の1 sizeの正解 − 複数sizeの正解。

2つの分は、両方の正解がある所だけで測り、足すと元の差になる。読みの線は、ばらつきの2倍である。複数sizeの正解を使うので、数値は書かない。

- 3bet・4betの負の差は、2つの卓とも、ほぼ全部が手のまとめ方の分だった。
  - 手のまとめ方の分は、100bb cashの3bet・4betでは3つの木とも、決勝卓の3betでは条件の木とeの木で、負にばらつきの2倍を超えた。
  - bet sizeの木の分は、これらの帯では小さいか正だった。100bb cashの3betでは、50%の木とeの木の1 sizeの正解が、複数sizeの正解よりsuited connectorを高く見た。
- bet sizeの木の分が大きく負に出たのは、100bb cashのSRPの条件の木だけである（ばらつきの2倍に近い）。50%の木もeの木も、この分を消した。条件の木との差は、50%の木でばらつきの2倍を超え、eの木で2倍に近い。ほかに負に2倍を超えた所（100bb cashの4betの50%の木、決勝卓の4betのeの木）は、手のまとめ方の分よりずっと小さい。
- eの木で差が広がった帯（100bb cashの4bet、決勝卓の3bet）では、広がったのは手のまとめ方の分だった。50%の木との差が、負にばらつきの2倍を超えた。bet sizeの木の分は、50%の木と「同じ」だった。

読み：

- 3bet・4betでsuited connectorが低く出る主な原因は、bet sizeの木ではなく、flopの近似の手のまとめ方である。bet sizeの方策では直らない。
- 「小さいsizeの木は大きなpotの強みを低く見る」という利用者の見立てに合うのは、100bb cashのSRPの条件の木だけで、50%の木で既に消えている。
- eの木は、木が大きくなった分、手のまとめ方の分を広げた（推測）。
- 次の候補は、手のまとめ方を細かくして（例：drawの手を別の組にする）比べ直す案である。

## 限界

- 3bet・4betの複数sizeの正解は、多くが時間の上限（1 flop 3分）で止まった粗いものである。SRPの正解は、目標まで解いてある。
- SRPは1本・16 flopだけである。6-max Tournament ICM Preflop Asymmetric ProductにはSRPの複数sizeの正解が無い。
- 測るのはflop以降の値の誤差で、Preflopの戦略がどう動くかは、この比べでは分からない。
- 内訳の手のまとめ方の分には、flopの近似の、組に分けること以外の誤差（学び直しのboardの標本など）も入る。
- 複数sizeの木は、外部の解（GTO Wizard）のsizeの並びから作ったものである。それで測った数値は、この記録には書いていない（書いた当時の決まりによる。今の決まりは[書かないもの](../README.md#書かないもの)）。結論だけを書く。

## fileと再現

置き場所は`E:\solvers-data\p2-verify\e-tree\`（local-only）である。

- 入力：[`scripts/make_inputs.py`](scripts/make_inputs.py)が、前の作業の入力（`E:\solvers-data\hind\runs\abs2\p5\`）と、11-21のSRPの入力（`E:\solvers-data\p2-verify\n4\stage-c\input-raise\`）から作る。
- 手元の試し：`check\`（HU Postflop solverの木）、`time\`（計時と、Preflop solverの木の書き出し）。
- 正解作りと学び直し：[`scripts/run_local.sh`](scripts/run_local.sh)が`results\`に書く（記録は`results\run.log`、最初の走りで記憶が足りずに落ちた分は`results\run-1.log`）。
- 採点：[`scripts/evaluate.py`](scripts/evaluate.py)が`eval\<卓>\`に書く（KPI、条件の木との対、sizeの差、手のまとめ方の誤差、suited connectorの値の差とその内訳）。11-21のSRPの直接solveの正解は、記録の正解のSRPのlineを置き換える。

```sh
python scripts/make_inputs.py
solvers tree E:/solvers-data/p2-verify/e-tree/p1-K1/configs/L06-raise.toml --node all --format json > L06.json
python scripts/check_menus.py L06.json
python scripts/compare_menus.py L06.json DUMP.txt   # DUMP: l1_leaf_diag --line LINE --dump strategy
bash scripts/run_local.sh p1 p2 && K=K6 bash scripts/run_local.sh p1 p2
python scripts/evaluate.py K1    # then K6
```
