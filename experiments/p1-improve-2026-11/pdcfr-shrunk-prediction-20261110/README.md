# M6: 予測を縮めたPDCFR+（2026-11-10）

[改善案の調査](../../../docs/research/2026-11-10-p1-improvement-survey.jp.md)のA2。PDCFR+は
[2026-10-07の試作](../../p1-perf-2026-10/dcfr-pdcfr-20261007/README.md)でDCFRより遅かった（Turn 1,760対730、3-bet potのFlop 460対210）。
予測（直前の瞬間regret）の重みを1から1/2・1/3へ縮めると速くなるかを、0.1% potまでの反復数で測る。

再現状態: **verified**（10本とも手元で10〜75秒）。

## 結論

- **予測は縮めるほど速く、重み0（予測なし）が最も速い。それでも既定のDCFRより遅い。**
  0.1% potまでの反復は、Turnで既定のDCFR 650に対し重み0・1/3・1/2・1が1,050・1,210・1,340・1,780（1.62・1.86・2.06・2.74倍）、
  3-bet potのFlopで220に対し300・330・400・460（1.36・1.50・1.82・2.09倍）。
- 0.3% potまでの反復でも順序は同じ（Turn 370対510・540・590・790、Flop 140対170・180・200・260）。
- 重み1は記録を再現した（Turn 1,780対記録1,760、Flop 460対記録460）。
- 重み0はPDCFR+のscheduleだけを使うDCFR+にあたる。これが既定のDCFRに届かないので、遅さの主因は予測ではなくscheduleの側
  （負のregretを0で切る、α 2.3・γ 5）にあり、予測はそこへさらに遅さを足している。
- 含意: A2（予測を縮めたPDCFR+）は、この2本では既定のDCFRに対して利点がない。storageも1要素あたり12 byteで、f32の8 byteより大きい。
  予測の重みをこれ以上細かく探す意味は薄い。

## 方法

- source: `d0dcdf53`（製品codeは`origin/main` `d881007b`と同じ。`crates/`は変更していない）。
- 計測は[`p1_probe`](../tools/p1_probe.rs)の`pdcfr`。製品のsolver（`hu_engine::Solver`）に、probeの中で定義したstorageと
  scheduleを渡す。意味は10-07の試作（`pdcfr-proto-d9c35f6.patch`）と同じにした。
  - 現在の戦略: `σ ∝ max(0, w_t · R + λ · m)`。Rは累積regret、mは直前の反復の瞬間regret、λが予測の重み。
  - 更新: `R ← max(0, w_t · R + r)`、`m ← r`。rはその反復の瞬間regret。
  - 割引: `w_t = s^α / (s^α + 1)`（s = t − 1）、平均戦略は`(s / (s + 1))^γ`。α 2.3、γ 5（試作と同じ）。
  - λ = 1が試作のPDCFR+、λ = 0が予測なし。storageはf32のarena 3本（R・m・戦略和）で1要素12 byte。
- 比較の既定のDCFR（α 1.25・β 0.5・γ 4、`pow4_reset = false`）は同じprobeの`run`で同じ評価間隔で解いた。
- 反復数は、10反復ごとの厳密な評価で平均戦略が最初に0.3% pot・0.1% pot以下になった評価点。
  記録の値は評価点の間を補間しているので、10反復以内の差は区別できない。記録の既定のDCFR（730・210）は当時の既定
  （α 1.5・β 0・γ 3）の値で、今の既定とは異なる。
- 木: `configs/t11_turn.toml`（Turn）と`configs/t11_flop2.toml`（3-bet potのFlop）。10-07のT11と同じ木を現行のInput構文へ
  書き直したもの。
- 機械: 手元のWindows 11 PC（i7-10700KF、8 core / 16 thread、RAM 32 GB）。Rust 1.97.0、`target-cpu=native`。16 threads。

```sh
sh experiments/p1-improve-2026-11/tools/build_probe.sh
E=experiments/p1-improve-2026-11; R=$E/pdcfr-shrunk-prediction-20261110/results
for l in 0 0.3333333 0.5 1; do
  ./target/release/p1_probe.exe pdcfr $E/configs/t11_turn.toml --lambda $l --threads 16 --every 10 --max-iters 4000 --json $R/t11_turn.l$l.json
  ./target/release/p1_probe.exe pdcfr $E/configs/t11_flop2.toml --lambda $l --threads 16 --every 10 --max-iters 1500 --json $R/t11_flop2.l$l.json
done
./target/release/p1_probe.exe run $E/configs/t11_turn.toml --threads 16 --every 10 --beyond 1 --json $R/t11_turn.dcfr.json
./target/release/p1_probe.exe run $E/configs/t11_flop2.toml --threads 16 --every 10 --beyond 1 --json $R/t11_flop2.dcfr.json
python $E/tools/summarize.py pdcfr $R/*.json
```

## 結果

### t11_turn

| 方法 | 予測の重み | 0.3% potまでの反復 | 0.1% potまでの反復 | 既定のDCFR比（0.1% pot） |
|---|---:|---:|---:|---:|
| 既定のDCFR（α 1.25・β 0.5・γ 4） | なし | 370 | 650 | 1.00 |
| PDCFR+（α 2.3・γ 5） | 0 | 510 | 1,050 | 1.62 |
| PDCFR+（α 2.3・γ 5） | 0.333 | 540 | 1,210 | 1.86 |
| PDCFR+（α 2.3・γ 5） | 0.5 | 590 | 1,340 | 2.06 |
| PDCFR+（α 2.3・γ 5） | 1 | 790 | 1,780 | 2.74 |

### t11_flop2

| 方法 | 予測の重み | 0.3% potまでの反復 | 0.1% potまでの反復 | 既定のDCFR比（0.1% pot） |
|---|---:|---:|---:|---:|
| 既定のDCFR（α 1.25・β 0.5・γ 4） | なし | 140 | 220 | 1.00 |
| PDCFR+（α 2.3・γ 5） | 0 | 170 | 300 | 1.36 |
| PDCFR+（α 2.3・γ 5） | 0.333 | 180 | 330 | 1.50 |
| PDCFR+（α 2.3・γ 5） | 0.5 | 200 | 400 | 1.82 |
| PDCFR+（α 2.3・γ 5） | 1 | 260 | 460 | 2.09 |

## 読み方の注意

- 比べたのは反復数だけである。1反復の時間は、probeのstorage（arena 3本、最適化していない）と製品のstorageで異なるので比べていない。
- α・γは試作の値に固定した。λごとにα・γを合わせ直せば差は縮まる可能性があるが、試していない。
  10-07の記録では、同じ係数で予測を外したDCFR（α 2.3・β −20・γ 5）がTurnで1,080反復で、ここのλ = 0（1,050）と近い。
- 木は2本だけで、どちらも10-07と同じである。

## 保存物

- [`results/`](results/): 木 × λごとのJSON（評価点ごとのexploitability）とlog。`*.dcfr.*`は既定のDCFR。
- [`manifest.json`](manifest.json): source revision、toolchain、probeとconfigのSHA-256、コマンド。
