# 実際の配り方での採点を、2人のflopの木まで延ばす

測る道具をそろえる方策（[計画](../plan.md#方策)）の、手元でできる部分である。solverの中の札の配り方は近似で、その誤差は、これまでPostflopのない木でしか測っていなかった（[Preflopの部分の誤差の測定](../../p2-method-2026-10/l0-real-check/README.md)）。ここでは、2人でflopへ行くleafのある木でも、解を実際の配り方で採点できるようにし、手元で解ける木で測る。

- 決めたこと：判断「検証の進め方」（6つの方策を本線にする）。この作業は、利用者の指示（2026-11-28）で始めた。[判断の記録](../decisions.md#判断の記録)にある。
- 製品の動きは変えない。足したのは、実験用の採点（`trunk_solve`のexampleの`--real-deals`）だけである。
- 手元の部分（HU Cash Preflop Symmetric 20bb Bench、6-max Cash Preflop Symmetric 20bb Bench）はcloudを使わない。製品の大きさの木（100bb）の採点はcloudで行った（判断「測る道具をそろえる方策の、cloudの部分」、上限$5、2026-11-29）。計画と結果は[cloudの部分](#cloudの部分100bb-cash)にある。

## 何を測るか

solverのmodelは、札の配り方を2点で近似している。

- ある席から見たとき、他の席の手は、その席の手と重ならないことだけを守って、互いに独立に配られる（相手同士の札の重なりを見ない）。
- foldした席の札は、山に残っているものとして扱う。boardにも、残った相手の手にも、その札が出うる。

実際のpokerでは、6人の手とboardは、どれも重ならない。foldした席が弱い手を捨てていれば、残った札は強い札に寄る。この違いが、席の値とPreflopの戦略をどれだけ動かすかを測る。

## 測り方

評価のboardを1枚ずつ取り、そのboardの上で、hole cardを実際の配り方（どの席の手も重ならない）で何度も配る。配った手ごとに、Preflopの木を確率どおりにたどり、終わりの値を足す。

- 2人でflopへ行くleafでは、保存したPostflopの平均戦略を、配られた2つの手でそのままたどる。手の組は、modelと同じ決め方（そのboardと、両者のrange）で決める。
- 組は見えている札だけで決まる（見えている札だけで組を決める決まり）ので、この戦略は、実際のgameでそのまま打てる戦略である。前の決め方（`board`）の解は、この測り方に合わない。
- modelの値は、同じboardの上で出す。boardごとに対にして差を取り、誤差（SE）はboardの間のばらつきから出す。同じboardの上の配りは、互いに独立でないからである。
- Postflopの戦略は、保存したもので固定する。応じ方を変えるのは、Preflopだけである。

配り方は、3通りを比べる。値は、boardが手と重なった配りを数えず、重ならない確率で割って出す（重みを付けた平均）。realは、boardが全員の手を避けた配りだけをたどる（6人の卓では配りの約25%）。looseは、boardごとの初めの何回かの配りで出す。

| 名前 | boardが避ける札 | 意味 |
|---|---|---|
| model | （計算で出す。配らない） | solverが見ている値 |
| loose | potに残っている席の手だけ | hole cardは実際の配り方、boardはfoldした席の札を使ってよい |
| real | 全員の手 | 入力のgameそのもの |

- real − loose：foldした席の札が、boardに出なくなる分。
- loose − model：hole card同士の重なりの分。2人で終わる所では、foldした席の札の分だけである。3人以上で終わる所では、相手同士の手の重なりも入る。
- 2つを足すと、real − model（modelの値の誤差）になる。

値は、終わり方で分けて出す。初めは下の5つだった。2026-12-10から、3人以上の2つを、残った席が3席か4席以上かで分けて、7つで出す（`three_player_all_in`、`four_or_more_all_in`、`three_player_flop`、`four_or_more_flop`。modelは、3席が残る所と4席以上が残る所の値を、別の表で出す。判断「3人以上のflopに残った値の差の扱い」）。それより前の結果のfileは、5つのままである。

| 終わり方 | 中身 |
|---|---|
| uncontested | 1人を残して全員がfoldした |
| two_player_flop | 2人でflopへ行き、Postflopの戦略がある（2人のflopのleaf） |
| two_player_showdown | 2人がPreflopでall-inした（またはflop以降にbetがない規則の2人） |
| multiway_all_in | 3人以上がPreflopでall-inした |
| multiway_flop | 3人以上でflopへ行った（誰もbetしない値で終える。3人以上のflopをcheckdownで終える決まり） |

戦略への効き方は、Preflopの応じ方を1席だけ変えたときの得（gain）で見る。

- modelの最善の応じ方（class単位）を、実際の配り方で採点する。boardを偶数番と奇数番に分け、片方で決めた応じ方を、もう片方のboardで採点する。
- 実際の配り方に合わせて決めた応じ方（fitted）も採点する。別のboardと別の配りで決め、評価のboardで採点するので、得は「実際のgameでのNashConv（Preflopのclass単位）」の下限になる。偶然の差を拾わないよう、差がSEの1・2・3倍を超えた所だけ変える版（gated-z1・z2・z3）も出す。

実装は`crates/mw-preflop/src/trunk/l1/real.rs`（`evaluate_real`、`fit_real_responses`）にある。chip EVのgameだけを扱う。

## 機械的な確かめ

単体test（`trunk::l1::real`）で確かめた。

- 配った2つの手で平均戦略をたどった値を、手の組すべてについてmodelの重みで足すと、modelのleafの値（`pass`）に一致する。2人と3人の木、固定の組と製品の組（相手のrangeへの勝率の段つき）で確かめた。
- boardごとに出したmodelの値の和は、評価器（`l1::evaluate`、補正なし）の席の値に一致する。
- 2人の木では、modelの配り方は実際と同じである。leafと「全員fold」の値は、realとmodelがSEの4倍以内で合う。カードで決まる終わり方では、looseはrealとbit単位で同じになる。
- 応じ方を決める計算（fit）が読む配りは、採点と同じである。同じboardと同じseedで、席の値と得が一致する。
- leafのない3人の木で、今までの採点（`l0::evaluate_real`、配りごとにboardを引く）とSEの4倍以内で合う。foldした席の札でboardが大きく変わる例（foldした席がAA）を使い、realとlooseが分かれることも確かめた。
- わざと壊して落ちることを、1回ずつ確かめた。(a) 組を決めるときの相手のrangeを自分のrangeに替えると、1つ目のtestが落ちる。(b) realの重みをlooseの重みに替えると、最後のtestが落ちる。(c)「全員fold」のrealの重みを外すと、2人の木のtestが落ちる。

## 木

どちらも公開のbenchmarkで、正解は使わない。

| 名前 | 木 | 使い道 |
|---|---|---|
| HU Cash Preflop Symmetric 20bb Bench | 2人、20bb、Postflopあり（`examples/bench/hu_20bb_postflop.toml`） | 道具の確かめ。2人ではmodelの配り方が実際と同じなので、差は0になるはずである |
| 6-max Cash Preflop Symmetric 20bb Bench | 6人、20bb、Postflopあり（`examples/bench/6max_20bb.toml`）。2人のflopのleafが186、cold callと3人以上のflopがある | 測定。前の測定（20bb・Postflopなしの6人）と同じ深さである |

- 解き方：PreflopとPostflopを一緒に解く。推奨の手のまとめ方、同梱のflopの組、leafごとの組は無し、4人以上のall-inの標本は製品と同じ（256、下限16）。seedは1。
- HU Cash Preflop Symmetric 20bb Benchは2,000 iteration、6-max Cash Preflop Symmetric 20bb Benchは手元で解ける回数にする（下の結果に書く）。
- 採点：評価のboardは4,096枚（層別）。配りは、boardごとに決めた数。応じ方を決めるboardと配りは、別のseedで引く。
- 採点の計算は、6-max Cash Preflop Symmetric 20bb Benchの試し（64 board）で時間を測った後に、1回直した。はじめは、boardと重なった配りも木をたどっていた。realに効かない計算が約75%あったので、重なった配りはlooseに使う分だけたどる形にした。値の定義と、先に決めた読み方は変えていない。試しの数値は、結果に使わない。
- commandは`scripts/run_local.sh`にある。

## 先に決めた読み方

HU Cash Preflop Symmetric 20bb Benchと6-max Cash Preflop Symmetric 20bb Benchを採点する前に決めた。値はbb/100（100 handあたりのbb）で読む。

1. 道具の確かめ（HU Cash Preflop Symmetric 20bb Bench）。どの席、どの終わり方でも、real − modelがSEの3倍以内なら、道具は合っていると読む。外れたら、6-max Cash Preflop Symmetric 20bb Benchは測らずに原因を調べる。
2. 値の誤差の大きさ（6-max Cash Preflop Symmetric 20bb Bench）。席ごとのreal − modelを、今までに分かっている大きさと比べる。
   - どの席も0.3 bb/100未満なら「小さい」。seedの差（約0.05 bb/100）よりは大きくても、解のNashConv（約2 bb/100）よりずっと小さい。
   - どれかの席が1 bb/100以上なら「大きい」。前の測定（Postflopなしの木でBBが2.6〜2.9 bb/100）と同じ桁である。
   - その間は「中くらい」。
3. 戦略への効き方（6-max Cash Preflop Symmetric 20bb Bench）。値がずれても、戦略が同じなら害は小さい。得で読む。
   - fitted（gatedを含む。いちばん大きいもの）の得の和が、modelの中のNashConv（片方のboardで決めて、もう片方で測った値）より1 bb/100以上大きければ、「modelのNashConvは、実際のgameでの付け込まれやすさを、目に見えて小さく見ている」と読む。札の配り方を補正する方策を設計する理由になる。
   - 差が0.3 bb/100未満なら、「この木では、配り方の近似は戦略の主な誤差ではない」と読む。札の配り方を補正する方策は急がない。
   - その間は、どちらとも言わない。
   - modelの最善の応じ方を実際の配り方で採点した得が、modelの中の得の半分より小さければ、「modelが見ている得の半分以上は、実際には無い」と読む。
4. どの部分が大きいか（6-max Cash Preflop Symmetric 20bb Bench）。real − loose（boardの分）とloose − model（hole cardの分）を、終わり方ごとに見る。大きい方が、直すときの相手である。boardの分は、boardを引くときにfoldした席の札を除けば済む。hole cardの分は、rangeの持ち方を変える必要があり、重い。

読むときの注意を、先に書いておく。

- 6-max Cash Preflop Symmetric 20bb Benchは20bbで、cold callと3人以上のflopがある。6-max Cash Preflop Symmetric 100bb Product（cold callはBBだけ）とは、foldする席の数と、flopへ行く割合が違う。前者の数値を、後者の数値として読まない。
- 6-max Cash Preflop Symmetric 20bb Benchを手元で解ける回数は少ない。解が粗いと、得は配り方と関係なく大きくなる。得は、modelの中の得との差で読む。値の誤差は、解の粗さにあまり依らない。
- fittedの得は下限である。実際のNashConvは、これより大きいことがある。Postflopの応じ方は変えていない。

## 結果

値はbb/100で、± の後ろはSE（boardの間のばらつきから出した標準誤差）である。表の元は`results/`にある。

### 解いたもの

| 木 | iteration | 時間（12 thread） | modelの中のNashConv（席の和） | 片方のboardで決めて、もう片方で測った値 |
|---|---|---|---|---|
| HU Cash Preflop Symmetric 20bb Bench | 2,000 | 8分 | 1.37 | 1.03 |
| 6-max Cash Preflop Symmetric 20bb Bench | 1,000 | 104分 | 0.56 | 0.37 |

- HU Cash Preflop Symmetric 20bb BenchのNashConvは、11-27の記録（`public`、seed 1）と同じ値になった。
- 6-max Cash Preflop Symmetric 20bb Benchの戦略の記憶は約2.1 GB（Postflopのslotが約1.3億）で、手元に収まった。1 iterationは約5秒だった。

### 読み方1：道具の確かめ

HU Cash Preflop Symmetric 20bb Benchで、4,096 board、boardごとに8,192回の配り（boardが全員の手を避けたのは66%）。

| 席 | real − model（全体） | 全員fold | 2人のflop | 2人のall-in |
|---|---|---|---|---|
| BTN | +0.13 ± 0.16 | −0.01 ± 0.01 | −0.05 ± 0.07 | +0.18 ± 0.15 |
| BB | −0.13 ± 0.16 | +0.01 ± 0.01 | +0.05 ± 0.07 | −0.18 ± 0.15 |

- どれもSEの3倍以内である。道具は合っていると読む。
- modelの値は、評価器の値（BTN +6.23）と丸めの範囲（1e-15）で一致した。6-max Cash Preflop Symmetric 20bb Benchでも同じである。
- 得も合う。modelの中の得（もう片方のboardで測った値）は0.51、同じ応じ方を実際の配り方で採点すると0.63 ± 0.19である。
- fittedの得は、絞らないもので0.22 ± 0.20、gated-z1で0.36 ± 0.11、z2で0.21 ± 0.05、z3で0.14 ± 0.03だった。2人の木では、modelの中の得（0.51）がそのまま実際の得である。fittedは、その3〜7割しか拾えていない。下限としては正しいが、ゆるい。

### 読み方2：値の誤差

6-max Cash Preflop Symmetric 20bb Benchで、4,096 board、boardごとに8,192回の配り。boardが全員の手を避けたのは25.3%で、realはboardごとに約2,075回の配りから出した。looseは、boardごとに初めの1,024回から出した。

| 席 | modelの値 | real − model | real − loose（boardの分） | loose − model（hole cardの分） |
|---|---|---|---|---|
| BTN | +20.06 | −0.75 ± 0.14 | +0.42 ± 0.25 | −1.17 ± 0.25 |
| SB | −19.00 | −1.06 ± 0.18 | +0.28 ± 0.31 | −1.34 ± 0.31 |
| BB | −35.50 | −2.67 ± 0.21 | −1.03 ± 0.34 | −1.64 ± 0.34 |
| UTG | +11.26 | −0.22 ± 0.10 | +0.06 ± 0.18 | −0.28 ± 0.17 |
| HJ | +13.04 | −0.31 ± 0.11 | +0.05 ± 0.20 | −0.36 ± 0.19 |
| CO | +15.73 | −0.57 ± 0.13 | +0.19 ± 0.22 | −0.76 ± 0.22 |
| 和 | +5.59 | −5.59 | −0.03 | −5.55 |

- **「大きい」に当たる。** BBが−2.67 ± 0.21、SBが−1.06 ± 0.18で、1 bb/100以上である。
- modelは、どの席の値も高く見ている。実際のgameでは6席の値の和は0だが、modelの和は+5.59である。realの和は、計算の上でも0になった（確かめ）。
- 前の測定（20bb、Postflopなし、よく収束した解）は、BBが−2.86、和が−4.7だった。向きも桁も同じである。

### 読み方4：誤差の内訳

6-max Cash Preflop Symmetric 20bb Benchのreal − modelを、終わり方で分けた。

| 席 | 全員fold | 2人のflop | 2人のall-in | 3人以上のall-in | 3人以上のflop |
|---|---|---|---|---|---|
| BTN | −0.49 ± 0.03 | −0.01 ± 0.03 | −0.20 ± 0.13 | −0.01 ± 0.03 | −0.03 ± 0.02 |
| SB | −0.46 ± 0.03 | −0.17 ± 0.07 | −0.39 ± 0.16 | +0.00 ± 0.03 | −0.05 ± 0.05 |
| BB | −1.43 ± 0.03 | −0.90 ± 0.10 | +0.06 ± 0.15 | −0.05 ± 0.03 | −0.35 ± 0.07 |
| UTG | −0.22 ± 0.02 | +0.03 ± 0.04 | +0.05 ± 0.09 | −0.05 ± 0.01 | −0.03 ± 0.02 |
| HJ | −0.31 ± 0.02 | +0.05 ± 0.03 | −0.03 ± 0.10 | −0.01 ± 0.02 | −0.01 ± 0.02 |
| CO | −0.40 ± 0.02 | +0.01 ± 0.04 | −0.15 ± 0.11 | −0.02 ± 0.02 | −0.01 ± 0.02 |
| 和 | −3.31 | −1.00 | −0.66 | −0.14 | −0.47 |

- **大きいのは、hole cardの分である。** 席の値では、hole cardの分はどの席も負で、和が−5.55である。boardの分の和は、ほぼ0である。
- いちばん大きいのは「全員fold」で、和の約6割を占める。ここにはboardが関わらないので、全部がhole cardの分である。foldした席は弱い手を捨てているので、残りの席には強い札が残りやすい。modelはこれを見ないので、後ろの席がfoldする割合を高く見る。BBがそのまま勝つ回数と、前の席のraiseが通る回数が、実際より多く出る。
- 2人のflopでは、BBだけがはっきり負である（−0.90 ± 0.10）。内訳は、boardの分が−0.53 ± 0.17、hole cardの分が−0.37 ± 0.17である。
- 3人以上のflopでも、BBが負である（−0.35 ± 0.07）。
- boardの分は、席の間の移し替えになる。SEの3倍に届くのは、BB（−1.03 ± 0.34）だけである。
- 2人のall-inは、SEが0.09〜0.16と大きく、はっきりしない。

### 読み方3：戦略への効き方

6-max Cash Preflop Symmetric 20bb BenchのPreflopの応じ方を1席だけ変えたときの得である。

| 席 | modelの最善の応じ方を、実際の配り方で採点 | fitted（絞らない） | gated-z1 | gated-z2 | gated-z3 |
|---|---|---|---|---|---|
| BTN | +0.05 ± 0.04 | −0.63 ± 0.08 | −0.07 ± 0.05 | +0.02 ± 0.02 | +0.01 ± 0.00 |
| SB | −0.06 ± 0.06 | −0.64 ± 0.13 | +0.21 ± 0.09 | +0.18 ± 0.05 | +0.06 ± 0.02 |
| BB | −0.34 ± 0.10 | −2.05 ± 0.15 | −0.17 ± 0.08 | +0.09 ± 0.04 | +0.02 ± 0.01 |
| UTG | −0.05 ± 0.04 | −0.44 ± 0.05 | −0.10 ± 0.02 | −0.01 ± 0.01 | +0.00 ± 0.00 |
| HJ | −0.05 ± 0.03 | −0.49 ± 0.06 | −0.03 ± 0.04 | −0.01 ± 0.02 | −0.01 ± 0.01 |
| CO | −0.04 ± 0.03 | −0.50 ± 0.08 | −0.06 ± 0.04 | +0.05 ± 0.02 | +0.00 ± 0.00 |
| 和 | −0.50 ± 0.14 | −4.74 ± 0.29 | −0.21 ± 0.16 | +0.32 ± 0.08 | +0.08 ± 0.03 |

- modelの中のNashConv（片方のboardで決めて、もう片方で測った値）は、学習の終わりの評価で0.37、この採点の評価で0.01である。前者は評価の補正（control variate）を使い、後者は使わない。
- **modelの最善の応じ方は、実際の配り方では損になる（−0.50 ± 0.14）。** 「modelが見ている得の半分以上は、実際には無い」に当たる。この解の収束の程度では、modelの中に残っている得は、配り方の誤差より小さい。
- fittedでいちばん大きいのは、gated-z2の+0.32 ± 0.08である。modelのNashConvとの差は、0.37と比べると−0.05、0.01と比べると+0.31になる。
- **「1 bb/100以上大きい」には当たらない。「0.3未満」かどうかは、modelのNashConvの測り方で分かれる。どちらとも言わない。**
- fittedは下限である。HU Cash Preflop Symmetric 20bb Benchでは、真の得の3〜7割しか拾えなかった。6-max Cash Preflop Symmetric 20bb Benchでは、応じ方を決める配りが足りない。決めたときの見かけの得は、絞らないもので8.4、gated-z2で1.6あったが、採点すると−4.74と+0.32になった。配りを増やせば、下限は上がりうる。

### 読んだ結果

1. 道具は合っている。
2. modelの値の誤差は大きい。BBで−2.7 bb/100、6席の和で5.6 bb/100である。
3. 戦略への効き方は、どちらとも言えない。実際のgameで付け込める量の下限は0.32 ± 0.08 bb/100で、modelのNashConv（0.4前後）と同じくらいである。1 bb/100を超える証拠は無い。ただし下限はゆるい。
4. 大きいのはhole cardの分で、中心は「全員fold」の回数の見積りである。直すには、rangeの持ち方を変える必要がある。boardからfoldした席の札を除くだけでは、BBの約1 bb/100しか直らない。

札の配り方を補正する方策を設計する理由になる基準（読み方3の1つ目）は、満たさなかった。席の値を表示や比較に使うときは、BBで約3 bb/100の誤差があることに注意が要る。

### 限界

- 6-max Cash Preflop Symmetric 20bb Benchは20bbで、cold callと3人以上のflopがある。6-max Cash Preflop Symmetric 100bb Product（cold callはBBだけ）の数値ではない。
- 学習のseedは1つ、1,000 iterationである。評価のboardのseedも1つである。
- 応じ方を変えたのは、Preflopのclass単位だけである。Postflopの戦略は固定した。
- fittedの下限は、配りが足りずゆるい。
- 2人のall-inは1回のpotが大きく、SEが0.1〜0.2残った。looseはboardごとの配りが少なく、SEが0.2〜0.3ある。
- 4人以上のall-inのmodelの値は、標本（2,048）で出している。

## cloudの部分（100bb cash）

6-max Cash Preflop Symmetric 100bb Productの採点は、手元ではできない。学習が約24 GBを使うからである。利用者の承認（2026-11-29、判断「測る道具をそろえる方策の、cloudの部分」）を受けて行う。seedは1つ、額の上限は$5である。
この節の「動かすもの」「先に決めた読み方」「費用と止め方」は、起動の前に書いた。

### 動かすもの

- 木：6-max Cash Preflop Symmetric 100bb Product。6人、100bb、cash（rakeあり）の製品の木を書き出したものである。Preflopの判断が913、終わりが1,139、2人のflopのleafが115、Postflopの判断が32,090ある（学習の中で3人のflopを解く形の記録）。6-max Cash Preflop Symmetric 20bb BenchよりPreflopは小さく、leafの中は約4倍大きい。
- 解き方：6-max Cash Preflop Symmetric 20bb Benchと同じにする。PreflopとPostflopを一緒に解く。推奨の手のまとめ方、同梱のflopの組、leafごとの組は無し、4人以上のall-inの標本は256（下限16）、学習のboardは32枚。
- 回数とseed：2,000 iteration、seedは0。学習の中で3人のflopを解く形で6-max Cash Preflop Symmetric 100bb Productを解いたときと同じseedで、違いは組の決め方（今は見えている札だけで組を決める決まり）だけである。1,000と2,000 iterationで、4,096 boardの評価を出す。
- 製品の既定との違い：製品はleafごとの組を作るために2回解き、回数の上限も多い。ここは1回だけ解く。
- 採点：評価のboardは4,096枚、boardごとの配りは8,192（looseは1,024）。応じ方を決めるboardは2,048枚、配りは16,384にする。6-max Cash Preflop Symmetric 20bb Benchでは配りが足りなかったので、2倍にした。
- 採点の大きさは、時間で機械的に決める。学習の後に64 boardの試しで時間を測り、残り時間に入る最初の組を使う。組は順に（4,096、2,048、16,384）、（4,096、2,048、8,192）、（2,048、1,024、8,192）、（1,024、512、8,192）で、評価のboard、応じ方を決めるboard、その配りの数である。試しの数値は結果に使わない。
- はじめに、2 iterationの学習と小さい採点を通す。引数やfileの誤りを、長い学習の前に見つけるためである。
- jobは`scripts/job_k1_real.sh`にある。起動の前に、同じscriptを手元で2人の木（HU Cash Preflop Symmetric 20bb Bench、200 iteration）に通し、流れの確かめ、学習、試し、大きさの選び方、採点が最後まで動くことを確かめた。

### cloudの木の先に決めた読み方

6-max Cash Preflop Symmetric 20bb Benchの読み方2〜4と同じ物差しを使う。変える所だけを書く。

- 値の誤差の大きさ（読み方2）と、どの部分が大きいか（読み方4）は、6-max Cash Preflop Symmetric 20bb Benchと同じに読む。6-max Cash Preflop Symmetric 100bb Productはrakeがあるので、realの6席の和は0にならない。席ごとのreal − modelで読む。
- 6-max Cash Preflop Symmetric 20bb Benchと、席ごとのreal − modelの向きと大きさを並べる。
- 戦略への効き方（読み方3）は、次のように変える。
  - 実際のgameで付け込める量の下限には、fitted（gatedを含む）と「modelの最善の応じ方を実際の配り方で採点した得」のうち、いちばん大きいものを使う。結果を見てから選ぶので、少し大きめに出る。
  - modelのNashConvは、2つの測り方（学習の終わりの評価と、採点のときの評価）の両方を書く。「1 bb/100以上大きい」は、大きい方のNashConvと比べて成り立つときだけ言う。
  - 「差が0.3 bb/100未満なら、配り方の近似は戦略の主な誤差ではない」は、6-max Cash Preflop Symmetric 100bb Productでは言わない。HU Cash Preflop Symmetric 20bb Benchでは下限が真の得の3〜7割しか拾えず、6-max Cash Preflop Symmetric 20bb Benchでは配りが足りなかった。下限が小さいことは、付け込める量が小さいことを示さない。この木の答えは「大きい」か「示せない」のどちらかになる。
  - 2,000 iterationの6-max Cash Preflop Symmetric 100bb Productは、NashConvが数bb/100残る見込みである（学習の中で3人のflopを解く形の1,000 iterationで6.1）。得には収束の粗さが入るので、配り方の効き方は、modelの中の得との差でだけ読む。

### 費用と止め方

- 機械：`c7a.8xlarge`（32 core、64 GiB）のSpot、us-east-2c。起動前（2026-11-29）の価格は$0.541/時だった。us-east-2aは$0.656、2bは$0.652である。
- zoneを2cに限るのは、額の上限を守るためである。型を1つにするのは、6-max Cash Preflop Symmetric 100bb Productの時間の実績がこの型にしか無いためである。開発手順5.5節の「複数の型と全AZ」からは外れる（学習の中で3人のflopを解く形と同じ扱い）。
- 見込み（採点の時間は、6-max Cash Preflop Symmetric 20bb Benchの実績からの外挿で、推測である）：

| 作業 | 見込み |
|---|---|
| 準備、build、流れの確かめ | 約15分 |
| 学習（2,000 iteration、評価2回） | 約2.7時間。学習の中で3人のflopを解く形のoffは、1,000 iterationで74分だった |
| 試しと採点 | 約2時間（1〜3.3時間） |
| 合わせて | 約4.8時間、約$2.6（$2.1〜3.4）。diskとIP addressで約$0.1 |

- 止め方：機械は、jobの開始から470分で自分を消す。PC側のlauncherは、8時間で機械を消す。最大は8時間 × $0.541 = $4.33で、diskなどを足して約$4.4になる。価格が$0.60/時を超えたら、残り時間で$5を超えないかを計算し、超えるなら止める。
- Spotの機械が回収されたら、学習はS3の状態から続ける。採点は最初からやり直す。8時間の期限は延ばさない。期限までに採点が終わらなければ、そこで止めて報告する。
- cloudに置くもの：source、木（`K1.toml`）、EHS²の表、2人のshowdownの表と3人のshowdownの表、設定。外部の解のrange、頻度、EVは置かない。
- 終わったら、instance、volume、launch template、Spot requestが残っていないことを確かめる。S3には、解（profileと、Postflopの平均 約3.3 GB）と学習の状態（約7 GB）が残る。消すかどうかは伺う。
- 手元の部分を終えたときの見積り（6〜10時間、$3〜5）より短い。6-max Cash Preflop Symmetric 100bb ProductのPreflopの木が6-max Cash Preflop Symmetric 20bb Benchより小さいことを、学習の中で3人のflopを解く形の記録で確かめたためである。
- 6-max Cash Preflop Symmetric 100bb Productとsizeは外部の解に由来するので、木のfileはlocal-onlyのままにする。私たちのsolverの数値だけを記録に書く。
- 前の決め方で解いた6-max Cash Preflop Symmetric 100bb Productの解は、この採点に使えない（組が後の札に依るため）。

### cloudの木の結果（2026-11-29）

`c7a.8xlarge`（32 thread）のSpot 1台で、回収なしで終わった。値はbb/100で、表の元は`results/k1-s0.*`にある。

解いたもの：

| iteration | modelの中のNashConv（席の和） | 片方のboardで決めて、もう片方で測った値 |
|---|---|---|
| 1,000 | 5.55 | 5.06 |
| 2,000 | 4.10 | 3.60 |

- 学習は2時間36分で、最大の記憶は23.7 GiBだった。学習の中で3人のflopを解く形で、前の組の決め方で解いた6-max Cash Preflop Symmetric 100bb Productは、1,000 iterationで6.06だった（同じseed）。
- 採点の大きさは、先に決めた順のいちばん大きい組になった（評価4,096 board、応じ方を決める2,048 board × 16,384回の配り）。採点は1時間42分かかった。boardが全員の手を避けたのは25.3%で、realはboardごとに約2,075回の配りから出した。
- 採点のときのmodelの評価（補正なし）では、NashConvが4.30、片方のboardで決めてもう片方で測った値が2.59だった。

値の誤差の大きさ（読み方2）：

| 席 | modelの値 | real − model | real − loose（boardの分） | loose − model（hole cardの分） |
|---|---|---|---|---|
| BTN | +22.84 | −1.24 ± 0.26 | +0.09 ± 0.47 | −1.32 ± 0.45 |
| SB | −28.36 | −1.30 ± 0.24 | −0.30 ± 0.44 | −1.00 ± 0.42 |
| BB | −52.06 | −1.89 ± 0.24 | +0.33 ± 0.44 | −2.21 ± 0.43 |
| UTG | +9.88 | −0.33 ± 0.14 | −0.22 ± 0.25 | −0.10 ± 0.24 |
| HJ | +11.72 | −0.27 ± 0.16 | −0.14 ± 0.29 | −0.13 ± 0.28 |
| CO | +15.46 | −1.03 ± 0.20 | +0.24 ± 0.35 | −1.27 ± 0.34 |
| 和 | −20.52 | −6.05 | −0.01 | −6.04 |

- **「大きい」に当たる。** BBが−1.89 ± 0.24、SBが−1.30 ± 0.24、BTNが−1.24 ± 0.26、COが−1.03 ± 0.20で、4席が1 bb/100以上である。
- modelは、どの席の値も高く見ている。6席の和は、modelが−20.52、realが−26.57である（rakeがあるので0にならない）。modelは、和で6.05 bb/100高い。
- 差は、ほぼ全部がhole cardの分である（和で−6.04）。boardの分は、どの席でもSEの1倍以内で、見えなかった。

どの部分が大きいか（読み方4。real − modelを終わり方で分けた）：

| 席 | 全員fold | 2人のflop | 2人のall-in | 3人以上のall-in | 3人以上のflop |
|---|---|---|---|---|---|
| BTN | −0.94 ± 0.05 | −0.62 ± 0.15 | +0.34 ± 0.19 | −0.01 ± 0.01 | +0.00 ± 0.00 |
| SB | −0.71 ± 0.06 | −0.19 ± 0.13 | −0.42 ± 0.19 | +0.02 ± 0.01 | +0.00 ± 0.00 |
| BB | −1.32 ± 0.05 | −0.45 ± 0.16 | −0.10 ± 0.16 | −0.02 ± 0.01 | +0.00 ± 0.00 |
| UTG | −0.26 ± 0.03 | −0.09 ± 0.08 | +0.02 ± 0.10 | +0.01 ± 0.00 | −0.00 ± 0.00 |
| HJ | −0.28 ± 0.03 | −0.02 ± 0.08 | +0.03 ± 0.12 | +0.00 ± 0.01 | −0.00 ± 0.00 |
| CO | −0.61 ± 0.04 | −0.08 ± 0.10 | −0.33 ± 0.15 | −0.01 ± 0.01 | −0.00 ± 0.00 |
| 和 | −4.12 | −1.45 | −0.47 | −0.01 | −0.00 |

- いちばん大きいのは「全員fold」で、和の68%を占める。6-max Cash Preflop Symmetric 20bb Bench（約6割）と同じ形である。
- 2人のflopは、BTN（−0.62 ± 0.15）とBB（−0.45 ± 0.16）がはっきり負である。boardの分とhole cardの分に分けると、どちらもSEが0.27〜0.29あり、分けられなかった。
- 3人以上の終わり方は、ほぼ0である。6-max Cash Preflop Symmetric 100bb Productは、3人以上でflopやall-inに進む割合が小さい。

20bbの6-max Cash Preflop Symmetric 20bb Benchと並べる（real − model）：

| 席 | 6-max Cash Preflop Symmetric 100bb Product（rakeあり） | 6-max Cash Preflop Symmetric 20bb Bench |
|---|---|---|
| BTN | −1.24 ± 0.26 | −0.75 ± 0.14 |
| SB | −1.30 ± 0.24 | −1.06 ± 0.18 |
| BB | −1.89 ± 0.24 | −2.67 ± 0.21 |
| UTG | −0.33 ± 0.14 | −0.22 ± 0.10 |
| HJ | −0.27 ± 0.16 | −0.31 ± 0.11 |
| CO | −1.03 ± 0.20 | −0.57 ± 0.13 |
| 和 | −6.05 | −5.59 |

- 向きは6席とも同じで、和も同じ程度である。6-max Cash Preflop Symmetric 100bb Productでは、BTNとCOの差が6-max Cash Preflop Symmetric 20bb Benchより大きく、BBの差は小さい。

戦略への効き方（読み方3。Preflopの応じ方を1席だけ変えたときの得）：

| 席 | modelの中の得 | modelの最善の応じ方を、実際の配り方で採点 | fitted（絞らない） | gated-z1 | gated-z2 | gated-z3 |
|---|---|---|---|---|---|---|
| BTN | −0.10 | −0.20 ± 0.14 | −1.88 ± 0.22 | +0.18 ± 0.12 | +0.26 ± 0.05 | +0.13 ± 0.02 |
| SB | +0.14 | +0.11 ± 0.15 | −1.55 ± 0.25 | +0.10 ± 0.14 | +0.17 ± 0.06 | +0.03 ± 0.03 |
| BB | +0.80 | +0.18 ± 0.21 | −3.10 ± 0.28 | −0.25 ± 0.15 | +0.08 ± 0.07 | +0.05 ± 0.03 |
| UTG | +0.63 | +0.29 ± 0.17 | −0.63 ± 0.18 | +0.16 ± 0.09 | +0.02 ± 0.03 | +0.01 ± 0.01 |
| HJ | +0.54 | +0.18 ± 0.15 | −1.06 ± 0.19 | +0.03 ± 0.11 | +0.17 ± 0.04 | +0.08 ± 0.03 |
| CO | +0.59 | +0.31 ± 0.17 | −0.83 ± 0.22 | +0.38 ± 0.11 | +0.20 ± 0.04 | +0.10 ± 0.02 |
| 和 | +2.59 | +0.87 ± 0.58 | −9.04 ± 0.79 | +0.60 ± 0.36 | +0.90 ± 0.15 | +0.41 ± 0.07 |

- 「modelの中の得」は、採点のときの評価で、片方のboardで決めた応じ方を、もう片方のboardで測った値である。学習の終わりの評価（補正あり）では、和が3.60だった。
- modelの最善の応じ方を実際の配り方で採点すると、得は+0.87 ± 0.58だった。modelの中で見えている得（2.59）の約3分の1である。6-max Cash Preflop Symmetric 20bb Benchでは損（−0.50）になった。
- 先に決めた下限（fittedと、上の+0.87のうち、いちばん大きいもの）は、gated-z2の+0.90 ± 0.15である。
- **modelのNashConvの大きい方（3.60）と比べて、1 bb/100以上大きくはない。先に決めたとおり、6-max Cash Preflop Symmetric 100bb Productの答えは「示せない」である。** 実際のgameで付け込める量の下限（0.90）は、modelのNashConvより小さい。NashConvが4 bb/100前後残るこの解では、配り方の近似が戦略を悪くしている証拠は出なかった。
- 絞らないfittedは、決めたときの見かけの得が23.2あったが、採点すると−9.04 ± 0.79だった。gatedの見かけの得は14.2、4.6、1.5で、採点すると+0.60、+0.90、+0.41である。配りを6-max Cash Preflop Symmetric 20bb Benchの2倍にしても、絞らないfittedは使えなかった。

読んだ結果（6-max Cash Preflop Symmetric 100bb Product）：

1. modelの値の誤差は、製品の大きさの木でも大きい。BBで−1.9 bb/100、SB、BTN、COで−1.0〜−1.3 bb/100、6席の和で6.1 bb/100である。20bbの6-max Cash Preflop Symmetric 20bb Bench（和で5.6）と同じ程度だった。
2. 出どころも6-max Cash Preflop Symmetric 20bb Benchと同じである。hole cardの分がほぼ全部で、中心は「全員fold」の回数の見積り（和の約7割）である。boardの分は見えなかった。
3. 戦略への効き方は、示せない。実際のgameで付け込める量の下限は0.90 ± 0.15 bb/100で、modelのNashConv（2.6〜3.6）より小さい。
4. 札の配り方を補正する方策を設計する理由になる基準は、6-max Cash Preflop Symmetric 100bb Productでも満たさなかった。席の値を表示や比較に使うときは、blindと後ろの席で1〜2 bb/100の誤差があることに注意が要る。

限界（6-max Cash Preflop Symmetric 100bb Product）：

- seedは1つ、2,000 iterationである。製品の既定は2回解き、回数も多い。NashConvが4 bb/100残るので、配り方の効き方は、収束の粗さに隠れうる。
- 付け込める量の下限はゆるい（HU Cash Preflop Symmetric 20bb Benchでは、真の得の3〜7割しか拾えなかった）。小さいことは、付け込める量が小さいことを示さない。
- 応じ方を変えたのは、Preflopのclass単位だけである。
- looseはboardごとの配りが少なく、SEが0.25〜0.47ある。boardの分は、±0.5 bb/100より細かくは読めない。

時間と費用：

| 作業 | 時間 |
|---|---|
| 準備、build、流れの確かめ | 5分 |
| 学習（2,000 iteration、評価3回） | 2時間36分 |
| 試しと採点 | 2分と1時間42分 |
| 起動から削除まで | 4時間28分 |

- 費用は約$2.46である（PCの見積り。AWSの請求とは突き合わせていない）。機械が約$2.41（$0.5407/時、20時UTCから$0.5373/時）、diskとIP addressが約$0.05である。見込み（約$2.6）と上限（$5）の中だった。
- 後片付け：instance、volume、launch template、開いているSpot requestは、どれも0である（2026-11-29 6時28分に確かめた）。
- S3には、`p2v-k1-s0/`の下に、解（Postflopの平均3.31 GB、profile 12.7 MB）、学習の状態（6.66 GB）、記録が残っている。計 約10.0 GBで、月に約$0.23かかる。消すかどうかは伺う。手元には、記録と、profileを圧縮したもの（2.1 MB）を写した。

## fileと再現

| file | 中身 |
|---|---|
| `scripts/run_local.sh` | 学習（`solve`）と採点（`score`）のcommand |
| `scripts/table.py` | 結果のJSONから、bb/100の表を作る |
| `scripts/job_k1_real.sh` | cloudのjob（流れの確かめ、学習、試し、採点の大きさの選び方、採点） |
| `results/b6-s1.solve.json`、`results/b7-s1.solve.json`、`results/k1-s0.solve.json` | 学習の結果（NashConv、時間、設定） |
| `results/b6-s1.real.json`、`results/b7-s1.real.json`、`results/k1-s0.real.json` | 採点の結果（modelの評価、席と終わり方ごとの値、得、fitの要約） |
| `results/b6-s1.real.md`、`results/b7-s1.real.md`、`results/k1-s0.real.md` | 上から作った表 |

大きいfileは、`E:\solvers-data\p2-verify\real-deal\`にある（git管理外）。

| file | 大きさ | sha256 |
|---|---|---|
| `b6-s1.profile.json` | 0.2 MB | `653eb4766c2b0561263eafbfb410e7aa7e70efc4f454658b475907f8757325f7` |
| `b6-s1.postflop.bin` | 52 MB | `5cbf399166099d42aa1fc85367a42d7ba5504d036bcf37415bfd273b12e9dd43` |
| `b7-s1.profile.json` | 64 MB | `26c8af15991f455b17842e9d728b6c78dffb951db216d31c49317c36b6f2735c` |
| `b7-s1.postflop.bin` | 1.04 GB | `e6f0fce82f7823cdf50568c51183430048301f33a27fa19a57ec5a7a99321e85` |

学習の途中の状態（`b6-s1.state`、`b7-s1.state`。計2.4 GB）も同じ場所にある。続きを解くとき以外は要らない。

6-max Cash Preflop Symmetric 100bb Productの大きいfileは、S3の`p2v-k1-s0/outputs/K1/`にある（消すかどうかを伺っている）。手元の`E:\solvers-data\p2-verify\real-deal\cloud\k1-s0\`には、記録と、profileを圧縮したものがある。

| file | 大きさ | sha256 |
|---|---|---|
| `solve.profile.json` | 12.7 MB | `45fba34a7d797505431c59b3d86dae631520ccca0895f2e82c73a28a04fe8529` |
| `solve.postflop.bin` | 3.31 GB | `7d6fc390f67e366191eb4651b65965fb63440a8e7c5162c92e161e2b4599f6e9` |

```bash
export CARGO_TARGET_DIR=E:/solvers-data/p2-verify/target
cargo build --release -p mw-preflop --example trunk_solve
S=experiments/p2-verify-2026-11/real-deal-20261128/scripts
bash $S/run_local.sh solve b6-s1 examples/bench/hu_20bb_postflop.toml 2000
bash $S/run_local.sh score b6-s1 examples/bench/hu_20bb_postflop.toml 4096 8192 2048 8192
bash $S/run_local.sh solve b7-s1 examples/bench/6max_20bb.toml 1000
bash $S/run_local.sh score b7-s1 examples/bench/6max_20bb.toml 4096 8192 2048 8192 --real-loose-deals 1024
python $S/table.py E:/solvers-data/p2-verify/real-deal/b7-s1.real.json BTN,SB,BB,UTG,HJ,CO
```

- 計測に使ったcodeは、この記録と同じcommitのものである（親は`377e4d51`）。
- EHS²の表（`v2-f32-t32-r32`、`v2-f128-t128-r128`）と、2人のshowdownの表と3人のshowdownの表が要る。場所は`run_local.sh`の`EHS`と`TABLES`で替えられる。
- 採点は、boardごとに決まった乱数を使い、結果を決まった順に足す。threadの数で結果が変わらない作りだが、threadの数を替えた実行では確かめていない。
- 6-max Cash Preflop Symmetric 100bb Productのcloudの実行は、`experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh`に`scripts/job_k1_real.sh`を渡して起動した。送ったsourceは、起動のときのworktreeである（commit `ba052b51`の約3分後。写しは残していない）。この木のfileはlocal-onlyである。
