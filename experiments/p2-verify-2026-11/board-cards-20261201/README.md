# 札の配り方を補正する方策の続き：狭いrangeの形とboardの分を直し、製品の既定にする

- 日付：2026-12-01
- 決めたこと：判断「補正の続き（既定の向き、狭いrange、boardの分、S3に残ったもの）」（既定はon。狭いrangeは後の席のrangeとの両立を見る形。boardの分は、保存した解の上で測ってから解き直す。Postflopの木はcloudを使う前に伺う。S3は使う予定の無いものを消す）。[判断の記録](../decisions.md#判断の記録)にある。
- 段：手元だけで行った（$0）。
- 製品の動きと仕様を変えた。chip EVのtrunkは、foldした席の札（bunching）を既定でモデルに入れる（`[solver] bunching`。ICMでは使えない）。中身は、`fold_cards`、`disjoint_hands`、この段で足した`board_cards`の3つを合わせたものである。
- 状態：済み。狭いrangeで補正が解を悪くする原因（solverの形）を直した。boardの分も、2人のPreflop showdownでは直った。6-max Cash Preflop Symmetric 20bb Checkdownの値の誤差は、測定のゆれの中に入った。解き直すと、同じ木でも狭いrangeでも、解は前の解より付け込まれにくくなった。狭いrangeには、まだBBに約1 bb/100の誤差が残る。`disjoint_hands`も製品の既定に入れることは、利用者に聞かずに仮に決めた。

言葉は[用語](../glossary.md)、前の段は[残った相手同士の札の重なりを数える](../disjoint-hands-20261130/README.md)を参照してほしい。値はbb/100で、「modelの値 − 実際の配りの値」である。

## 直したもの

### 狭いrange（後の席のrangeとの両立を見る形）

前の段の形は、全部の手で始まる席を前提にしていた。foldした席の手を引くとき、その手が後の席のrangeと両立するか（後の席の手として、まだ配れるか）を見ていなかった。6席とも約2割の手で始める設定（以下、狭いrange）では、そのために補正がほとんど効かず、補正を入れて解いた解は悪くなった。

新しい形では、どこかの席のrangeが全部の手でないときに、線の確率を「配りの数の比」として数える。

- 山を2つ持つ。1つは、前の席が取った線（foldなど）で札が抜けた山。もう1つは、前の席のrangeだけで札が抜けた山である。
- foldした席の線の確率は、1つ目の山で数えたその線の数を、2つ目の山で数えたrangeの数で割ったものにする。heroの手の種類ごとにも、同じ比を取る。
- 手に残った席の手の重みにも、foldした席のrangeとどれだけ両立するか（2つ目の山での数の比）を掛ける。残った相手のrangeの数え直しも、この重みで行う。
- 全部の手で始まる設定では、2つの山の比が前の形と同じになるので、計算は前の形のままにした。6-max Cash Preflop Symmetric 20bb Checkdownの値は、前の段とbit単位で同じだった（保存した今のmodelの解、荒い解、`fold_cards`の解、`disjoint_hands`の解の4つで確かめた）。

### boardの分（`board_cards`）

foldした席の札は、boardにも出ない。今のmodelは、2人のshowdownの勝ち負けを、2人の手以外の48枚から5枚を引いた2人のshowdownの表で出すので、これを見ていない。

- 表を1つ足した。2人のshowdownの表の数え方と同じ全部のboardについて、勝ち負けの数を、boardにある札のrankごとに分けて数えたものである（`t2-ranks-v1.bin`、8.9 MB）。rankごとの和は、2人のshowdownの表の数の5倍になる（読み込むたびに確かめる）。作るのは1回だけで、14 threadで約2分だった。
- foldの後には、heroを決めない歩き（前の段のもの）が、rankごとに「その札がまだ山にある確率」を持っている。13 rankの平均に対する比から1を引いたもの（ε）を、terminalごとに持つ。
- 2人のshowdownの値に、rankごとに「εだけそのrankが出やすいとき、表の値がどれだけ動くか」を足す。1枚ずつの近似（1次）で、2人の手の札と、boardの2枚以上の組の重なりは見ない。
- 入れたのは、Preflopで2人が残るshowdown（Postflopをcheckdownする木と、all-in）だけである。3人以上のshowdownと、2人のflopのleafで配るflopのboardには入れていない。

### 試して、入れなかったもの

| 形 | 中身 | 結果 |
|---|---|---|
| 2枚の組ごとに持つ | 山で、札1枚ずつの確率に加えて、2枚の組の確率を持つ | 3〜4席の全部の数え上げでは2次まで正確だったが、狭いrangeの今のmodelの解では、席ごとの誤差の絶対値の和が1.88（入れない形は2.01）で差は読めず、残った席の数ごとの誤差は悪くなった（1人で2.20、2人で3.30。入れない形は1.22、2.41）。入れない |
| 2人の手を合わせる | 手に残った2人の手の札が重なる分を、上の組の確率で数え直す | 3人で残る所でSBが−2.95悪くなり、絶対値の和は3.35だった。入れない |
| heroの手の重み | heroの手の種類ごとに、配れる組の割合で重みを直す | 4席の全部の数え上げで、割合は手の種類によらずほぼ一定だった（0.668〜0.670）。効かないので入れない |

## 確かめ（unit test）

- 狭いrangeの3人の木（全部の数え上げ）で、modelと実際の配りの差は、全員foldが0.0139 → 0.0015、foldした席の値が0.0410 → 0.0026、2人のshowdownが0.1788 → 0.0215になった（`fold_cards_count_partial_ranges_as_deals`）。全部の手の木の値（`fold_cards_move_the_reach_towards_physical_deals`）は、前の段と同じである。
- 狭いrangeの4席の木で、3人がfoldする所（全部の数え上げ）では、差が0.118 → 0.013になった（`fold_cards_count_three_folds_of_partial_ranges`）。
- rankごとの表は、16枚のboardで1つずつ数えた値と一致し、保存・読み込みと壊れたfileの検出も確かめた（`trunk_board_ranks_spread_t2_over_the_board`）。全部のboardの表を作り、2人のshowdownの表との和と、rankの出やすさを少し動かしたときの全部のboardの数え上げと比べるtestも足した（`trunk_full_board_ranks`、releaseだけ。下の[結果](#計算の量)を参照）。

## 物差し

前の段と同じである。6-max Cash Preflop Symmetric 20bb Checkdown（`examples/bench/6max_20bb_checkdown.toml`）と、同じ木を6席とも約2割の手で始める設定（狭いrange。[config](../disjoint-hands-20261130/configs/b3-narrow.toml)）で、戦略を固定し、modelの値と、実際の配り（全員の手とboardが重ならない）で配った値を比べる。

- 保存した解は、前の段のものを使う。この木では、荒い解（今のmodelで20 iteration）、今のmodelで1,000 iteration解いた解、`fold_cards`で1,000解いた解、`disjoint_hands`で1,000解いた解。狭いrangeでは、全員が同じ確率で打つ戦略、今のmodelで1,000解いた解、`disjoint_hands`で1,000解いた解。
- 実際の配りの値は、前の段で測ったもの（今のmodel、`fold_cards`、`disjoint_hands`の解は4,194,304の配り、荒い解は16,777,216、狭いrangeの全員が同じ確率の戦略は1,048,576）をそのまま使う。新しいmodelでは、modelの値だけを出し直した。
- 表の「model」は今のmodel、「fold_cards」は`fold_cards`だけ、「disjoint_hands」はそれに`disjoint_hands`を足したもの、「board_cards」はさらに`board_cards`を足したもの（製品の既定と同じ）である。「（前の段）」は、前の段の形での値である。
- 誤差は、席ごとの値の差である。「絶対値の和」は6席の差の絶対値を足したもので、席の間の付け替えも見える。SEは実際の配りの値の標準誤差で、和の欄はSEの和（上限）である。

## 結果：保存した解の上

### 6-max Cash Preflop Symmetric 20bb Checkdown

| 解 | model | fold_cards | disjoint_hands | board_cards | SEの和 |
|---|---:|---:|---:|---:|---:|
| 荒い解 | 4.99 | 1.33 | 1.75 | 0.62 | 0.46 |
| 今のmodelの解 | 4.56 | 1.83 | 1.88 | 0.74 | 1.03 |
| `fold_cards`の解 | 4.30 | 1.60 | 1.67 | 0.79 | 0.99 |
| `disjoint_hands`の解 | 4.35 | 1.65 | 1.72 | 0.81 | 0.99 |

（6席の誤差の絶対値の和）

今のmodelの解の席ごとの誤差は、次のとおりである。

| model | BTN | SB | BB | UTG | HJ | CO |
|---|---:|---:|---:|---:|---:|---:|
| model | +0.35 | +1.37 | +2.57 | +0.05 | +0.18 | +0.04 |
| disjoint_hands | −0.34 | +0.08 | +0.81 | −0.16 | −0.12 | −0.37 |
| board_cards | −0.18 | +0.26 | +0.01 | −0.04 | +0.05 | −0.19 |
| SE | 0.18 | 0.24 | 0.25 | 0.10 | 0.12 | 0.14 |

- boardの分を入れると、4つの解のどれでも、絶対値の和がSEの和より小さくなった。前の段で残っていたBBの+0.81は+0.01に、BTNとCOの−0.34、−0.37は−0.18、−0.19になった。
- 2人で残る所の絶対値の和は、今のmodelの解で3.26（model）→ 1.77（disjoint_hands）→ 0.60（board_cards）、荒い解で2.56 → 1.49 → 0.47になった（SEの和は0.98、0.39）。1人と3人以上で残る所は、boardの分では動かない（作りのとおり）。

### 狭いrange

| 解 | model | fold_cards（前の段） | fold_cards | disjoint_hands | board_cards | SEの和 |
|---|---:|---:|---:|---:|---:|---:|
| 今のmodelの解 | 23.54 | 15.25 | 3.48 | 3.45 | 2.01 | 0.59 |
| `disjoint_hands`の解 | 25.02 | 13.79 | 3.42 | 3.34 | 1.51 | 0.60 |
| 全員が同じ確率 | 83.34 | 83.34 | 133.53 | 12.82 | 12.70 | 7.29 |

（6席の誤差の絶対値の和）

今のmodelの解の席ごとの誤差は、次のとおりである。

| model | BTN | SB | BB | UTG | HJ | CO |
|---|---:|---:|---:|---:|---:|---:|
| model | −2.22 | −3.83 | −11.19 | −1.98 | −2.15 | −2.17 |
| disjoint_hands（前の段） | −2.27 | −1.18 | −8.36 | −0.82 | −1.32 | −1.30 |
| disjoint_hands | +0.50 | −0.15 | −2.08 | +0.46 | +0.24 | +0.03 |
| board_cards | −0.11 | −0.21 | −1.10 | +0.28 | +0.20 | +0.09 |
| SE | 0.10 | 0.13 | 0.15 | 0.06 | 0.07 | 0.08 |

- 新しい形で、狭いrangeの誤差は、前の段の約4分の1になった。boardの分を入れると、さらに約4割減った。
- まだBBに−1.10（今のmodelの解）、−0.92（`disjoint_hands`の解）が残る。SEの約7倍である。残った席の数ごとに見ると、2人で残る所のBBが−1.28（今のmodelの解）、1人で残る所（全員fold）の和が1.22である。原因は分かっていない。boardの分の1次の近似の残り（狭いrangeではfoldした席の札がエース、キングなどに偏るので、rankごとの出やすさの動きが大きい）か、歩きの1枚ずつの近似の残りと見ている（推測）。
- 全員が同じ確率で打つ戦略では、`fold_cards`だけだと3人以上で残る所が悪くなる（4人で残る所の和が+40.96 → +53.99）。`disjoint_hands`と一緒なら12.82まで減る。製品の既定は3つを合わせて使うので、`fold_cards`だけの組み合わせは出ない。残る分は4〜6人で残る所にある（絶対値の和で4.27、5.53、2.42。SEの和は2.71、1.68、0.41）。foldの無い6人の所にも出るので、`disjoint_hands`の4人以上の標本の数え方の分を含む（推測）。この戦略は、解けた戦略より4人以上で残る所がずっと多い。

## 結果：解き直し

3つのmodeを合わせたmodel（製品の既定と同じ）で、狭いrangeと6-max Cash Preflop Symmetric 20bb Checkdownを1,000 iterationずつ解き直した（seedは前の段と同じ1）。採点は、前の段と同じく4,194,304の配りで行った。

### 狭いrangeの解き直した解

自分のmodelの中のNashConvは、0.02 bb/100である。

| model | BTN | SB | BB | UTG | HJ | CO | 絶対値の和 |
|---|---:|---:|---:|---:|---:|---:|---:|
| model | −3.99 | −5.82 | −9.74 | −2.63 | −2.95 | −3.28 | 28.41 |
| disjoint_hands | +0.12 | −0.80 | −0.45 | +0.03 | −0.41 | −0.15 | 1.96 |
| board_cards | −0.23 | −0.59 | −0.81 | +0.19 | −0.04 | +0.02 | 1.89 |
| SE | 0.13 | 0.16 | 0.18 | 0.07 | 0.09 | 0.10 | 0.73 |

付け込める量（実際の配りでの得、6席の和）：

| 解 | 自分のmodelの応じ方 | 実際の配りに合わせて決めた応じ方 |
|---|---:|---:|
| 今のmodelの解（前の段） | +2.21 ± 0.11 | +62.63 ± 0.66 |
| `disjoint_hands`の前の形の解（前の段） | +0.60 ± 0.10 | +97.20 ± 0.82 |
| 3つを合わせたmodelの解（この段） | +0.24 ± 0.14 | **+1.94 ± 0.46** |

- **狭いrangeで、補正を入れて解いた解が、悪くならず、大きく良くなった。** 実際の配りに合わせて決めた応じ方に付け込まれる量は、今のmodelの解の62.63から1.94になった。前の段で見つかった「補正が解を悪くする」は、solverの形の問題で、新しい形で直った。
- 狭いrangeでは、実際の配りに合わせて決めた応じ方は、配りが足りて読める（全部の手の6-max Cash Preflop Symmetric 20bb Checkdownでは、どの解でも約−9の損になり、読めない）。1.94 ± 0.46は、class単位の応じ方で測った下限である。
- modelの値の誤差は、席ごとの絶対値の和で1.89（SEの和0.73）である。BBの−0.81 ± 0.18と、SBの−0.59 ± 0.16が残る。

### 6-max Cash Preflop Symmetric 20bb Checkdownの解き直した解

自分のmodelの中のNashConvは、0.01 bb/100である。

| model | BTN | SB | BB | UTG | HJ | CO | 絶対値の和 |
|---|---:|---:|---:|---:|---:|---:|---:|
| model | +0.36 | +1.21 | +2.55 | +0.05 | +0.20 | −0.07 | 4.44 |
| disjoint_hands | −0.26 | +0.02 | +0.84 | −0.16 | −0.09 | −0.44 | 1.81 |
| board_cards | −0.10 | +0.30 | −0.04 | −0.05 | +0.06 | −0.27 | 0.83 |
| SE | 0.17 | 0.22 | 0.23 | 0.10 | 0.12 | 0.14 | 0.97 |

- 解き直した解でも、modelの値の誤差は、SEの和の中に入った。2人で残る所の絶対値の和は、3.30（model）→ 1.83（disjoint_hands）→ 0.59（board_cards）である（SEの和0.92）。
- 前の段の`disjoint_hands`で解いた解を、3つを合わせたmodelで見るとNashConvは0.58、解き直した解を`disjoint_hands`のmodelで見ると0.68である。boardの分は、modelの中では、解をこの程度動かす。

付け込める量（3つを合わせたmodelで最善の応じ方を作り、実際の配りで得を測った。6席の和、bb/100）：

| 解 | 3つを合わせたmodelの応じ方 | 参考：前の段の`fold_cards`の応じ方 |
|---|---:|---:|
| 今のmodelの解 | +1.25 ± 0.17 | +0.50 ± 0.15 |
| `disjoint_hands`の解 | +1.00 ± 0.16 | +0.25 ± 0.11 |
| 3つを合わせたmodelの解（この段） | −0.15 ± 0.10 | |

- **boardの分を入れて解くと、解が良くなった。** 今のmodelと`disjoint_hands`の解は、boardの分まで見る相手に、実際の配りでそれぞれ1.25、1.00付け込まれる（SEの7倍と6倍）。3つを合わせたmodelの解に対しては、付け込めなかった。全部の手で始まる木で、`disjoint_hands`までの解との差が示せたのは、これが初めてである。ただし、3つを合わせたmodelの解に対する応じ方は、その解自身と同じmodelで作ったものだけで、別のmodelの応じ方では測っていない。
- 実際の配りに合わせて決めた応じ方（fitted）は、前の段と同じく配りが足りず、3つを合わせたmodelの解でも−9.55 ± 0.29の損になった。ここでは読まない。

先頭で参加する頻度（%）と、行動の分布の距離（その席が1 handで出会う判断のうち、変わった割合）は、次のとおりである。

| 席 | 今のmodelの解 | `disjoint_hands`の解 | 3つを合わせたmodelの解 | 距離 `disjoint_hands`の解→3つを合わせたmodelの解 |
|---|---:|---:|---:|---:|
| UTG | 12.52 | 12.28 | 12.59 | 0.7% |
| HJ | 14.97 | 14.45 | 14.72 | 0.7% |
| CO | 18.13 | 17.28 | 17.44 | 1.3% |
| BTN | 26.47 | 24.91 | 25.03 | 2.2% |
| SB | 51.97 | 51.41 | 51.46 | 4.9% |
| BB | | | | 2.7% |

- boardの分は、SBとBBの戦略をいちばん動かす。2人で残る所の多くがblind同士なので、作りに合う。`disjoint_hands`の解から3つを合わせたmodelの解までの距離は、前の段の`fold_cards`の解から`disjoint_hands`の解まで（BTN 1.1%、SB 0.5%）より大きい。
- seedのゆれは測っていないので、距離とゆれの比べはできない。付け込める量の差は、上の表のとおり、実際の配りで示せた。

## 計算の量

6-max Cash Preflop Symmetric 20bb Checkdownで、`disjoint_hands`と3つを合わせたmodelを、100 iterationずつ交互に2回解いた（14 thread）。この間、ほかのprocessが約3 coreを使い続けていたので、機械は静かではなかった。交互にしたので、その負荷は両方にほぼ同じだけ掛かっている。評価を除いた100 iterationの時間（秒）は、次のとおりである。

| 回 | `disjoint_hands` | 3つを合わせたmodel | うち2人のshowdownの表の部分（`disjoint_hands` → 3つ） |
|---|---:|---:|---:|
| 1回目 | 371.7 | 341.5 | 7.1 → 11.5 |
| 2回目 | 406.0 | 410.8 | 11.8 → 15.6 |

- boardの分の時間は、ゆれ（回ごとに約1割）より小さい。増えるのは2人のshowdownを足す所（2人のshowdownの表の部分）だけで、100 iterationで約4秒、全体の約1%である。前の段の静かな機械の値（今のmodel 1.224、`fold_cards` 2.146、`disjoint_hands` 2.272秒/iteration）に足すと、3つを合わせたmodelは今のmodelの約1.9倍になる（推測。足し算による）。
- 保存した今のmodelの解を1,024の配りで評価した時間は、77.4 → 78.8秒（+1.8%）だった。
- 1,000 iterationの解き直しの時間（通常のrangeの解 3,538秒、狭いrangeの解 1,268秒）は、上の負荷が強く掛かった時間帯なので、前の段（通常のrangeの`disjoint_hands`の解 2,416秒、狭いrangeの`disjoint_hands`の解 783秒）とは比べない。boardの分と関係の無いregretの更新も、通常のrangeの解では12.6 → 75.5秒と約6倍になっていた。
- rankごとの表は、作るのが1回だけで約2分、fileが8.9 MBである。`validate --resources`の見積りでは、表はmemoryで約22 MBと数えた（2人のshowdownの表の数と、modelが持つ係数）。6-max Cash Preflop Symmetric 100bb Productの大きさの木（約24 GiB）の0.1%ほどである（式による見積りで、測ってはいない）。
- releaseの`trunk_full_board_ranks`は、全部のboardの表を作り（14 threadで132秒、payload 8,911,032 bytes、BLAKE3 `1b05c474…`）、2人のshowdownの表との和が合うことを確かめた。rankの出やすさをエース −3%、クイーン −2%、7 +2%、2 +1%動かし、3つの手の組（AKs対QQ、72o対32o、A7o対KQs）で全部のboardを数え上げると、勝ち負けの割合は0.0026〜0.0448動き、1次の近似が外した分はその0.1〜3.2%だった（testの基準は5%未満）。

## 製品に入れたもの

- 設定：`[solver] bunching`（bool）。省略時はchip EVで`true`、ICMで`false`である。実効configには、決まった値を書く。ICMで`true`と書くと、`NLH003`のerrorになる（ICMでは、foldした席の賞金の値を、その席の札で条件付けない近似を使っているので、この補正と合わない）。
- `true`のとき、trunkのmodelは`fold_cards`、`disjoint_hands`、`board_cards`の3つを使う。読む表は、2人のshowdownの表、手が重ならない配りの3人のshowdownの表（`t3-disjoint-v1-n4096-seed0.bin`）、rankごとの表（`t2-ranks-v1.bin`）で、無ければcacheに作る。
- checkpointとsolutionの`t3_hash`は、手が重ならない配りの3人のshowdownの表のものになる。flopの近似の学習の状態のidentityには、3つの表と3つのmodeが入る。`.mwsol`のalgorithm fingerprintには、`bunching`のときだけ印を足した（offの解のfingerprintは前と同じ）。
- この変更の前に解いたchip EVのcheckpointは、表のidentityが合わないので、resumeも再評価も明示errorで止まる（現行configから解き直す）。ICMのcheckpointは、前と同じ表を使うので、そのまま使える。
- memoryの見積り（`validate --resources`の`tableBytes`）に、rankごとの表と、補正の係数（terminalごと、nodeごと）を足した。
- 仕様（[Preflop solver規範](../../../docs/mw-preflop.jp.md#trunk方式)、[共通Input](../../../docs/nlh-input-v1.jp.md#p2multiway-preflop)）、[CLI reference](../../../docs/cli-reference.jp.md)、[利用者guide](../../../docs/user-guide.jp.md)、CHANGELOG、`config new --template full`の説明を直した。
- 実験用のexample（`trunk_solve`、`l0_real`）は、3つのmodeを別々のflag（`--fold-cards`、`--disjoint-hands`、`--board-cards`）で持つ。既定はoffのままである。

## 限界

- 物差しは、Postflopを打たない20bbの木である。Postflopのある木（6-max Cash Preflop Symmetric 20bb Bench、6-max Cash Preflop Symmetric 100bb Product）では、2人のflopのleafで配るboardに、foldした席の札がまだ効く（前の段の前者の木の「2人でflop」で、SBに+0.28、BBに−0.40）。製品の形での確かめは、cloudが要るので伺う（[判断待ち](../decisions.md#判断待ち)）。
- 3人以上のshowdownのboardの分は、入れていない。6-max Cash Preflop Symmetric 20bb Checkdownでは、3人以上で残る所の誤差は、測定のゆれの中だった。
- 狭いrangeのBBの残り（約1 bb/100）の原因は、推測である。
- 解は設定ごとに1つで、seedのゆれは測っていない。実際の配りは標本で、全部の数え上げはunit testだけである。

## fileと再現

| file | 中身 |
|---|---|
| `crates/mw-preflop/src/trunk/l0/fold_cards.rs` | 狭いrangeの形（2つの山の比）と、rankごとの出やすさ（boardの分の係数） |
| `crates/mw-preflop/src/trunk/tables.rs`（`BoardRankTable`） | 2人のshowdownの表をboardのrankごとに分けた表 |
| `crates/mw-preflop/src/trunk/l0/leaves.rs`、`eval.rs` | 2人のshowdownへの組み込み、modeの指定 |
| `crates/mw-preflop/src/input.rs`、`trunk_run.rs` | 製品の設定`[solver] bunching`と、表の読み込み、identity、memoryの見積り |
| [`scripts/run.sh`](scripts/run.sh) | 木を1つのmodelで解く。1つの戦略をmodelで評価し、実際の配りと比べる |
| [`scripts/yardstick.sh`](scripts/yardstick.sh) | この段の測定（saved、solve、solved、timing） |
| [`scripts/table.py`](scripts/table.py) | 結果から、席ごと・残った席の数ごとの表を作る（[`results/yardstick.md`](results/yardstick.md)） |
| `results/yardstick.json` | 9つの戦略の、modelごとの差と付け込める量 |
| `results/*.solve.json` | 解いたときの記録（NashConv、時間。`timing-*`は交互に測った100 iteration） |
| `results/b3-distance-*.json` | 今のmodel、`disjoint_hands`、3つを合わせたmodelの解の、先頭で参加する頻度と行動の分布の距離 |

```text
cargo build --release -p mw-preflop --example trunk_solve --example l0_real --example profile_distance
BIN=TARGET/release/examples bash scripts/yardstick.sh saved solve solved timing
FIT_DEALS=0 bash scripts/run.sh check b3-disjoint-hands examples/bench/6max_20bb_checkdown.toml b3-disjoint-hands-i1000 board-cards
FIT_DEALS=0 bash scripts/run.sh check b3-model examples/bench/6max_20bb_checkdown.toml b3-model-i1000 board-cards
python scripts/table.py OUT PREV b3-rough b3-model b3-fold-cards b3-disjoint-hands b3-board-cards \
  narrow-uniform narrow-model narrow-disjoint-hands narrow-board-cards --json results/yardstick.json > results/yardstick.md
profile_distance --config examples/bench/6max_20bb_checkdown.toml --tables-dir TABLES \
  --profile model=PREV/b3-model-i1000.profile.json --profile disjoint-hands=PREV/b3-disjoint-hands-i1000.profile.json \
  --profile board-cards=OUT/b3-board-cards-i1000.profile.json
```

`OUT`は`E:/solvers-data/p2-verify/board`、`PREV`は前の段の`E:/solvers-data/p2-verify/disjoint`（保存した解と、実際の配りの値の一部）、`TABLES`は`E:/solvers-data/p2-verify/public-cards/p2d15/cache/p2-trunk`である。rankごとの表は、初めて`--board-cards true`で走らせたときに`TABLES`に作られる。走らせたbinaryは`E:/solvers-data/p2-verify/bin-20261201/`に写した（製品の設定を足す前の作業木から作った。3つのmodeの計算は、このcommitと同じである）。解いた戦略（profile、1つ約60〜70 MB）と採点の元のJSONは、`OUT`にだけある（Gitには入れていない）。
