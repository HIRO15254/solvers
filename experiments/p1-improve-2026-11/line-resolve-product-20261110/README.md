# 線の解き直しの製品経路（`freeze_upstream.line`、2026-11-10）

[N4 到達しない線の解き直し](../unreached-line-resolve-20261110/README.md)の続き。
N4は、製品のCLIで線を解き直すと2点が足りないことを示した。停止条件が木全体のpot基準なので、
線の中がnodeのpotの0.1%に届く前に止まる（170・220反復が要る線で53・96反復）。
親がrootだと木全体を反復する（`turn_srp`の`r4.125`で1.33秒。部分木だけなら0.43秒）。

利用者の決定（2026-11-10、[nodelock計画](../../../docs/plans/p1-nodelock.jp.md)のNL8）で、
この2点と「仮定つきの結果である」表示を製品に入れた。指定は`profile.freeze_upstream.line = true`
（CLIは`solvers relock … --freeze-upstream --line`）で、既定は従来のままである。
仕様は[HU Postflop仕様](../../../docs/hu-postflop.jp.md)の「線の解き直し」にある。
ここでは、N4と同じ線を製品のCLIで解き直して確かめる。

再現状態: **verified**（手元。`turn_srp`と`flop_4bp`。時間は手元の値で、速度の採否の証拠ではない）。
`flop_3bp`は実行できなかった（下の「実行していないもの」）。

## 結論

- **線はnodeのpotの0.1%まで回る。** 19本すべてが`target-reached`で止まり、線のexploitabilityはnodeのpotの0.1%以下だった。
  N4のCLIで早く止まった2本は、`r2.75r8.25`が96→205反復、`r4.125r11`が53→172反復になった
  （N4のprobeは220・170反復）。
- **親がrootでも行動の先だけを反復する。** 親がrootの8本はすべて`solve_scope = "subtree"`。
  `turn_srp`の`r4.125`は`--line`なしで376反復・1.76秒（木全体）、`--line`で275反復・0.30秒。
- **反復数と時間はN4のprobeとほぼ同じ。** 判断の残る線の反復数は、`turn_srp`でprobeの0.93〜1.01倍、
  `flop_4bp`で0.96〜1.18倍。solveの時間は`turn_srp`で0.10〜0.97秒、`flop_4bp`で0.01〜1.61秒。
  all-inに面する線など、すぐ収束する線は最初の評価（25反復）で止まる。probeは5反復ごとに測ったので5〜15反復だった。
- **`--line`を付けないrunは変わらない。** N4のCLI確認の4本を新しいbinaryで`--line`なしで解くと、
  反復数・exploitability・EVが旧binaryの記録とbit一致した。
- **結果には仮定が表示される。** solveの出力、`run.json`（`profile.conditional`、`profile.lines`）、
  `.sol`のsummary（`conditional_lines`）、`inspect --sol`に出る。
- **`run.json`の`explP0`・`explP1`・`nashConv`は木全体の値のままで、停止の基準ではなくなる。**
  線の外は基準解のままなので、この値は目標より大きいことがある
  （`turn_srp`の`r4.125`でrootのpotの0.17%。線の中はnodeのpotの0.098%）。線の値は`profile.lines`を見る。
- **processの時間はsolveより長い。** 基準解の`.sol`の読み込みと結果の`.sol`の書き出しが入る。
  `turn_srp`で0.38〜1.26秒、`flop_4bp`で1.07〜2.76秒（solveは0.01〜1.61秒）。

## 測ったもの

- 木: [`configs/turn_srp.toml`](../configs/turn_srp.toml)（threads 8）と
  [`examples/hu-postflop/flop_4bp.toml`](../../../examples/hu-postflop/flop_4bp.toml)（threads 16）。目標はどちらも`0.1%pot`。
- 線: N4が測った線の全部（`turn_srp`の7本、`flop_4bp`の12本）。親のnodeで全handに「その行動を確率1」のlockを置く。

  ```sh
  solvers relock BASE --node PARENT --strategy "ACTION=1" --freeze-upstream --line --out OUT
  ```

- 記録した値: `run.json`の`iterations`・`wallSecs`（solveの時間）・`profile.solve_scope`・`profile.lines[0]`
  （`pot_bb`、`reach`、`exploitability`、`target`）と、processの開始から終了までの時間（logの`process_wall_secs`）。
- 線のexploitabilityは、親に着いた全rangeがその行動を取った時の、線のnodeでの値（BB）。
  到達（`reach`）で割ってあるので、nodeのpotと直接比べられる。目標はnodeのpotの0.1%（`target`）。
- 比べる相手: N4のprobeの`resolve`（nodeの部分木だけを、5反復ごとにnodeのpotで測って止める）と、
  N4のCLI確認（旧binary、`--line`なし）。probeと製品では評価する反復が違う（製品は自動の間隔）。

## 結果

`scope`は`run.json`の`profile.solve_scope`、「solve秒」は`wallSecs`、「process秒」はprocess全体。

### turn_srp

基準解: 376反復、1.91秒、exploitability 0.0991% root pot（N4のprobe: 380反復、1.51秒）。rootのpotは5.5 BB。

| 線 | 親 | nodeのpot (BB) | 到達 | scope | 反復 | solve秒 | process秒 | 線のexploitability (% nodeのpot) | N4 probe: 反復 | N4 probe: % | N4 probe: 秒 |
|---|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|
| `r2.75` | `root` | 8.25 | 1.00e+00 | subtree | 299 | 0.30 | 0.57 | 0.0998 | 300 | 0.0989 | 0.46 |
| `r2.75r8.25` | `r2.75` | 16.5 | 4.97e-03 | subtree | 205 | 0.14 | 0.42 | 0.0840 | 220 | 0.0925 | 0.20 |
| `r4.125` | `root` | 9.625 | 1.00e+00 | subtree | 275 | 0.30 | 0.59 | 0.0980 | 275 | 0.0980 | 0.43 |
| `r4.125r11` | `r4.125` | 20.625 | 7.26e-04 | subtree | 172 | 0.10 | 0.38 | 0.0996 | 170 | 0.0957 | 0.16 |
| `x` | `root` | 5.5 | 1.00e+00 | subtree | 354 | 0.97 | 1.26 | 0.0984 | 355 | 0.0980 | 1.25 |
| `xr2.75` | `x` | 8.25 | 9.94e-01 | subtree | 218 | 0.23 | 0.51 | 0.0952 | 220 | 0.0982 | 0.34 |
| `xr4.125` | `x` | 9.625 | 9.94e-01 | subtree | 189 | 0.20 | 0.50 | 0.0980 | 190 | 0.0995 | 0.29 |

`--line`なし（既存の動作）。N4のCLI確認（旧binary）と、このbuild:

| 線 | scope | 反復 N4 | 反復 今回 | nashConv N4 | nashConv 今回 | 一致 |
|---|---|---:|---:|---:|---:|---|
| `r2.75r8.25` | subtree | 96 | 96 | 0.010989524861175326 | 0.010989524861175326 | bit一致 |
| `r4.125` | whole-tree | 376 | 376 | 0.01086735334432487 | 0.01086735334432487 | bit一致 |
| `r4.125r11` | subtree | 53 | 53 | 0.010982473589359665 | 0.010982473589359665 | bit一致 |
| `xr4.125` | subtree | 254 | 254 | 0.010908050651427303 | 0.010908050651427303 | bit一致 |

「一致」は`iterations`・`nashConv`・`explP0`・`explP1`・`evP0`・`evP1`の6項目が等しいこと。

同じ4本を`--line`ありとなしで並べる（今回のbuild。時間は`wallSecs`）:

| 線 | `--line`なし: 反復・秒・scope | `--line`: 反復・秒・scope | `--line`: 線の中 (% nodeのpot) | `--line`: 木全体 (% rootのpot) |
|---|---|---|---:|---:|
| `r2.75r8.25` | 96・0.10・subtree | 205・0.14・subtree | 0.0840 | 0.0962 |
| `r4.125r11` | 53・0.05・subtree | 172・0.10・subtree | 0.0996 | 0.0969 |
| `xr4.125` | 254・0.59・subtree | 189・0.20・subtree | 0.0980 | 0.1761 |
| `r4.125` | 376・1.76・whole-tree | 275・0.30・subtree | 0.0980 | 0.1716 |

`xr4.125`は`--line`の方が反復が少ない。`--line`なしは親`x`の部分木を木全体の基準（rootのpotの0.1% = 0.0055 BB）まで回し、
`--line`は行動の先だけを線の基準（nodeのpotの0.1% = 0.0096 BB）まで回すからである。

`.sol`の表示（`r4.125r11`、[`results/turn_srp/r4.125r11.inspect.txt`](results/turn_srp/r4.125r11.inspect.txt)）:

```text
loaded runs/e3-line/turn_srp/r4.125r11/solution.sol (mode=Full, iterations=172, nash_conv=1.066e-2)
note: conditional result (freeze_upstream.line): assumes that every hand arriving at "r4.125" takes "raise to 11"
```

solveの出力の末尾（同じ線、[`results/turn_srp/r4.125r11.log.txt`](results/turn_srp/r4.125r11.log.txt)）:

```text
line: parent="r4.125" action="raise to 11" node="r4.125r11" pot=20.625bb reach=7.263e-4 exploitability=2.055e-2 target=2.063e-2
note: conditional result: below "r4.125r11" this solution assumes that every hand arriving at "r4.125" takes "raise to 11"
```

### flop_4bp

基準解: 106反復、3.59秒、exploitability 0.0962% root pot（N4のprobe: 110反復、2.79秒）。rootのpotは48.5 BB。

| 線 | 親 | nodeのpot (BB) | 到達 | scope | 反復 | solve秒 | process秒 | 線のexploitability (% nodeのpot) | N4 probe: 反復 | N4 probe: % | N4 probe: 秒 |
|---|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|
| `r18.43` | `root` | 66.93 | 1.00e+00 | subtree | 89 | 0.55 | 1.64 | 0.0969 | 90 | 0.0934 | 0.52 |
| `r18.43r76` | `r18.43` | 142.93 | 4.46e-06 | subtree | 25 | 0.02 | 1.15 | 0.0000 | 5 | 0.0097 | 0.00 |
| `r32.495` | `root` | 80.995 | 1.00e+00 | subtree | 100 | 0.56 | 1.64 | 0.0957 | 85 | 0.0684 | 0.45 |
| `r32.495r76` | `r32.495` | 156.995 | 2.89e-06 | subtree | 25 | 0.01 | 1.21 | 0.0000 | 5 | 0.0115 | 0.00 |
| `r6.305` | `root` | 54.805 | 1.00e+00 | subtree | 92 | 0.58 | 1.65 | 0.0944 | 95 | 0.0879 | 0.56 |
| `r6.305r76` | `r6.305` | 130.805 | 4.98e-01 | subtree | 25 | 0.01 | 1.15 | 0.0000 | 5 | 0.0056 | 0.00 |
| `r76` | `root` | 124.5 | 1.00e+00 | subtree | 25 | 0.01 | 1.07 | 0.0000 | 5 | 0.0161 | 0.00 |
| `x` | `root` | 48.5 | 1.00e+00 | subtree | 77 | 1.61 | 2.76 | 0.0986 | 80 | 0.0874 | 1.65 |
| `xr18.43` | `x` | 66.93 | 5.02e-01 | subtree | 25 | 0.14 | 1.33 | 0.0449 | 15 | 0.0985 | 0.08 |
| `xr32.495` | `x` | 80.995 | 5.02e-01 | subtree | 25 | 0.16 | 1.38 | 0.0270 | 10 | 0.0781 | 0.06 |
| `xr6.305` | `x` | 54.805 | 5.02e-01 | subtree | 103 | 0.60 | 1.80 | 0.0992 | 90 | 0.0790 | 0.52 |
| `xr76` | `x` | 124.5 | 5.02e-01 | subtree | 25 | 0.01 | 1.12 | 0.0000 | 5 | 0.0055 | 0.00 |

0.0000は表示の丸めで、値は0ではない（`r76`で9.6e-6 BB）。
25反復で止まった7本は、製品の最初の評価が25反復目だからで、probeでは5〜15反復で届いていた。

## 読み方の注意

- 「到達」は、基準解の平均戦略で親に着く確率に、親で行動する側が全handでその行動を取る仮定を掛けたもの。
  N4の表の「到達」（基準解が実際にその行動を取る確率を含む）とは定義が違う。
- 線のexploitabilityは仮定のrangeでの値である。基準解が実際にその行動を取るrangeに対する値ではない
  （N4の「線に入るrangeの定義」の節）。
- 親がrootの線を`--line`で解いた時、線のnodeより下の保存戦略は、同じ反復数の木全体のsolveとbit一致する
  （`crates/hu-postflop/tests/line_resolve.rs`で確認）。成果物全体は一致しない。
  線の外（選ばれない兄弟の行動の先）は基準解の戦略のままで、木全体のsolveではCFRの副産物が入る。止まる反復も違う。
  このため`--line`は既定にせず、指定した時だけ働く。
- 反復数はprobeとずれる（判断の残る線で0.93〜1.18倍）。評価する反復が違う（製品は自動の間隔、probeは5反復ごと）のと、
  基準解が別のsolveである（376反復と380反復、106反復と110反復）ことによる。
- 時間は手元のPCで他のprocessが動いている状態の値である。基準解のsolveはN4の時より遅かった（1.51→1.91秒、2.79→3.59秒）。

## 実行していないもの

- **`flop_3bp`の線。** 基準解のsolveは終わった（367反復、130秒）が、`.sol`の書き出しがmemoryの確保に失敗した
  （[`results/flop_3bp/base.log.txt`](results/flop_3bp/base.log.txt)）。
  その時、PC全体のcommit済みmemoryが上限の近くにあった（37.4 / 39.9 GB。solverの外のprocessの分）。
  solverの見積もりは2.65 GBで、RAMの半分の制限よりずっと小さい。他のprocessを止めることはしていない。
  基準解の`.sol`がないので線は1本も解いていない。`--line`の変更が原因ではない（profileのないsolveで起きた）。
- `flop_srp`級の木（禁止）。P2。daemon・Web GUI（この指定を出せない）。
- 再開（`resume`）と、chance nodeや終端へ進む行動の線（どちらも拒否する仕様。testで確認）。

## 再現

```sh
E=experiments/p1-improve-2026-11; X=$E/line-resolve-product-20261110
cargo build --release -p cli
sh $X/scripts/cli_line.sh turn_srp
sh $X/scripts/cli_line.sh flop_4bp
sh $X/scripts/cli_line.sh flop_3bp     # 今回は基準解の.solの書き出しで失敗
python $X/scripts/summarize.py
sh $X/scripts/manifest.sh SOURCE_COMMIT
```

run directoryは`runs/e3-line/`（Gitに入れない）に作り、`run.json`とlogを`results/`へ写す。
`cli_line.sh TREE NAME...`で線を選べる。`noline-`で始まる名前は`--line`なしのrunである。
