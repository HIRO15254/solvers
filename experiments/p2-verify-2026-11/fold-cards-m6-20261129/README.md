# 札の配り方を補正する方策：foldした席の札を残りの席の配り方に入れる

- 日付：2026-11-29
- 決めたこと：判断「foldした席の札の補正の案」（補正を試す）。[判断の記録](../decisions.md#判断の記録)にある。
- 段：手元の段だけである。cloudは使っていない。解は変えず、保存した解の上で、補正が実際の配り方にどれだけ近づくかを測った。
- 製品の動きは変えていない。足したのは、測るための道具（example）だけである。仕様の「bunchingはモデル化しない」もそのままである。
- 状態：手元の段は済んだ。全員foldで終わる所では、補正はmodelの誤差の約9割を消した。solverに入れて解き直す段も済んだ（判断「補正をsolverに入れて、手元で解き直して採点する段」、判断「補正の解き直しと採点をcloudで行うか」。[次の段の記録](stage2.md)）。

## 何を試すか

[測る道具をそろえる方策](../real-deal-20261128/README.md)で、solverのmodelは、どの席の値も高く見ていた。差のほぼ全部は、hole card同士の重なりの分だった。100bb cashの卓では、6席の和の68%が「全員foldで終わる回数」の見積りから来ていた。

modelは、ある席から見た他の席の手を、互いに独立に配る。foldした席の札は、山に残っているものとして扱う。実際には、foldした席は弱い札を捨てているので、残りの山は強い札に寄る。

ここでは、次の近似の補正が、この差をどれだけ消すかを測る。

## 補正の中身

ある席（hero）の手を決めて、他の席を順に1席ずつ見る。札1枚ごとに「その札がまだ山にある確率」を持つ。

1. 初めは、heroの2枚が0、ほかの50枚が1である。
2. 次の席の手（2枚の組）の重みは、2枚の確率の積とする。その席がその終わりまでの行動を取る確率は、この重みで出す。
3. その席が、その行動を取ったときに持っていそうな札の分を、札ごとの確率から引く（1席につき、計2枚分）。
4. これを、他の席の数だけ繰り返す。席ごとの確率を掛けたものが、「他の席が全員その行動を取る確率」である。

- 見る順番は、foldした席を先、残っている席を後にする。それぞれの中は、Preflopで行動する順である。
- 札ごとの確率を互いに独立として扱うので、近似である。1席目は正確で、席が増えるほど誤差が積もる。
- 今のmodelは、手順3を行わない場合に当たる。

## 測るもの

保存した解（Preflopの戦略）を固定して、終わりごとの到達確率と値を、3通りで出す。

| 名前 | 中身 |
|---|---|
| model | 今のsolverの見方（席ごと） |
| 補正 | 上の補正を入れた見方（席ごと） |
| real | 6人の手を実際に配った標本（どの席の手も重ならない） |

- **全員foldで終わる所の値**（席ごと）。ここの払いは札に依らないので、差は到達確率の差だけである。主に読む量である。
- **foldした席として払う分**（2人で終わる所。席ごと）。これも札に依らない。
- **2人のall-inで終わる所の値**（席ごと）。残った2人の手の組（169種類）ごとの勝率で値を付ける。boardは配らない。
- **2人でflopへ行く所の、強さの目安**。同じ勝率で値を付ける。flop以降の値そのものではない。
- **先頭でraiseしたときに、後ろが全員foldする確率**と、**BBまで全員foldする確率**。

木は、測る道具をそろえる方策と同じ2本を使う。

| 木 | 解 |
|---|---|
| 6-max Cash Preflop Symmetric 100bb Product（6人、製品の大きさ） | 測る道具をそろえる方策のcloudの解（2,000 iteration） |
| 6-max Cash Preflop Symmetric 20bb Bench（6人） | 測る道具をそろえる方策の手元の解 |

## 先に決めた読み方

結果を見る前に決めた。

- **道具の確かめ**。modelの値は、測る道具をそろえる方策の採点の記録のmodelの値と6桁合うこと。realの値は、記録のrealの値と、2つのSEを合わせた3倍の中にあること。合わなければ、結果を読まない。
- **全員foldの分**。席ごとの「補正 − real」と「model − real」を比べる。
  - 「効く」：6-max Cash Preflop Symmetric 100bb Productと6-max Cash Preflop Symmetric 20bb Benchの両方で、6席の |補正 − real| の和が、|model − real| の和の2割以下。かつ、どの席でも |補正 − real| が0.2 bb/100以下。
  - 「一部効く」：両方の木で、和が5割以下。
  - 「効かない」：それ以外。
- **2人で終わる所**。同じ割合で読む。ただし、|model − real| の和がrealのSEの和の3倍より小さい所は、読まない。
- **順番**。席を見る順番を逆にして、全員foldの分がどれかの席で0.1 bb/100以上動けば、「順番に依る」と書く。
- **確率の和**。補正を入れた到達確率の和（席ごと）が、1から0.1%以上ずれれば書く。

## 結果

realは、16,777,216回の配り（seed 0）である。± はSE（64に分けた標本の間のばらつき）である。値はbb/100である。

### 道具の確かめ

- modelの値は、全員foldで終わる所と2人のall-inで終わる所の両方で、どちらの木のどの席でも、測る道具をそろえる方策の記録と1e-13より細かく合った。
- realの値は、同じ24個の比べで、記録との差が、2つのSEを合わせた2.1倍以内だった。

### 全員foldで終わる所の値

6-max Cash Preflop Symmetric 100bb Product：

| 席 | model | 補正 | real | model − real | 補正 − real |
|---|---|---|---|---|---|
| BTN | +20.14 | +19.05 | +19.19 ± 0.03 | +0.95 | −0.14 |
| SB | −12.52 | −13.33 | −13.25 ± 0.04 | +0.72 | −0.09 |
| BB | −35.01 | −36.45 | −36.33 ± 0.03 | +1.32 | −0.12 |
| UTG | +8.62 | +8.34 | +8.35 ± 0.02 | +0.27 | −0.01 |
| HJ | +10.94 | +10.65 | +10.66 ± 0.02 | +0.28 | −0.01 |
| CO | +11.94 | +11.30 | +11.37 ± 0.03 | +0.57 | −0.07 |
| 絶対値の和 | | | | 4.12 | 0.44（11%） |

6-max Cash Preflop Symmetric 20bb Bench：

| 席 | model | 補正 | real | model − real | 補正 − real |
|---|---|---|---|---|---|
| BTN | +14.36 | +13.77 | +13.85 ± 0.02 | +0.51 | −0.07 |
| SB | −11.62 | −12.14 | −12.09 ± 0.02 | +0.47 | −0.05 |
| BB | −21.22 | −22.75 | −22.63 ± 0.02 | +1.41 | −0.12 |
| UTG | +4.64 | +4.38 | +4.39 ± 0.02 | +0.25 | −0.02 |
| HJ | +6.99 | +6.65 | +6.68 ± 0.01 | +0.31 | −0.03 |
| CO | +10.16 | +9.75 | +9.80 ± 0.02 | +0.35 | −0.05 |
| 絶対値の和 | | | | 3.31 | 0.34（10%） |

- 補正は、どちらの木でも、誤差の約9割を消した。残りは、どの席でも0.14 bb/100以下である。
- 残りの向きは、12席ともマイナスである。補正は、少し引きすぎる。

### 後ろが全員foldする確率

先頭でraiseした席から見た確率である（%）。どちらの木も、1つ目のraiseを載せる。

| 木 | 場面 | model | 補正 | real |
|---|---|---|---|---|
| 6-max Cash Preflop Symmetric 100bb Product | UTGのraise | 44.00 | 43.41 | 43.45 ± 0.03 |
| 同じ木 | HJのraise | 42.14 | 41.28 | 41.28 ± 0.03 |
| 同じ木 | COのraise | 49.30 | 47.93 | 47.98 ± 0.03 |
| 同じ木 | BTNのraise | 52.34 | 50.64 | 50.72 ± 0.02 |
| 同じ木 | SBのraise | 48.12 | 46.01 | 46.12 ± 0.03 |
| 同じ木 | BBまで全員fold | 12.36 | 11.29 | 11.32 ± 0.01 |
| 6-max Cash Preflop Symmetric 20bb Bench | UTGのraise | 49.32 | 48.75 | 48.79 ± 0.03 |
| 同じ木 | HJのraise | 48.01 | 47.12 | 47.15 ± 0.03 |
| 同じ木 | COのraise | 46.63 | 45.36 | 45.45 ± 0.03 |
| 同じ木 | BTNのraise | 48.50 | 46.72 | 46.77 ± 0.02 |
| 同じ木 | SBのraise | 29.23 | 27.93 | 27.94 ± 0.03 |
| 同じ木 | BBまで全員fold | 17.17 | 15.93 | 15.95 ± 0.01 |

- modelは、後ろの席ほど、raiseが通る確率を高く見る（UTGで0.5点、BTNで1.6〜1.7点、SBで1.3〜2.0点）。前にfoldした席が多いほど、山が強い札に寄るからである。
- 補正を入れると、差は0.11点以下になる。6-max Cash Preflop Symmetric 20bb Benchの2つ目のraise（all-in）では、補正の後の差は最大0.25点（SE 0.12）だった。

### 2人で終わる所

6席の、realとの差の絶対値の和である。

| 量 | 木 | model | 補正 | 残る割合 | realのSEの和 |
|---|---|---|---|---|---|
| foldした席として払う分（flopへ行く所） | 6-max Cash Preflop Symmetric 100bb Product | 0.19 | 0.05 | 0.25 | 0.01 |
| | 6-max Cash Preflop Symmetric 20bb Bench | 0.06 | 0.01 | 0.13 | 0.00 |
| foldした席として払う分（all-in） | 6-max Cash Preflop Symmetric 100bb Product | 0.34 | 0.02 | 0.05 | 0.01 |
| | 6-max Cash Preflop Symmetric 20bb Bench | 0.36 | 0.09 | 0.25 | 0.02 |
| 残った2人の値（all-in） | 6-max Cash Preflop Symmetric 100bb Product | 0.81 | 0.28 | （読まない） | 0.32 |
| | 6-max Cash Preflop Symmetric 20bb Bench | 1.03 | 0.24 | 0.23 | 0.21 |
| 残った2人の強さの目安（flopへ行く所） | 6-max Cash Preflop Symmetric 100bb Product | 0.94 | 0.07 | 0.07 | 0.07 |
| | 6-max Cash Preflop Symmetric 20bb Bench | 0.55 | 0.04 | 0.07 | 0.03 |

- 6-max Cash Preflop Symmetric 100bb Productのall-inの値は、modelとrealの差がSEの和の3倍より小さいので、決めたとおり読まない。
- 6-max Cash Preflop Symmetric 20bb Benchのall-inの値と、flopへ行く所の強さの目安は、補正の後の残りが、realのSEの和と同じ大きさである。残りがあるかどうかは、この標本では分からない。

### 到達確率の全体

- 終わりごとの到達確率の、realとの差の絶対値の和は、modelで0.027〜0.035、補正で0.0018〜0.0025だった。realの標本のゆれだけで出る大きさは、0.0012〜0.0013である。
- 補正を入れた到達確率の和は、6-max Cash Preflop Symmetric 100bb Productで1.00045〜1.00055、6-max Cash Preflop Symmetric 20bb Benchで1.00029〜1.00039だった。1からのずれは、0.1%より小さい。

### 順番

席を見る順番を逆にしたときの、全員foldの分の動きは、6-max Cash Preflop Symmetric 100bb Productで最大0.018、6-max Cash Preflop Symmetric 20bb Benchで最大0.051 bb/100だった（どちらもblindの席）。0.1より小さい。

### 読み方を決めた後に足した変形

残りの向きがそろっていたので、結果を見た後に、変形を1つ足して測った。先に決めた読みには入れない。

- 中身：札ごとの確率の積ではなく、2枚の組ごとに「まだ山にある確率」を持つ。hero以外の2席目までは正確になる。
- 結果：良くならなかった。全員foldの分の残りは、6-max Cash Preflop Symmetric 100bb Productで0.43（10%）、6-max Cash Preflop Symmetric 20bb Benchで0.29（9%）で、大きさは同じである。向きは逆（引き足りない）になった。到達確率の和のずれは、最大0.10%（後者の木のUTG）に増えた。realとの差の絶対値の和は、0.0027〜0.0033に増えた。
- 読み：残りの約1割は、3席以上の札の重なり方から来ている（推測）。札ごとの形のままでよい。

## 読んだ結果

先に決めた読み方に当てはめる。

- **全員foldの分：「効く」**。残る割合は、6-max Cash Preflop Symmetric 100bb Productで11%、6-max Cash Preflop Symmetric 20bb Benchで10%（基準は2割以下）。どの席でも、残りは0.14 bb/100以下（基準は0.2以下）。
- **2人で終わる所：「一部効く」**。読める7つの比べのうち、4つは残りが2割以下、3つは2割を超えて5割以下だった（6-max Cash Preflop Symmetric 100bb Productのflopへ行く所の払いが0.25、6-max Cash Preflop Symmetric 20bb Benchのall-inの払いが0.25、同じ木のall-inの値が0.23）。残りの大きさは、どれも6席の和で0.3 bb/100より小さい。
- **順番には依らない**（最大0.05 bb/100）。**確率の和のずれは、書く大きさではない**（0.06%以下）。

測る道具をそろえる方策で見えた100bb cashの卓のmodelの誤差（6席の和で6.05 bb/100）のうち、全員foldの分は4.12だった。この分は、補正で0.44まで減る。

## 計算の量

- 6-max Cash Preflop Symmetric 100bb Productでは、全部の終わり、席、手の種類（169）について補正を1回出すのに、12 threadで3.5秒かからなかった（読み込みを含む）。
- 学習に入れると、これがiterationごとに要る。この木の学習は、cloud（32 thread）で1 iteration 約4.7秒だった。足される分は、その1〜2割とみる（推測。作って測ってはいない）。

## 限界

- 解は変えていない。補正を入れて解き直したときに、戦略と付け込める量がどう動くかは、分からない。測る道具をそろえる方策では、今の解が実際のgameで付け込まれる量の下限は、100bb cashの卓で0.90 bb/100だった。modelのNashConvより小さく、大きいとは示せていない。
- flop以降の値は測っていない。2人でflopへ行く所は、強さの目安だけである。
- 3人以上で終わる所は、到達確率だけを見た。
- 補正は少し引きすぎる（残りが12席とも同じ向き）。原因は確かめていない。
- solverへの組み込み（学習の収束、既定の動きを変えないこと）は、試していない。
- 解は木ごとに1つ、seedは1つである。

## 次の段

手元の段で、近似そのものは効くと分かった。残る問いは、「補正を入れて解くと、戦略が良くなるか」である。

この段は、承認を受けて進めている（判断「補正をsolverに入れて、手元で解き直して採点する段」）。solverに入れた形、解く前の確かめ、先に決めた読み方、結果は、[次の段の記録](stage2.md)にある。

- 製品に入れるかは、別の判断である。入れるなら、仕様（bunchingはモデル化しない）を変えることになる。
- 100bb cashの卓（cloud、約$3、上限の案$5。推測）は、6-max Cash Preflop Symmetric 20bb Benchの結果を見てから伺う。

## fileと再現

| file | 中身 |
|---|---|
| `crates/mw-preflop/examples/fold_cards.rs` | 測る道具。model、補正、realの3通りを出す |
| `scripts/run.sh` | 1本の解について、2つの順番で道具を回す |
| `scripts/table.py` | 結果のJSONから表を出す |
| `results/{k1,b7}.cards.json`、`.md` | 先に決めた形（札ごと）の結果と表 |
| `results/{k1,b7}.cards.reverse.json` | 順番を逆にした結果（realは少ない標本なので読まない） |
| `results/{k1,b7}.pairs*.json`、`.md` | 後から足した変形（2枚の組ごと）の結果と表 |

- 100bb cashの卓のJSONからは、2つ目以降のraiseの行を除いた（`jq 'del(.opens[] | select(.raise > 0))'`）。6-max Cash Preflop Symmetric 100bb Productの形は、手元だけに置く。
- 100bb cashの卓の設定と解（profile）は、手元だけにある。6-max Cash Preflop Symmetric 20bb Benchの設定と解は、[測る道具をそろえる方策の記録](../real-deal-20261128/README.md)の手順で作れる。

```bash
export CARGO_TARGET_DIR=E:/solvers-data/p2-verify/target
cargo build --release -p mw-preflop --example fold_cards
TOOL=$CARGO_TARGET_DIR/release/examples/fold_cards.exe TABLES=E:/solvers-data/p2-verify/public-cards/p2d15/cache/p2-trunk \
  OUT=E:/solvers-data/p2-verify/m6 \
  bash experiments/p2-verify-2026-11/fold-cards-m6-20261129/scripts/run.sh b7 \
  E:/solvers-data/p2-verify/real-deal/b7-trunk.toml E:/solvers-data/p2-verify/real-deal/b7-s1.profile.json
python experiments/p2-verify-2026-11/fold-cards-m6-20261129/scripts/table.py \
  E:/solvers-data/p2-verify/m6/b7.json BTN,SB,BB,UTG,HJ,CO E:/solvers-data/p2-verify/m6/b7.reverse.json
```

変形は、`fold_cards`に`--correction pairs`を足して回す。時間は、12 threadで、2つの順番を合わせて、6-max Cash Preflop Symmetric 100bb Productが約1分、6-max Cash Preflop Symmetric 20bb Benchが約12分だった。
