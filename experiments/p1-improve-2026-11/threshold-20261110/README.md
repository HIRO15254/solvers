# M5: 小さい確率の切り捨て（2026-11-10）

[改善案の調査](../../../docs/research/2026-11-10-p1-improvement-survey.jp.md)のA7。解いた平均戦略で小さいaction確率を0にして
正規化し直すと、exploitabilityが下がるか（少なくとも上がらないか）を、厳密なBRで測る。

再現状態: **verified**（5本とも手元で2秒〜約2分）。

## 結論

- **切り捨てでexploitabilityは下がらない。** 5本 × 停止2点 × 閾値4つの40件のうち、下がったのは`flop_4bp`の0.3% pot停止の
  2件だけで、差は0.004% pot以下（0.2647 → 0.2611、0.2635）。残りの38件は上がった。
- 上がり方（切り捨てなしに対する倍率、5本の最小〜最大）:

  | 閾値 | 0.3% pot停止 | 0.1% pot停止 | 0.1% pot停止での増分（% pot） |
  |---|---:|---:|---:|
  | 0.5% | 0.99〜1.27倍 | 1.04〜1.71倍 | +0.004〜+0.067 |
  | 1% | 1.00〜1.78倍 | 1.19〜3.44倍 | +0.018〜+0.232 |
  | 2% | 1.06〜3.43倍 | 1.55〜7.55倍 | +0.048〜+0.623 |
  | 5% | 1.55〜11.0倍 | 2.42〜27.0倍 | +0.124〜+2.471 |

- 増分の絶対値は停止点によらずほぼ同じで、よく収束した解ほど相対的な悪化が大きい。0.1% potで止めた解は、閾値1%で
  5本とも0.1% potを超える（0.109〜0.328% pot）。閾値0.5%でも`flop_4bp`以外は0.1% potを超える。
- 悪化はturn木で大きく（`t11_turn`が最大）、flop木で小さい。
- 0でないが0.5%未満の確率は、戦略の全要素の23〜31%ある。5%未満は28〜42%。小さい確率は数が多く、消すと無視できない差になる。
- 含意: A7を「exploitabilityを下げる後処理」として採る根拠はない。出力を読みやすくする・小さくする目的で入れる場合は、
  上の増分が費用になる（閾値0.5%で+0.004〜0.07% pot）。入れるか、入れるなら報告するexploitabilityをどちらの戦略で測るかは
  判断が要るので、ここでは決めていない。

## 方法

- source: `d0dcdf53`（製品codeは`origin/main` `d881007b`と同じ）。
- 計測は[`p1_probe`](../tools/p1_probe.rs)の`run --threshold`。既定のDCFR・f32 storageで解き、平均戦略が0.3% pot以下・
  0.1% pot以下に最初になった評価点（[M3](../br-gain-split-20261110/README.md)と同じ反復）で止めた解を使う。
- 全nodeの全handで、平均戦略のaction確率が閾値未満のものを0にし、残りを和が1になるように割り直す。
  全actionが閾値未満のhandは最大のactionを1にする。閾値は0.5%・1%・2%・5%。
- 切り捨てた戦略を戦略和の位置へ書き、製品の厳密な評価（`Solver::evaluate`、f64の集計）でexploitabilityを測り、元へ戻す。
  CFRの状態は変えていない。
- 機械: 手元のWindows 11 PC（i7-10700KF、8 core / 16 thread、RAM 32 GB）。Rust 1.97.0、`target-cpu=native`。

```sh
sh experiments/p1-improve-2026-11/tools/build_probe.sh
E=experiments/p1-improve-2026-11; R=$E/threshold-20261110/results
./target/release/p1_probe.exe run $E/configs/turn_srp.toml --threads 8 --every 10 --beyond 1 --threshold --json $R/turn_srp.json
./target/release/p1_probe.exe run $E/configs/t11_turn.toml --threads 16 --every 20 --beyond 1 --threshold --json $R/t11_turn.json
./target/release/p1_probe.exe run examples/hu-postflop/flop_4bp.toml --threads 16 --every 10 --beyond 1 --threshold --json $R/flop_4bp.json
./target/release/p1_probe.exe run $E/configs/t11_flop2.toml --threads 16 --every 10 --beyond 1 --threshold --json $R/t11_flop2.json
./target/release/p1_probe.exe run examples/hu-postflop/flop_3bp.toml --threads 16 --every 20 --beyond 1 --threshold --json $R/flop_3bp.json
python $E/tools/summarize.py threshold $R/turn_srp.json $R/t11_turn.json $R/flop_4bp.json $R/t11_flop2.json $R/flop_3bp.json
```

## 結果

exploitability（% pot）。右端は、0でなかった確率のうち0にした要素の、戦略の全要素に対する割合。

| 木 | 停止 | 反復 | 切り捨てなし | 0.5% | 1% | 2% | 5% | 0にした要素（0.5% / 1% / 2% / 5%） |
|---|---|---:|---:|---:|---:|---:|---:|---|
| turn_srp | 0.3% pot | 230 | 0.2744 | 0.2799 | 0.3250 | 0.5843 | 2.1668 | 28.3% / 30.5% / 33.2% / 37.6% |
| turn_srp | 0.1% pot | 380 | 0.0972 | 0.1272 | 0.1910 | 0.4728 | 1.6829 | 30.0% / 32.1% / 34.5% / 38.4% |
| t11_turn | 0.3% pot | 380 | 0.2679 | 0.3394 | 0.4781 | 0.9189 | 2.9546 | 29.6% / 32.8% / 36.2% / 41.1% |
| t11_turn | 0.1% pot | 660 | 0.0952 | 0.1627 | 0.3277 | 0.7187 | 2.5658 | 30.8% / 33.8% / 37.1% / 41.7% |
| flop_4bp | 0.3% pot | 70 | 0.2647 | 0.2611 | 0.2635 | 0.2805 | 0.4111 | 24.5% / 26.0% / 27.4% / 29.3% |
| flop_4bp | 0.1% pot | 110 | 0.0877 | 0.0912 | 0.1094 | 0.1360 | 0.2120 | 25.1% / 26.5% / 27.9% / 29.8% |
| t11_flop2 | 0.3% pot | 140 | 0.2656 | 0.2670 | 0.2805 | 0.3189 | 0.6005 | 22.6% / 23.8% / 25.3% / 27.7% |
| t11_flop2 | 0.1% pot | 220 | 0.0967 | 0.1010 | 0.1146 | 0.1735 | 0.5165 | 23.5% / 24.7% / 26.1% / 28.3% |
| flop_3bp | 0.3% pot | 260 | 0.2564 | 0.2772 | 0.3464 | 0.5915 | 1.2571 | 23.6% / 25.4% / 27.6% / 31.3% |
| flop_3bp | 0.1% pot | 380 | 0.0897 | 0.1341 | 0.1508 | 0.3109 | 0.9700 | 24.8% / 26.5% / 28.5% / 32.0% |

## 読み方の注意

- 切り捨ては全nodeに一様にかけた。streetやnodeの到達で閾値を変える方法、切り捨てた後に解き直す方法（purificationの後の再solve）は
  試していない。
- 元の確率が厳密に0の要素は「0にした要素」に数えていない。

## 保存物

- [`results/`](results/): 木ごとのJSON（`details[].threshold`に閾値ごとのexploitability・seat別の利得・0にした要素数）とlog。
- [`manifest.json`](manifest.json): source revision、toolchain、probeとconfigのSHA-256、コマンド。
