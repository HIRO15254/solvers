# M3: BR利得のstreet別・line別の内訳（2026-11-10）

[改善案の調査](../../../docs/research/2026-11-10-p1-improvement-survey.jp.md)のE5。平均戦略に対する厳密なBR利得
（exploitabilityの中身）が木のどこで生じているかを測る。A6・B3・E1の見込みを決めるための計測である。

再現状態: **verified**（5本とも手元で数秒〜約2分）。

## 結論

- **局所利得の和は報告されるexploitabilityと一致する。** 全10件でseat別の差は相対2.1e-5以下
  （絶対値で最大9.2e-7 BB）。
- **flop木では、storageの0.01%以下しか持たないflopのnodeがNashConvの42〜56%を占める。**
  turnが21〜26%、riverが23〜33%。riverはstorageの98.4〜99.4%を持つが、利得では3分の1以下である。
- 0.3% → 0.1% potと進むと、flopの割合が下がりriverの割合が上がる（flop 44〜56% → 42〜46%、river 23〜30% → 31〜33%）。
- turn木ではriverが58〜76%。
- lineへの集中は強い。flop木では、seat×flopのlineの上位3件でNashConvの45〜76%、上位10件で82〜98%。
  `flop_3bp`の0.1% potでは、bet 12.6にcallした後のturn・river（両seat）とそのbetに面するflopのnodeだけで76%になる。
- 含意: 上位streetの精度を上げる案（B3のflop・turnをf32に保つ、A6・E1のように上位streetへ計算を寄せる）は、
  利得の出どころと合っている。riverの記憶を削る案は、riverの利得（23〜33%）を増やさない範囲なら全体への影響が小さい。
  ただしこの内訳は「どこを直せば利得が減るか」を直接は示さない（上位のnodeの利得は下位の戦略の誤差にも依存する）。

## 方法

- source: `5ee2352d`（製品codeは`3b0b3042`＝`origin/main` `d881007b`と同じ）。
- 計測は[`p1_probe`](../tools/p1_probe.rs)の`run --brsplit`。既定のDCFR・f32 storageで解き、平均戦略が0.3% pot以下・
  0.1% pot以下に最初になった評価点で内訳を取る。
- seat pのaction node nの局所利得を
  `chanceの重み × Σ_h 自身の到達[h] × ( max_a BR_a[h] − Σ_a σ[a,h] BR_a[h] )` と定義する。
  `BR_a[h]`は、相手が平均戦略、pがそのnodeより下で最適応答した時のaction aの値、σはpの平均戦略、
  自身の到達はpの平均戦略による到達（rootのrangeから）。これを全nodeで足すと`BR(root) − EV(root)`になる
  （各nodeで「ここから下は最適、ここは平均」と「ここも最適」の差を取るので、上から順に打ち消し合う）。
- 値の計算は製品の評価と同じ終端評価（`TerminalEvaluator::eval`）を使い、probeの中で木を1回走査する。
  和が製品の`Solver::evaluate`のseat別利得と一致することを毎回確かめた（下の表の右端）。
- lineは開始streetの行動列。開始streetのnode自身は`@`+そこまでの行動、後のstreetのnodeは最初のchance nodeまでの
  行動列に入れた（例: `r12.6c`はbet 12.6にcallした後のturn・river、`@r12.6`はそのbetに面したflopのnode）。
- 機械: 手元のWindows 11 PC（i7-10700KF、8 core / 16 thread、RAM 32 GB）。Rust 1.97.0、`target-cpu=native`。

```sh
sh experiments/p1-improve-2026-11/tools/build_probe.sh
E=experiments/p1-improve-2026-11; R=$E/br-gain-split-20261110/results
./target/release/p1_probe.exe run $E/configs/turn_srp.toml --threads 8 --every 10 --beyond 1 --brsplit --json $R/turn_srp.json
./target/release/p1_probe.exe run $E/configs/t11_turn.toml --threads 16 --every 20 --beyond 1 --brsplit --json $R/t11_turn.json
./target/release/p1_probe.exe run examples/hu-postflop/flop_4bp.toml --threads 16 --every 10 --beyond 1 --brsplit --json $R/flop_4bp.json
./target/release/p1_probe.exe run $E/configs/t11_flop2.toml --threads 16 --every 10 --beyond 1 --brsplit --json $R/t11_flop2.json
./target/release/p1_probe.exe run examples/hu-postflop/flop_3bp.toml --threads 16 --every 20 --beyond 1 --brsplit --json $R/flop_3bp.json
python $E/tools/summarize.py brsplit-compact $R/turn_srp.json $R/t11_turn.json $R/flop_4bp.json $R/t11_flop2.json $R/flop_3bp.json
python $E/tools/summarize.py brsplit $R/flop_3bp.json
```

## 結果

### streetごとの割合（両seatの利得の和＝NashConvに対する割合）

| 木 | 停止 | 反復 | flop | turn | river | OOP | IP | 和−報告値（相対、最大） |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| turn_srp | 0.3% pot | 230 | – | 25.8% | 74.2% | 50.1% | 49.9% | 1.1e-06 |
| turn_srp | 0.1% pot | 380 | – | 23.6% | 76.4% | 50.3% | 49.7% | 3.4e-06 |
| t11_turn | 0.3% pot | 380 | – | 42.1% | 57.9% | 47.4% | 52.6% | 1.7e-06 |
| t11_turn | 0.1% pot | 660 | – | 35.5% | 64.5% | 48.8% | 51.2% | 3.7e-06 |
| flop_4bp | 0.3% pot | 70 | 55.7% | 20.9% | 23.4% | 52.0% | 48.0% | 3.6e-06 |
| flop_4bp | 0.1% pot | 110 | 46.0% | 22.4% | 31.6% | 50.7% | 49.3% | 2.1e-05 |
| t11_flop2 | 0.3% pot | 140 | 51.4% | 22.9% | 25.7% | 64.3% | 35.7% | 1.2e-06 |
| t11_flop2 | 0.1% pot | 220 | 43.9% | 24.8% | 31.3% | 61.3% | 38.7% | 2.5e-06 |
| flop_3bp | 0.3% pot | 260 | 43.9% | 25.7% | 30.5% | 47.6% | 52.4% | 3.7e-06 |
| flop_3bp | 0.1% pot | 380 | 41.6% | 25.6% | 32.8% | 53.6% | 46.4% | 3.6e-06 |

storage要素の割合（[M1](../storage-by-street-20261110/README.md)）と並べると:

| 木 | street | storage要素 | NashConv（0.1% pot） |
|---|---|---:|---:|
| flop_4bp | flop / turn / river | 0.01% / 1.59% / 98.40% | 46.0% / 22.4% / 31.6% |
| t11_flop2 | flop / turn / river | 0.01% / 0.99% / 99.00% | 43.9% / 24.8% / 31.3% |
| flop_3bp | flop / turn / river | 0.00% / 0.61% / 99.39% | 41.6% / 25.6% / 32.8% |

### lineへの集中

「席×line」は、seatごと・開始streetのlineごとに利得を足した1件。

| 木 | 停止 | 席×lineの数 | 最大の1件 | 上位3件 | 上位10件 |
|---|---|---:|---|---:|---:|
| turn_srp | 0.3% pot | 32 | OOP `xx` 28.4% | 61.6% | 88.8% |
| turn_srp | 0.1% pot | 32 | OOP `xx` 27.4% | 59.8% | 90.6% |
| t11_turn | 0.3% pot | 72 | IP `@x` 25.7% | 59.0% | 88.8% |
| t11_turn | 0.1% pot | 72 | OOP `xx` 21.5% | 56.4% | 88.4% |
| flop_4bp | 0.3% pot | 30 | OOP `@` 24.4% | 57.9% | 96.4% |
| flop_4bp | 0.1% pot | 30 | IP `r6.305c` 28.0% | 70.1% | 97.9% |
| t11_flop2 | 0.3% pot | 28 | OOP `@` 26.5% | 46.2% | 81.6% |
| t11_flop2 | 0.1% pot | 28 | OOP `@` 21.4% | 44.9% | 81.8% |
| flop_3bp | 0.3% pot | 60 | OOP `r12.6c` 25.5% | 72.9% | 96.4% |
| flop_3bp | 0.1% pot | 60 | OOP `r12.6c` 31.4% | 75.6% | 98.4% |

### `flop_3bp`、0.1% pot（380反復）の上位

局所利得の和 0.021629038 / 0.018714540 BB、報告値 0.021629082 / 0.018714473 BB。

| 席 | line | 利得 BB | 割合 | flop | turn | river |
|---|---|---:|---:|---:|---:|---:|
| OOP | `r12.6c` | 0.012671 | 31.4% | 0.000000 | 0.005613 | 0.007058 |
| IP | `r12.6c` | 0.009460 | 23.4% | 0.000000 | 0.004178 | 0.005282 |
| IP | `@r12.6` | 0.008354 | 20.7% | 0.008354 | 0.000000 | 0.000000 |
| OOP | `@` | 0.007563 | 18.7% | 0.007563 | 0.000000 | 0.000000 |
| OOP | `r4.5c` | 0.000458 | 1.1% | 0.000000 | 0.000112 | 0.000346 |
| OOP | `@r12.6r36.45` | 0.000418 | 1.0% | 0.000418 | 0.000000 | 0.000000 |
| IP | `@r4.5` | 0.000251 | 0.6% | 0.000251 | 0.000000 | 0.000000 |
| OOP | `r27.45c` | 0.000223 | 0.6% | 0.000000 | 0.000088 | 0.000135 |
| IP | `r4.5c` | 0.000189 | 0.5% | 0.000000 | 0.000072 | 0.000117 |
| OOP | `r4.5r20.25c` | 0.000119 | 0.3% | 0.000000 | 0.000042 | 0.000077 |

他の木と0.3% potの表は`python tools/summarize.py brsplit results/<木>.json`で出る
（JSONには上位40件とstreet別・seat別の全値がある）。

## 読み方の注意

- 利得は「そのnodeで平均戦略から最適応答へ替えた時の得」で、そのnodeより下は既に最適応答であるとして測る。
  したがって下位streetの利得は「下位だけ直した時の得」、上位streetの利得は「下位を直した上でさらに上位を直した時の得」
  にあたる。分け方はこの順序に依存し、別の順序（上位から直す）では割合が変わる。
- 内訳はfloat（f32）のvectorで計算しており、製品の評価との差（相対2e-5以下）はその丸めである。
- 内訳の計算は`flop_3bp`で1回0.8秒（手元、参考値）。製品へ入れる場合の費用の目安にはなるが、速度の証拠ではない。

## 保存物

- [`results/`](results/): 木ごとのJSON（`details[].brSplit`にseat別・street別・line別の利得と和の照合）とlog。
- [`manifest.json`](manifest.json): source revision、toolchain、probeとconfigのSHA-256、コマンド。
