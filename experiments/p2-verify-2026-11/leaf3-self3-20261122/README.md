# 自前の3人の解：2人のleafの差で3人のleafの値を当てられるか

Preflop solver検証計画（2026-11）の、3人以上のleafの作り直しの最初の段（[案](../../../docs/research/2026-11-22-p2-multiway-leaf-options.jp.md)の1、判断「3人以上のleafの作り直しの進め方と上限」）。2026-11-22に始めた。手元のPCだけで行い、cloudは使わない。外部の解は使わない。

## 問い

1. 2人のleafで出る「Postflopを打った値 − checkdownの値」から、3人のleafの同じ差を当てられるか。当てる形は、今のmode、その直し、実現率のmodelの3つ。
2. 3人のPostflopを小さく解くと、記憶・時間・収束はどうなるか（学習の中で3人のflopを解く形の下調べ）。

## 方法

### 道具

実験用のexample `crates/mw-preflop/examples/self3_postflop.rs`（製品のcodeと既定は変えない）。

- flop・turn・riverを、2人か3人で解く。betは各streetで1 size（potの50%。stackが足りなければall-in）、raiseは無い。betを受けた席はfoldかcallだけ。
- 手は、streetごとに16の組（一様なrangeに対するHS²の期待値の分位）にまとめる。手番の情報は、組と公開の行動の履歴。
- 解き方は、外部標本のMCCFR（3人でも同じ）。payoffはICM（6-max Tournament ICM Preflop Asymmetric General の賞金、6席のMalmuth-Harville）を主にし、chip EVも出せるようにする。
- 出すもの：席とclass（169）ごとの、解いた値、checkdownの値、equity、到達の重み。収束の目安として、iterationの半分の時点と最後の値。情報集合の数、記憶、時間。

### 入力

- 6人の決勝卓での外部の解との比べの最後の解（`B.profile.json`、modeなし）で、到達の確率が大きい3人のleafを4本選ぶ。limpのpot（最後にraiseした席が無いもの）と、対応する2人のleafが揃わないものは除く。
- それぞれの3人のleafと、その各callerに対応する2人のleaf（今のmodeと同じ対応、[leaf3](../leaf3-transfer-20261121/README.md)）。rangeは`B.profile.json`から、そのleafに着く各席の重みとして作る。
- flopは、全22,100通りから一様に16枚（seed 20261122）。すべてのleafで同じ16枚を使う。

### 当てる形

真の値を、道具で解いた3人のleafの値とcheckdownの値の差とする。席の代表値は、3人のleafに着くその席の重みで平均した差である。

| 形 | 各席の予測 |
|---|---|
| 今の製品 | 0（checkdownのまま） |
| 今のmode | 道具の2人のleafの差を、2人のleafに着く重みで平均した量。最後にraiseした席は、対応する2人のleafが複数あれば全部の和 |
| 今のmodeの直し | 今のmodeのraiserを和でなく重みの平均にし、各2人のleafで2席の転送した量の和を0に戻す（差の半分ずつを引く） |
| 実現率のmodel | 2人のleafで、classごとに「実際に取れたpotの割合 ÷ equity」を実現率とする（equityが0.02未満のclassは1）。3人のequityに実現率を掛け、3人のleafの全席の平均equityの和が元と同じになるように正規化する。差を、その席がpotを全部取るときと取れないときのICMの値の差に掛けて値に戻す |

### 先に決めた基準（解く前に固定）

- **道具の確かめ**：6人の決勝卓での外部の解との比べの解の、BBがcallして閉じる2人のleaf 4本（LJ・HJ・CO・BTNのopen）で、道具のBBへの転送した量と、私たちのflopの近似のBBへの転送した量（同じ解にmodeを入れたexport）を比べる。4本とも符号が同じで、比が0.5〜2の間なら、道具を使ってよい。外れたら、比べ（下）は参考とし、道具が粗すぎるとして報告する。
- **比べの物差し**：相対誤差は、予測と代表値の差の絶対値の和を、代表値の絶対値の和で割ったもの。和は4本の3人のleafとその全席で取り、各項をそのleafの到達の確率で重みづける。
- **次の段へ進む形**：相対誤差が0.5以下で、4本すべてのBBで予測の符号が代表値と同じ形。進む形が複数あれば、今のmodeの直し、実現率のmodelの順で解き直す。どれも届かなければ、6-max Tournament ICM Preflop Asymmetric General の解き直しはせず、学習の中で3人のflopを解く形の大きさ（道具で測った記憶と時間）を添えて報告する。
- 補助：classごとの誤差（3人のleafの重みで平均した予測と真の値の差の絶対値）を、今の製品と比べて出す。判断には使わない。

## 限界（始める前に分かっていること）

- 道具の解も抽象化を含む（1 size、raiseなし、16組）。分かるのは「同じ道具の中で、2人から3人へ差を移せるか」である。
- 道具の2人の差と、製品のflopの近似の差は同じではない。道具の確かめは、その近さを4本のBBでだけ見る。

## 結果（2026-11-22、手元）

入力は`scripts/build_inputs.py`、採点は`scripts/score.py`、flopの近似の値は`scripts/l1_calibration.py`（6人の決勝卓での外部の解との比べの解にmodeを入れたexport、`leaf3/cloud/w-leaf3/gate/C.nodeev.json`）で作った。各leafは10,000,000 iteration、16 flop、ICM。1本は1 threadで、2人で44〜51秒、3人で78〜80秒だった（12本を並べて約80秒）。iterationの半分と最後の席の平均の差は、最大0.0035（賞金の単位）である。

選ばれた3人のleafは、4本ともopen、SBのcall、BBのcallである（HJ、CO、UTG、BTNのopen。到達の確率は0.033、0.020、0.019、0.013）。

**道具の確かめ**：通過。BBがcallして閉じる2人のleafで、道具のBBへの転送した量は−0.167〜−0.183、flopの近似は−0.129〜−0.144（賞金の単位）。4本とも符号が同じで、比は1.17〜1.36。

**比べ**（相対誤差は小さいほど良い。基準は相対誤差 ≤ 0.5とBBの符号）：

| 形 | 相対誤差 | BBの符号 | 基準 | classごとの誤差（今の製品との比） |
|---|---:|---|---|---:|
| 今の製品（checkdown） | 1.00 | 合わない | 外れ | 1.00 |
| 今のmode | 0.74 | 合う | 外れ | 0.82 |
| 今のmodeの直し | 0.38 | 合う | 通過 | 0.52 |
| 実現率のmodel | 0.35 | 合う | 通過 | 0.47 |

席ごとの真の値の代表値（4本の範囲）は、SBが−0.112〜−0.133、BBが−0.071〜−0.079、raiserが+0.045〜+0.078である。2人のleafでのBBの差（−0.17〜−0.18）は、3人ではその半分以下になる。今のmodeは、BBとSBにこの2人の差をそのまま移すので引きすぎる。これは[leaf3](../leaf3-transfer-20261121/README.md)の解き直しで見た引きすぎと同じ向きである。

基準により、今のmodeの直しと実現率のmodelの両方を次の段（6-max Tournament ICM Preflop Asymmetric General の解き直し）に進める。順番は今のmodeの直し、実現率のmodel。

**学習の中で3人のflopを解く形の下調べ**：3人のleaf 1本（16 flop）は、情報集合が約4,700、記憶の見積りが約100 MB、1 threadで約80秒だった。6-max Tournament ICM Preflop Asymmetric General の3人以上のleafは1,013本あるので、同じ粗さで全部を1回解くと、1 threadで約22時間になる（推測。rangeが学習中に動くので、実際には何度も解き直す必要がある）。

## 限界（結果を読むとき）

- 道具の流れは1 thread、flop・turnの組は8通りのrunoutで作ったHS²の期待値、riverの強さは自分の札を除かずに測った順位である。
- classごとの値の標本誤差は出していない。席の平均の差（半分と最後）は、代表値の大きさの数%以内である。
- seedを替えた繰り返しはしていない。今のmodeの直しと実現率のmodelの相対誤差の差（0.38と0.35）は、どちらを先に解くかを決めるほどの差ではない。

## 6-max Tournament ICM Preflop Asymmetric Generalの解き直し（起動の前に固定）

- 形：今のmodeの直しと実現率のmodelを、製品のsolverの実験用mode（`--l1-leaf3-transfer b|c`、既定はoff）に入れる。今のmodeは`true`のまま変えない。
- 実現率のmodelの正規化は、起動の前に、掛け算の係数から「全席に同じ量を足す」形に替えた（`Ca`）。手元で6-max Tournament ICM Preflop Asymmetric General を3 iteration解いた確かめで、学習の初めは実現の合計が0に近いleafがあり、掛け算の係数が−244〜68に振れたためである。外部の解は見ていない。道具の比べでは、足す形の相対誤差は0.349で、掛け算の形（0.349）と同じだった（4本の係数は0.99〜1.01）。
- 解き方：[leaf3](../leaf3-transfer-20261121/README.md)の解き直しと同じ（6人の決勝卓での外部の解との比べの2回目のpassの設定、0から1000 iteration、500で控え、`c7a.8xlarge`、us-east-2c、Spot）。1本 約$0.9〜1.2、launcherの期限4時間（最大 約$1.7）。今のmodeの直し、実現率のmodelの順に1本ずつ起動する。
- 物差し（外部の解で採点。数値はlocal-only）：leaf3と同じ主の基準3つ（cold callの後のBBの距離 0.3未満、cold callの後の全体の距離 0.2未満、KPIの損失 0.006未満）と、守りの4群（open、vs open、vs 3-bet+、vs all-in）が6人の決勝卓での外部の解との比べの解より0.02を超えて悪化しないこと。これに次の2つを足す。
  - callの値の差（callの値の基準、私たち − 外部の解の平均）が、cold callの後のBB、cold callの後のSB、openに対するSBの3群とも、6人の決勝卓での外部の解との比べの解と逆の符号で0.02を超えない。
  - 3人以上でflopに進むlineの割合が、同じ範囲で比べて外部の解の0.5〜2倍である。
- 全部を満たした形を「製品に入れる候補」とする。両方満たせば、KPIの損失が小さいほうを先に挙げる。どちらも満たさなければ、学習の中で3人のflopを解く形を伺う。
- 製品に入れるかどうかは、別に伺う（cashの確かめの後）。

## 6-max Tournament ICM Preflop Asymmetric Generalの解き直しの結果（外部の解と比べた数値はlocal-only）

### 今のmodeの直し（`self3-b`、2026-11-22 18時20分〜20時56分、約$1.18）

- 1000 iterationを回収なしで解いた。手元の採点は`leaf3/cloud/self3-b/`（`compare.md`、`ev.md`、`by-seat.md`、`multiway.md`）にある。
- 主の基準3つは満たした。守りの4群も、6人の決勝卓での外部の解との比べの解より悪化しなかった。
- 3人以上のflopに進むlineの割合は、6人の決勝卓での外部の解との比べより小さく、今のmodeより大きい。先に決めた基準の内に入った。
- callの値の差（callの値の基準）は、cold callの後のBBでは符号が6人の決勝卓での外部の解との比べの解と同じまま小さくなった。cold callの後のSBと、openに対するSBでは符号が逆になり、0.02を超えた。**このため、今のmodeの直しは足した基準の1つを満たさない。** 今のmodeと同じく、SBへの補正が強すぎる。

### 実現率のmodel（`self3-c`、2026-11-22 21時3分〜23時14分、約$1.0）

- 1000 iterationを回収なしで解いた（正規化は足す形）。手元の採点は`leaf3/cloud/self3-c/`にある。
- 主の基準のうち、cold callの後のBBの距離とKPIの損失は満たした。cold callの後の全体の距離は0.2を超えた（SBの距離が6人の決勝卓での外部の解との比べの解より大きい）。守りの4群は悪化しなかった。
- 3人以上のflopに進むlineの割合は、先に決めた基準の上限を超えた。補正が弱く、callがまだ多い。
- callの値の基準は、cold callの後のBBとSBでは符号が6人の決勝卓での外部の解との比べの解と同じまま小さくなったが、openに対するSBでは符号が逆になり、0.02を超えた。
- **実現率のmodelは、主の基準の1つと、足した基準の2つを満たさない。**

### まとめ

| 形 | 主の基準 | 守りの4群 | callの値の基準の符号 | 3人以上のflopの割合 |
|---|---|---|---|---|
| 今のmode（[leaf3](../leaf3-transfer-20261121/README.md)） | 満たす | 悪化なし | 3群とも逆 | 外部の解より大きく少ない |
| 今のmodeの直し | 満たす | 悪化なし | SBの2群が逆 | 外部の解の0.5〜2倍の内 |
| 実現率のmodel | cold callの後の全体が外れ | 悪化なし | openに対するSBが逆 | 外部の解の2倍を超える |

- 先に決めた基準を全部満たした形は無い。基準により、6-max Tournament ICM Preflop Asymmetric General での候補は無く、cashの確かめ（段の3）は行わない。
- 道具の比べ（段の1）では、今のmodeの直しも実現率のmodelも3人のleafの差を半分程度まで当てた。6-max Tournament ICM Preflop Asymmetric General では、今のmodeの直しは3人以上のflopの割合を外部の解の範囲に戻したが、SBのcallの値を引きすぎた。実現率のmodelは逆に、引き方が足りない。2人のleafの差から3人のleafを作る形では、BBとSBの両方を同時に合わせられていない。
- 次は、学習の中で3人のflopを解く形（3人のPostflopをleafで解く）を伺う。道具では、3人のleaf 1本（16 flop）が約4,700の情報集合、約100 MB、1 threadで約80秒だった。

## 状態

- 2026-11-22：計画と基準を書いた。道具とscriptを作った。道具の確かめは通過し、今のmodeの直しと実現率のmodelが基準を満たした。両方を実験用modeに入れ（`crates/mw-preflop/src/trunk/l0/transfer.rs`、`--l1-leaf3-transfer b|c`と、評価用の`--l1-leaf3-frozen`）、手元で6-max Tournament ICM Preflop Asymmetric General を3 iteration解いて動くことを確かめた。両方を同じ木で解き直した（合わせて約$2.2、上限$5）。どちらも基準を全部は満たさなかった。cloudは2026-11-22 23時15分に、instance、volume、launch template、Spot requestが0であることを確かめた。製品の既定と3人以上のflopをcheckdownで終える決まりは変えていない。
