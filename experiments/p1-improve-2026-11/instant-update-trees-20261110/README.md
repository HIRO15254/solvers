# N1b: Instant updateの向きを決める要因（2026-11-10、途中で中止）

[N1](../instant-update-20261110/README.md)では、instant updateがflopから始まる3-bet・4-bet potで速く、
turnから始まるsingle-raised potで遅かった。開始streetとpotの種類（SPR、木の深さ）が重なっていたので、
木を足して切り分ける。

**この実験は、利用者の決定（2026-11-10、instant updateは悪化幅が大きいので一旦やめる）で、予定の途中で中止した。**
下は中止までに終わった分の記録で、読み取れる傾向は暫定である。instant updateはこの先進めない。

**試作で、mergeしない。** 製品crateはcommitで変えていない。差分は
[`scripts/instant-update-streets-proto.patch`](scripts/instant-update-streets-proto.patch)にある。

再現状態: **verified**（終わった分。手元で1本あたり1秒〜約3分）。

## 結論（暫定）

- **向きは開始streetでは決まらない。** turnから始まる3-bet・4-bet pot（`turn_3bp`・`t11_turn_3bp`・`turn_4bp`）は
  flopから始まる同じpotと同じく速くなるか変わらず（0.1% potまでの反復が0.66〜1.00倍、2倍の反復でのexploitabilityが0.63〜0.75倍）、
  riverから始まるsingle-raised pot（`river_srp`）はturnから始まるものと同じく遅くなる（1.47倍、1.59倍）。
- **終わった14本では、SPR（rootでの残りstack ÷ pot）が大きい木で遅く、小さい木で速い。**
  SPR 17.7の3本はどれも遅い（反復1.42〜1.76倍、2倍の反復で1.59〜2.41倍）。SPR 4.1以下の10本は反復0.66〜1.00倍、
  2倍の反復で0.57〜1.05倍。
- rangeと木を変えずにstackだけを変えると、比はSPRに沿って動く。single-raised potのturn木は
  SPR 17.7 → 4.1 → 1.5で反復が1.42 → 1.00 → 0.70倍、3-bet potのturn木はSPR 4.0 → 8.4で0.66 → 1.15倍。
  境はSPR 4〜8のあたりにある。
- ただしSPRだけでは決まらない。同じSPR 4でも、single-raised potのrange（`turn_srp_s25`: 1.00倍、2倍の反復で1.05倍）は
  3-bet potのrange（`turn_3bp`: 0.66倍、0.75倍）より利得が小さい。rangeとSPRの寄与は分け切れていない。
- **flopから始まるsingle-raised potをSPR 17.7で測れていない**（`flop1`は反復50で止めた）。`flop_srp`はこの組に入るので、
  上の傾向が当てはまるなら遅くなる側だが、測ってはいない。
- `turn_srp`でinstantをかける場所を分けると、turnのnodeだけで0.1% potまでの反復が1.05倍（2倍の反復で1.07倍）、
  riverのnodeだけで1.18倍（1.44倍）、全nodeで1.42倍（1.95倍）。悪化はriverのnodeからの分が大きく、両方かけると足した分より大きい。
- 跳ね（連続する評価点の間で1.5倍を超える上昇）は、flop・turnの木では既定に無く、instantでは`t11_turn`の1回（反復380 → 400）だけ。
  1反復ごとに評価したriverの2本では、反復50までに既定・instantの両方にある。instantで跳ねが増える・減るという傾向は見えない。

## 方法

- source: `4ffb4eee`に下のpatchを当てたもの。N1のpatchに、instantをかけるnodeを選ぶ切り替えを足した
  （`crates/hu-engine/src/solver.rs`と`solver/batch.rs`の2 file）。
  `SOLVERS_P1_INSTANT=1`は全node（N1と同じ規則）、`root`は上にchance nodeが無いnode（rootのstreet）だけ、
  `later`はそれ以外のnodeだけ。未設定なら製品と同じ。`turn_srp`の`1`はN1の結果（380 → 540反復）と一致した。
- 手順（[`scripts/run_tree.sh`](scripts/run_tree.sh)）: 既定のDCFRを、0.1% pot以下になった最初の評価点の2倍の反復まで回す。
  同じ反復数だけinstantを回す。どちらも厳密な評価（`Solver::evaluate`）で、評価間隔は表のとおり。
- 木（configは[`scripts/make_configs.py`](scripts/make_configs.py)が書く）:
  - turnから始まる3-bet・4-bet pot: 同梱の`flop_3bp`・`flop_4bp`と`t11_flop2`のrange・turn以降の木を、flopがcheck-checkで回った後のturnから始めたもの。
  - riverから始まる木: `turn_srp`・`turn_3bp`を、turnもcheck-checkで回った後のriver（9s）から始めたもの。
  - stackだけを変えた木（`_s25`など）: 同じrange・同じscriptでstackを変え、SPRだけを動かす。現実のspotではなく、切り分け用。
  - `t11_flop2`: flopから始まる3-bet pot（N1の2本とは別のboard・bet size）。
- SPRは（stack − Preflopで入れた額）÷ rootのpot。
- `flop_3bp`・`flop_4bp`・`t11_turn`は回し直さず、N1の`<木>.long.*.json`を使った（`t11_turn`は評価間隔20反復なので、
  反復数がN1の表と10ずれる）。
- 機械: 手元のWindows 11 PC（i7-10700KF、8 core / 16 thread、RAM 32 GB）。時間は測っていない。

```sh
E=experiments/p1-improve-2026-11; X=$E/instant-update-trees-20261110
python $X/scripts/make_configs.py
git apply $X/scripts/instant-update-streets-proto.patch
sh $E/tools/build_probe.sh p1_probe_n1b
git checkout -- crates
sh $X/scripts/run_tree.sh turn_srp $E/configs/turn_srp.toml 8 10          # 全node
sh $X/scripts/run_tree.sh turn_srp $E/configs/turn_srp.toml 8 10 root     # turnのnodeだけ
sh $X/scripts/run_tree.sh turn_srp $E/configs/turn_srp.toml 8 10 later    # riverのnodeだけ
sh $X/scripts/run_tree.sh river_srp $X/configs/river_srp.toml 8 1
sh $X/scripts/run_tree.sh turn_3bp $X/configs/turn_3bp.toml 8 10          # 他のturn木も同じ（8 thread、10反復ごと）
sh $X/scripts/run_tree.sh t11_flop2 $E/configs/t11_flop2.toml 16 10
EXT=4 sh $X/scripts/run_tree.sh flop1_s25 $X/configs/flop1_s25.toml 16 10
python $E/tools/summarize.py trees $X/results $E/instant-update-20261110/results
```

## 結果

終わった14本。「比」はinstant ÷ 既定で、1より小さければinstantが良い。「2倍の反復」は既定が0.1% potに届いた反復の2倍で、
その時点のexploitability（% pot）を比べる。

| 木 | root | pot | SPR | 手（BTN / BB） | 評価間隔 | 0.3% potまで（既定 → instant） | 比 | 0.1% potまで（既定 → instant） | 比 | 2倍の反復 | 既定 | instant | 比 | 1.5倍超の跳ね（既定） | 1.5倍超の跳ね（instant） |
|---|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| flop1_s25（stack 25 BB） | flop | SRP | 4.1 | 479 / 436 | 10 | 100 → 90 | 0.90 | 160 → 140 | 0.88 | 320 | 0.0213 | 0.0184 | 0.87 | 0 | 0 |
| flop_3bp（N1） | flop | 3-bet | 4.0 | 72 / 123 | 20 | 260 → 180 | 0.69 | 380 → 280 | 0.74 | 760 | 0.0160 | 0.0092 | 0.57 | 0 | 0 |
| t11_flop2 | flop | 3-bet | 4.0 | 81 / 115 | 10 | 140 → 100 | 0.71 | 220 → 160 | 0.73 | 440 | 0.0243 | 0.0181 | 0.75 | 0 | 0 |
| flop_4bp（N1） | flop | 4-bet | 1.6 | 41 / 32 | 10 | 70 → 60 | 0.86 | 110 → 90 | 0.82 | 220 | 0.0225 | 0.0139 | 0.62 | 0 | 0 |
| turn_srp（N1） | turn | SRP | 17.7 | 469 / 431 | 10 | 230 → 300 | 1.30 | 380 → 540 | 1.42 | 760 | 0.0289 | 0.0564 | 1.95 | 0 | 0 |
| t11_turn（N1） | turn | SRP | 17.7 | 469 / 431 | 20 | 380 → 720 | 1.89 | 660 → 1,160 | 1.76 | 1,320 | 0.0336 | 0.0809 | 2.41 | 0 | 1（380→400） |
| turn_3bp_s200（stack 200 BB） | turn | 3-bet | 8.4 | 71 / 123 | 10 | 210 → 210 | 1.00 | 340 → 390 | 1.15 | 680 | 0.0291 | 0.0319 | 1.10 | 0 | 0 |
| turn_srp_s25（stack 25 BB） | turn | SRP | 4.1 | 469 / 431 | 10 | 110 → 120 | 1.09 | 200 → 200 | 1.00 | 400 | 0.0299 | 0.0313 | 1.05 | 0 | 0 |
| turn_3bp | turn | 3-bet | 4.0 | 71 / 123 | 10 | 230 → 130 | 0.57 | 350 → 230 | 0.66 | 700 | 0.0158 | 0.0119 | 0.75 | 0 | 0 |
| t11_turn_3bp | turn | 3-bet | 4.0 | 81 / 115 | 10 | 80 → 80 | 1.00 | 150 → 150 | 1.00 | 300 | 0.0359 | 0.0225 | 0.63 | 0 | 0 |
| turn_srp_s11（stack 11 BB） | turn | SRP | 1.5 | 469 / 431 | 10 | 110 → 80 | 0.73 | 200 → 140 | 0.70 | 400 | 0.0240 | 0.0208 | 0.87 | 0 | 0 |
| turn_4bp | turn | 4-bet | 1.6 | 41 / 32 | 10 | 40 → 40 | 1.00 | 70 → 60 | 0.86 | 140 | 0.0116 | 0.0085 | 0.74 | 0 | 0 |
| river_srp | river | SRP | 17.7 | 441 / 407 | 1 | 127 → 195 | 1.54 | 206 → 303 | 1.47 | 412 | 0.0325 | 0.0516 | 1.59 | 3（31→32、39→40、41→42） | 4（うち5% pot以下は49→50） |
| river_3bp | river | 3-bet | 4.0 | 71 / 117 | 1 | 115 → 102 | 0.89 | 208 → 194 | 0.93 | 416 | 0.0329 | 0.0287 | 0.87 | 1 | 1 |

同じ14本をSPRの順に並べたもの（0.1% potまでの反復の比 / 2倍の反復でのexploitabilityの比）。

| SPR | 木（root・pot） | 反復の比 | 2倍の反復での比 |
|---:|---|---:|---:|
| 17.7 | t11_turn（turn・SRP） | 1.76 | 2.41 |
| 17.7 | river_srp（river・SRP） | 1.47 | 1.59 |
| 17.7 | turn_srp（turn・SRP） | 1.42 | 1.95 |
| 8.4 | turn_3bp_s200（turn・3-bet） | 1.15 | 1.10 |
| 4.1 | turn_srp_s25（turn・SRP） | 1.00 | 1.05 |
| 4.1 | flop1_s25（flop・SRP） | 0.88 | 0.87 |
| 4.0 | t11_turn_3bp（turn・3-bet） | 1.00 | 0.63 |
| 4.0 | river_3bp（river・3-bet） | 0.93 | 0.87 |
| 4.0 | flop_3bp（flop・3-bet） | 0.74 | 0.57 |
| 4.0 | t11_flop2（flop・3-bet） | 0.73 | 0.75 |
| 4.0 | turn_3bp（turn・3-bet） | 0.66 | 0.75 |
| 1.6 | turn_4bp（turn・4-bet） | 0.86 | 0.74 |
| 1.6 | flop_4bp（flop・4-bet） | 0.82 | 0.62 |
| 1.5 | turn_srp_s11（turn・SRP） | 0.70 | 0.87 |

`turn_srp`でinstantをかける場所を分けたもの（760反復まで）。

| instantをかける場所 | 0.3% potまで | 0.1% potまで | 反復760（% pot） | 既定比 | 1.5倍超の跳ね |
|---|---:|---:|---:|---:|---|
| なし（既定） | 230 | 380 | 0.0289 | 1.00 | 0 |
| turnのnodeだけ | 240 | 400 | 0.0311 | 1.07 | 0 |
| riverのnodeだけ | 260 | 450 | 0.0415 | 1.44 | 0 |
| 全node | 300 | 540 | 0.0564 | 1.95 | 0 |

## 実行していないもの

中止のため、次は測っていない。

- **flopから始まるsingle-raised potのSPR 17.7**: `flop1`（既定を反復50まで回したところで止め、結果は残していない）、
  `flop1_jt8`（別のboard）。`srp_single`は同梱の`flop_srp`と同じ木なので、もともと対象外。
- stackだけを変えた残り: `turn_srp_s50`、`turn_3bp_s50`・`_s400`、`turn_4bp_s200`・`_s400`、`river_srp_s50`・`_s25`・`_s11`、
  `river_3bp_s50`・`_s200`・`_s400`。SPRとrangeの寄与を分けるためのもの。
- all-inのsizeを外した木: `turn_srp_noallin`、`river_srp_noallin`。効いているのがSPRそのものか、
  potに対して大きいall-inがあることかを分けるためのもの。
- `flop_srp`、1反復の時間、受入機での計測。

これらのconfigは[`configs/`](configs/)に置いてあるが、結果は無い。

## 読み方の注意

- 反復数は評価間隔（1・10・20反復）でしか分からない。跳ねの数は評価間隔に依る（riverの2本だけ1反復ごと）。
- N1で触れた`flop_3bp`の既定の跳ね（反復120 → 140、0.82 → 1.21% pot）は1.48倍で、1.5倍の基準には掛からない。
- stackを変えた木は、Preflopのrangeがそのstackのものではない。切り分け用で、その木自体の結果に意味は無い。
- 傾向は14本からの読み取りで、SPRと一緒に動くもの（木の大きさ、all-inの大きさ、rangeの広さ）を分け切っていない。

## 保存物

- [`scripts/instant-update-streets-proto.patch`](scripts/instant-update-streets-proto.patch): 試作の差分（`4ffb4eee`の`crates/`に当たる）。
- [`scripts/run_tree.sh`](scripts/run_tree.sh): 1本の木の手順。[`scripts/make_configs.py`](scripts/make_configs.py): configを書く。
- [`configs/`](configs/): この実験で足した木（実行していないものを含む）。
- [`results/`](results/): `<木>.default.json`・`<木>.instant.json`（`turn_srp`は`instant-root`・`instant-later`も）とlog、
  木の大きさの`storage.jsonl`。
- [`manifest.json`](manifest.json): source revision、toolchain、probe・patch・configのSHA-256、コマンド。
