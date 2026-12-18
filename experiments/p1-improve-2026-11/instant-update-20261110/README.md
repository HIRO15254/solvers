# N1: Instant update の試作（2026-11-10）

[改善案の調査](../../../docs/research/2026-11-10-p1-improvement-survey.jp.md)のA1。更新するseatのnodeで、regretを更新した直後の戦略で
親へ返す値を計算し直す（[Li et al. 2019](https://realworld-sdm.github.io/paper/27.pdf)）。既定のDCFRに足して、
0.3%・0.1% potまでの反復数と1反復の時間を測る。

**これは試作で、mergeしない。** 製品crateはcommitで変えていない。差分は
[`scripts/instant-update-proto.patch`](scripts/instant-update-proto.patch)にある。

再現状態: **verified**（手元で2秒〜約6分。patchを当ててbuildする）。

## 結論

- **結果は木で分かれた。flopから始まる2本は速くなり、turnから始まる2本は遅くなった。**
  0.1% potまでの反復は、`flop_4bp` 110 → 90（0.82倍）、`flop_3bp` 380 → 280（0.74倍）、
  `turn_srp` 380 → 540（1.42倍）、`t11_turn` 650 → 1,150（1.77倍）。0.3% potでも向きは同じ（0.86・0.69倍、1.30・1.92倍）。
- 差は0.1% potの先でも続く。既定が0.1% potに届く反復の2倍まで回すと、同じ反復でのexploitabilityは
  flopの2本でinstantが既定の0.62・0.57倍、turnの2本で1.95・2.41倍。
- 1反復の時間は手元で1.02〜1.06倍（**手元の値で、速度の採否の証拠ではない**）。調査の見込み（1割前後）より小さい。
  反復数と掛けると、手元ではflopの2本が0.78〜0.87倍、turnの2本が1.45〜1.80倍。
- exploitabilityは途中で跳ねることがある。`t11_turn`のinstantは反復380 → 400で0.39% → 2.11%へ上がってから下がり直し、
  既定のDCFRは`flop_3bp`の反復120 → 140で0.82% → 1.21%へ上がる（instantには無い）。跳ねの時期は小さな違いで動く
  （[N2](../reach-threshold-20261110/README.md)では閾値1e-6で`flop_3bp`の跳ねが反復380〜420へ移った）ので、
  「0.1% potまでの反復数」1つで比べた差には、跳ねの有無が混ざっている。上の2倍までの比較は、跳ねを過ぎた後でも向きが同じことを示す。
- 試作の確認として、同じ`turn_srp`をvanilla CFRで解くと、instantは1,000反復まで一貫して既定より低い（1,000反復で0.68%対0.94% pot）。
  CFR+では前半が低く、600反復から先は高い（1,000反復で0.113%対0.093%）。論文の主張（CFR系に足すと速くなる）は
  vanilla CFRでは再現し、割引が強いほど効果が消える向きである。
- 含意: 既定として入れる根拠はこの4本では出ない。flop木で反復が2〜3割減り、その先でもexploitabilityが4割前後低いのは
  無視できないが、turn木では逆に4〜8割増える。なぜ木で向きが変わるかは分かっていない。木の種類で切り替える、
  DCFRの係数を合わせ直す、といった先は設計判断が要るので、ここでは進めていない。
  flop木での利得が`flop_srp`など大きい木でも出るかは未確認である。

## 方法

- source: `28002dcb`に下のpatchを当てたもの（patchは`crates/hu-engine/src/solver.rs`と`solver/batch.rs`の2 file、41行の追加）。
- 規則（論文の式1〜6）。更新するseatのnodeで、
  1. 子の値`v(a)`と、passで使った戦略`σ_t`から`v̂ = Σ_a σ_t(a) v(a)`を作り、瞬間regret`r(a) = v(a) − v̂`でregretを更新する（製品と同じ）。
  2. 更新したregretからregret matchingで`σ_{t+1}`を作り、親へ返す値を`Σ_a σ_{t+1}(a) v(a)`にする（製品は`v̂`を返す）。
  3. 戦略和へ足すのは製品と同じ`自身の到達 × σ_t`。相手のnode・chance・終端は変えない。
- 試作は環境変数`SOLVERS_P1_INSTANT=1`で切り替える。未設定なら製品と同じで、`turn_srp`の評価点が既存の計測とbit一致することを確かめた。
  再帰のpassと、chanceを含まない部分木のbatch passの両方に入れた。node lockがあるnodeでは働かない（この計測では使っていない）。
  `σ_{t+1}`のためにregret matchingが更新nodeごとに1回増える。追加の記憶は要らない。
- 比較は同じbinaryで環境変数だけを変えた。既定のDCFR・f32 storage、厳密な評価（`Solver::evaluate`）。
  評価間隔は`turn_srp`・`t11_turn`・`flop_4bp`が10反復、`flop_3bp`が20反復。
- 1反復の時間は、評価を挟まない固定長のrun（`turn_srp` 500、`t11_turn` 400、`flop_4bp` 150、`flop_3bp` 100反復）を
  既定・instantの順で2回ずつ回した`stepSecs ÷ 反復`の平均。
- 機械: 手元のWindows 11 PC（i7-10700KF、8 core / 16 thread、RAM 32 GB）。Rust 1.97.0、`target-cpu=native`。

```sh
git apply experiments/p1-improve-2026-11/instant-update-20261110/scripts/instant-update-proto.patch
sh experiments/p1-improve-2026-11/tools/build_probe.sh p1_probe_n1
git checkout -- crates
E=experiments/p1-improve-2026-11; X=$E/instant-update-20261110; R=$X/results; B=./target/release/p1_probe_n1.exe
# 木ごとに SOLVERS_P1_INSTANT=0 と 1（.default / .instant）
SOLVERS_P1_INSTANT=1 $B run $E/configs/turn_srp.toml --threads 8 --every 10 --beyond 1 --json $R/turn_srp.instant.json
SOLVERS_P1_INSTANT=1 $B run $E/configs/t11_turn.toml --threads 16 --every 10 --beyond 1 --max-iters 3000 --json $R/t11_turn.instant.json
SOLVERS_P1_INSTANT=1 $B run examples/hu-postflop/flop_4bp.toml --threads 16 --every 10 --beyond 1 --max-iters 600 --json $R/flop_4bp.instant.json
SOLVERS_P1_INSTANT=1 $B run examples/hu-postflop/flop_3bp.toml --threads 16 --every 20 --beyond 1 --max-iters 1200 --json $R/flop_3bp.instant.json
# 既定の0.1% potの反復の2倍まで（.long.default / .long.instant。760・1320・220・760反復）
SOLVERS_P1_INSTANT=1 $B run examples/hu-postflop/flop_3bp.toml --threads 16 --every 20 --max-iters 760 --beyond 1000 --json $R/flop_3bp.long.instant.json
# 時間（2回ずつ）
SOLVERS_P1_INSTANT=1 $B run examples/hu-postflop/flop_3bp.toml --threads 16 --every 100000 --max-iters 100 --json $R/flop_3bp.time1.instant.json
# 試作の確認（vanilla CFR・CFR+）
SOLVERS_P1_INSTANT=1 $B run $X/configs/turn_srp_vanilla.toml --threads 8 --every 50 --max-iters 1000 --json $R/turn_srp_vanilla.instant.json
python $E/tools/summarize.py instant $R
```

## 結果

0.3%・0.1% potまでの反復と1反復の時間。

| 木 | 0.3% potまでの反復（既定 → instant） | 比 | 0.1% potまでの反復（既定 → instant） | 比 | 1反復の時間（手元、既定 → instant） | 比 |
|---|---:|---:|---:|---:|---:|---:|
| turn_srp | 230 → 300 | 1.30 | 380 → 540 | 1.42 | 3.96 ms → 4.04 ms | 1.020 |
| t11_turn | 370 → 710 | 1.92 | 650 → 1,150 | 1.77 | 25.91 ms → 26.37 ms | 1.018 |
| flop_4bp | 70 → 60 | 0.86 | 110 → 90 | 0.82 | 26.41 ms → 28.11 ms | 1.064 |
| flop_3bp | 260 → 180 | 0.69 | 380 → 280 | 0.74 | 284.79 ms → 299.80 ms | 1.053 |

既定が0.1% potに届く反復の2倍まで回した時のexploitability（% pot）。`t11_turn`はここだけ評価間隔が20反復。

| 木 | 反復 | 既定 | instant | 比 | 途中で1.2倍以上に跳ねた評価点（既定 / instant） |
|---|---:|---:|---:|---:|---|
| turn_srp | 760 | 0.0289 | 0.0564 | 1.95 | なし / なし |
| t11_turn | 1,320 | 0.0336 | 0.0809 | 2.41 | なし / 380→400反復 0.39→2.11 |
| flop_4bp | 220 | 0.0225 | 0.0139 | 0.62 | なし / なし |
| flop_3bp | 760 | 0.0160 | 0.0092 | 0.57 | 120→140反復 0.82→1.21 / なし |

exploitabilityの推移（% pot、instantが0.1% potに届くまで）。

### turn_srp

| 反復 | 30 | 60 | 90 | 120 | 150 | 180 | 210 | 240 | 270 | 300 | 330 | 360 | 380 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 既定 | 17.0497 | 5.7489 | 2.5169 | 1.2355 | 0.6853 | 0.4641 | 0.3305 | 0.2554 | 0.1981 | 0.1597 | 0.1312 | 0.1098 | 0.0972 |
| instant | 36.0922 | 8.3275 | 3.3557 | 1.8083 | 1.1465 | 0.7806 | 0.5734 | 0.4315 | 0.3520 | 0.2970 | 0.2512 | 0.2189 | 0.1981 |

instantの続き: 400反復 0.1803、420反復 0.1655、440反復 0.1516、460反復 0.1382、480反復 0.1261、500反復 0.1160、520反復 0.1070、540反復 0.0986

### t11_turn

| 反復 | 50 | 100 | 150 | 200 | 250 | 300 | 350 | 400 | 450 | 500 | 550 | 600 | 650 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 既定 | 10.4820 | 3.0641 | 1.3010 | 0.7946 | 0.6015 | 0.4122 | 0.3192 | 0.2423 | 0.1938 | 0.1563 | 0.1314 | 0.1119 | 0.0976 |
| instant | 18.6949 | 3.9037 | 2.0645 | 1.2440 | 0.8686 | 0.6176 | 0.4509 | 2.1127 | 1.4991 | 0.9607 | 0.6459 | 0.4657 | 0.3639 |

instantの続き: 730反復 0.2712、810反復 0.2114、890反復 0.1687、970反復 0.1401、1050反復 0.1176、1130反復 0.1027、1150反復 0.0998

### flop_4bp

| 反復 | 10 | 20 | 30 | 40 | 50 | 60 | 70 | 80 | 90 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 既定 | 14.5494 | 4.0307 | 1.6694 | 0.7458 | 0.4773 | 0.3457 | 0.2647 | 0.1904 | 0.1438 |
| instant | 12.8187 | 2.2345 | 1.0017 | 0.5197 | 0.3578 | 0.2863 | 0.1730 | 0.1202 | 0.0973 |

### flop_3bp

| 反復 | 20 | 40 | 60 | 80 | 100 | 120 | 140 | 160 | 180 | 200 | 220 | 240 | 260 | 280 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 既定 | 15.1241 | 5.0515 | 2.7980 | 1.4321 | 0.8475 | 0.8173 | 1.2104 | 1.0107 | 0.7322 | 0.5154 | 0.3975 | 0.3135 | 0.2564 | 0.2098 |
| instant | 13.3114 | 3.4068 | 2.0834 | 1.1555 | 0.6964 | 0.4654 | 0.3818 | 0.3052 | 0.2473 | 0.2036 | 0.1688 | 0.1401 | 0.1158 | 0.0971 |

### 試作の確認（turn_srp、% pot）

| 反復 | 100 | 200 | 400 | 600 | 800 | 1000 |
|---|---:|---:|---:|---:|---:|---:|
| vanilla CFR・既定 | 8.9062 | 4.4919 | 2.3063 | 1.5434 | 1.1647 | 0.9354 |
| vanilla CFR・instant | 6.2896 | 3.1821 | 1.6305 | 1.1053 | 0.8386 | 0.6803 |
| CFR+・既定 | 2.9167 | 1.1344 | 0.3904 | 0.2045 | 0.1304 | 0.0928 |
| CFR+・instant | 2.0519 | 0.8027 | 0.3326 | 0.2061 | 0.1464 | 0.1128 |

## 読み方の注意

- 反復数は評価点の間隔（10または20反復）でしか分からない。
- 時間は手元の2回の平均で、差は2〜6%と小さい。受入機での計測はしていない。
- DCFRの係数は既定（α 1.25・β 0.5・γ 4）のままである。instantに合わせた係数は探していない。
- 試作はunit testを足していない。既存のtestは環境変数が未設定なら影響を受けない。

## 保存物

- [`scripts/instant-update-proto.patch`](scripts/instant-update-proto.patch): 試作の差分（`28002dcb`の`crates/`に当たる）。
- [`configs/`](configs/): 試作の確認に使った`turn_srp`のvanilla CFR・CFR+版。
- [`results/`](results/): `<木>.default.json`・`<木>.instant.json`（0.1% potまで）、`<木>.long.*.json`（2倍まで）、`<木>.time{1,2}.*.json`（時間）、`turn_srp_{vanilla,cfr-plus}.*.json`（試作の確認）とlog。
- [`manifest.json`](manifest.json): source revision、toolchain、probe・patch・configのSHA-256、コマンド。
