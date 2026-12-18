# 小さい river の sequence-form LP と stock DCFR

SOL-32 の局所実験。NLH HU の river 開始・固定 board・レーキなし・chip-EV・lock なしのゲームを、CFR を使わず直接解く。製品の実装・依存・既定値は変更しない。比較対象は同一 source、同一 TOML、同一 public tree の stock f32 DCFR。製品性能の受入計測ではない。

## 入力と効用

- [`flush.toml`](flush.toml)：flush が完成する `Qs Jh 8h 3c 2h`、5 BB、bet 2/5 BB（40%/100%）。
- [`paired.toml`](paired.toml)：double-paired の `Qd Qs 9c 9h 4d`、6 BB、bet 3/7.5 BB（50%/125%）。
- 両方とも OOP/BB が先手、raise は all-in、fold/check/call と bet/raise の実際の合法手は stock builder の child/action 順をそのまま使う。両席の非一様な combo weight は stock の compact vector から読む。独立な私札重みの積を、board と衝突しない stock support 内で両席の hole card が互換な場合だけ残し、stock の compatible mass で正規化する。同点は stock の split と chip 丸めのまま扱う。
- [`river_lp_bridge.rs`](river_lp_bridge.rs) は各 terminal で相手の手の単位ベクトルを `TerminalEvaluator::eval` に渡し、両席の係数を取得する。浮動小数点から一意な整数 chip 値に戻せない入力は拒否し、全互換セルで raw payoff の和が `root pot - offset₀ - offset₁`、全衝突セルで両席 payoff が 0 であることを確認する。LP の `A` は P0 の raw payoff（BB）を用い、表示時は `ev_offset()` を戻す。表示尺度で P0 の下界は `pot - BR₁`、上界は `BR₀`。互換質量と board/rank の勝ち・同点・負け件数も別に数える。

## 方式と検証

[Koller・Megiddo・von Stengel (1996), *Efficient Computation of Equilibria for Extensive Two-Person Games*](https://doi.org/10.1006/game.1996.0051) の sequence form。私札 × public action node が情報集合で、各席の empty sequence は 1、各情報集合の出辺の realization の和はその席自身の直前 sequence の realization に等しい。相手が分岐して同じ直前 sequence に達するときも、**各**情報集合で別にこの等式を立てる。各 terminal の payoff に互換な私札ペアの確率を掛け、両席の最終 sequence の添字に加算する。純粋方策は列挙しない。

`Ex=e, Fy=f, x,y≥0` として、P0 は `max fᵀv` subject to `Fᵀv ≤ Aᵀx, Ex=e`、P1 は `min eᵀu` subject to `Ay ≤ Eᵀu, Fy=f`。`v,u` は符号自由。SciPy `linprog(method="highs-ds")` の double dual simplex で両方を解き、feasibility tolerance は primal/dual それぞれ `1e-10`。`A,E,F` と二つの LP 制約は sparse。付加的因子分解は使わない。[Zhang・Sandholm (ICML 2020)](https://proceedings.mlr.press/v119/zhang20x.html) は背景文献であり、同論文の payoff factorization は実装も測定もしていない。

realization が正の情報集合では出辺 realization の条件付き比を使い、LP 残差を除くために和が 1 になるよう正規化する。**自己到達が厳密に 0** の列には均等分布を置く（相手 reach が 0 であるだけの列は置き換えない）。behavioral policy から両席の realization を再構築し、元の LP と比較する。double の独立 BR は一席ずつ `Ay` / `-Aᵀx` を後ろから畳み、私札ごとの情報集合で合法行動の max、同じ自己 predecessor に戻る別の情報集合間で sum を取る。相手の私札を見て max は取らない。サンプリングなしの全木探索だが、LP、BR、上下界とも浮動小数点計算であり、有理数の厳密解・丸め誤差を包む区間証明ではない。

さらに decode した両席の policy を新規 solver の stock `F32Storage` の `strategy_sum` に action-major で注入し、lock なし・CFR 反復 0 のまま `Solver::evaluate()` する。stock が読み戻した平均戦略にも double BR を適用する（double では f32 列和の丸めだけ再正規化）。DCFR も同じ stock `evaluate()` を 10 反復ごとに呼び、最初に判定できた 0.1%、0.001%、0.0001%、0.000001% の checkpoint、または上限 40,000 での `hit: false` と実際の policy を残す。% は root pot に対する `100 × (upper - lower) / (2 × pot)`。到達判定は保存した各 checkpoint の double BR でも照合する。stock BR の f32 丸めで LP の値が僅かに負になる場合も、生値を 0 に丸めて記録しない。

## 観測結果：木・LP・BR

両ケースとも 27 public nodes（10 action、17 terminal）。実際の LP profile の bet/raise・fold・call の期待出現回数は flush `0.776 / 0.385 / 0.303`、paired `0.817 / 0.454 / 0.266`（各 hand あたり）。自己 reach が正の混合列は OOP/IP で flush 15/25、paired 16/31、自己 reach が 0 で均等にした列は flush 48/29、paired 50/26。

| Case | support OOP/IP | 私札 pair: 衝突 / OOP 勝 / 同点 / IP 勝 | raw cells | payoff `A` (shape; nnz; CSR bytes) | flow `E` / `F` (shape; nnz) | 二つの LP の全制約 nnz / CSR bytes |
|---|---:|---:|---:|---|---|---|
| flush | 23/25 | 58 / 260 / 7 / 250 | 9,775 | 300×326; 8,726; 105,916 | 116×300; 415 / 126×326; 451 | 9,592 / 116,880; 9,592 / 116,816 |
| paired | 25/27 | 75 / 237 / 44 / 319 | 11,475 | 326×352; 9,804; 118,956 | 126×326; 451 / 136×352; 487 | 10,742 / 130,824; 10,742 / 130,760 |

P0（OOP）の LP profile の両端。stock 列は action-major f32 注入後の実ゲーム評価。double 列は**同じ f32 読み戻し profile**の列和を double で再正規化した独立走査。

| Case | stock P0 下界–上界 (BB) | stock BR 利得 OOP/IP (BB) | stock 半 NashConv (%pot) | double P0 下界–上界 (BB) | double 半 NashConv (%pot) |
|---|---|---|---:|---|---:|
| flush | 2.189621990860–2.189622025058 | `+9.13e-8 / −5.71e-8` | `3.42e-7` | 2.189621950434–2.189621958916 | `8.48e-8` |
| paired | 2.320181483520–2.320181564343 | `+6.26e-8 / +1.82e-8` | `6.74e-7` | 2.320181491818–2.320181498693 | `5.73e-8` |

LP の最大等式残差は flush `1.33e-15`、paired `1.67e-15`、最大不等式違反は両方 `8.33e-17 BB`。HiGHS の最小 realization は両方 0、二つの LP 目的値の差は `0 / 2.22e-16 BB`、compatible mass 相対誤差は `0 / 2.22e-16`。decode・再構築後の realization の最大差は `1.33e-15 / 1.67e-15`。stock f32 の列和のずれは両方 `2.98e-8`、stock/double BR 端点の最大差は `6.61e-8 / 6.57e-8 BB`。したがって負の BR 利得や f32 ノイズ以下の差は理論保証として解釈しない。注入**前**の double 方策では半 NashConv が `4.44e-15 / 7.40e-15 %pot` だったが、これは double 丸めの規模であり、stock 認定値ではない。

## 観測結果：DCFR と時間

同一 Windows PC・1 thread で各ケース 5 回、LP→DCFR と DCFR→LP の順序を交互にした。下表は DCFR の最初の stock hit または最終 cap 時点。括弧内は同じ checkpoint を double で全木評価した値。CFR/BR はその checkpoint までの累積区間それぞれの中央値で、build・process 起動を含まない。BR 区間には stock 評価直後の小さな指標組立ても含む。

| Case | 目標 (%pot) | 反復と判定 | stock (double) 半 NashConv (%pot) | CFR / BR (ms) |
|---|---:|---|---|---:|
| flush | `0.1` | 80・到達 | `0.0982421 (0.0982421)` | 0.515 / 0.110 |
| flush | `0.001` | 1,650・到達 | `0.000961494 (0.000962031)` | 9.789 / 1.637 |
| flush | `0.0001` | 8,870・到達 | `9.636e-5 (9.653e-5)` | 52.920 / 8.634 |
| flush | `0.000001` | 40,000・**未到達** | `1.898e-4 (1.902e-4)` | 247.432 / 40.008 |
| paired | `0.1` | 110・到達 | `0.0709382 (0.0709391)` | 0.713 / 0.145 |
| paired | `0.001` | 1,600・到達 | `0.000901184 (0.000900864)` | 9.285 / 1.583 |
| paired | `0.0001` | 8,000・到達 | `9.893e-5 (9.936e-5)` | 50.963 / 8.089 |
| paired | `0.000001` | 40,000・**未到達** | `7.503e-5 (7.464e-5)` | 262.124 / 41.423 |

0.000001% 比較の実測 process wall（中央値）は LP **1.001 / 0.971 s**、DCFR は未到達の cap まで **0.310 / 0.323 s**（flush / paired）。DCFR cap の stock BR 利得 OOP/IP は flush `3.640e-6 / 1.534e-5 BB`、paired `5.357e-6 / 3.646e-6 BB`、P0 下界–上界は flush `2.189606616899–2.189625592703 BB`、paired `2.320177863935–2.320186867127 BB`。flush は cap の profile が 8,870 反復時より悪い。cap 値は trajectory の最良値ではない。**この目標の同品質到達時間比は得られていない。** 0.1%、0.001%、0.0001% の共通目標では、DCFR は cap より早く到達しており、その cap までの全実測 wall さえ LP の確認済み cold wall より短い。ローカルで cold 速度改善は観測しなかった。

| LP 側の区間中央値 (ms) | flush | paired |
|---|---:|---:|
| Python process 外枠（起動・出力・終了残差） | 171.3 | 169.1 |
| NumPy/SciPy import | 735.2 | 706.2 |
| stock export child wall（外枠 / terminal basis 内訳） | 20.15 (17.59 / 0.91) | 19.01 (16.73 / 0.94) |
| `A`・flow・両 LP 制約の生成 | 3.80 | 4.05 |
| HiGHS 片側ずつ、SciPy 呼出し込み | 17.66 / 19.23 | 21.16 / 26.61 |
| decode・double BR | 1.27 | 1.14 |
| stock replay child wall（外枠 / f32 注入と parse / stock BR 内訳） | 20.10 (17.63 / 1.27 / 0.053) | 18.33 (15.68 / 1.00 / 0.055) |

process 外枠は親の起動前～出力取得後 wall から子の内部計時を引いた値で、純粋な OS spawn 時間ではない。DCFR の同外枠は 15.83 / 15.67 ms、stock prepare + tree + arena は約 1.14 / 1.26 ms。親の JSON decode は child wall の後、製品 `.sol` の生成や viewer は両方式とも計時外。Python LP process の peak working set は初回 `75.15 / 75.59 MiB`（Windows `GetProcessMemoryInfo`、子 Rust process を含まない）。CSR bytes は行列だけ、stock の f32 regret/strategy arena は `4,992 / 5,408 bytes` だけで、これらを RSS と比べない。tree build 後の stock CFR/BR 区間自体は計ったが、matrix/stock tree を既に保持する同条件の常駐サービス同士は未測定。warm の速度優位は主張しない。成果は小さい river の高精度な独立照合器であり、既定 solver を置き換える根拠ではない。

## 制限・再現

対象は stock の singleton river のみ。未知 runout、chance tree、手の抽象化、レーキ、ICM、nodelock、incentive、整数 chip に一意に戻せない payoff は対象外。128 public node、terminal 数 × 両席 support 積 500,000 セル（block/0 除去前）を上限とし、製品側 preflight には設定の 512 MiB を適用する。これは SciPy/HiGHS の OS メモリ上限ではない。単一スレッドの Rust/Rayon、BLAS・OpenMP の thread 環境変数を 1、HiGHS `threads=1`、LP 片側につき 30 秒上限。直接法は末端で概ね両 range support の積の仕事と記憶が必要で、HiGHS の内部 factorization による追加メモリもある。今回の結果から full-range river、turn、flop への拡張性は言えない。

リポジトリ root から、Git・tar・Rust stable・Python 3.11 以上と NumPy/SciPy を用意して実行（Windows は Git Bash）。`run.sh` は指定 revision の `git archive` だけを使い、一時 cargo example は scratch 内へ配置して build 後に削除する。他の作業ツリーの変更には依存しない。

```sh
base=experiments/p1-improve-2026-11/river-sequence-lp-20261122
scratch=runs/p1-river-lp-1122/reproduction
sh "$base/run.sh" "$scratch" "$scratch/evidence" 5
bin="$scratch/source/target/release/examples/p1_river_sequence_lp_1122"
[ -x "$bin" ] || bin="$bin.exe"
for case in flush paired; do
  python -B "$base/solve.py" replay "$bin" "$base/$case.toml" "$base/evidence-tight/$case-profiles.json"
done
```

`*-profiles.json` の `map.nodes` は stock の node 順・action と組合せを対応付ける。`sequence_groups` と `lp_raw_realization` は root empty sequence を ID 0 とし、両席それぞれ独立の sequence ID を記録。`lp_decode_f64`、`lp_stock_f32`、`dcfr_stock_f32` は node ID 順、各行は action-major × 該当 seat の `map.combos` 順。`replay` は stock map、両席の f32 probability と全木 BR を再検査する。

## 実行環境・保持物

- Windows 11 build 26300、Intel Core i7-10700KF 8C/16T、物理 RAM 34,275,098,624 bytes。Python 3.13.7 / NumPy 2.3.2 / SciPy 1.18.0（同梱 HiGHS 1.12.0、SciPy の OpenBLAS 0.3.31.dev）。`rustc` 1.97.0 `2d8144b78`、Cargo 1.97.0 `c980f4866`、x86_64-pc-windows-msvc。
- stock source `ae15da1613fb7c99191861bad8ae573e9a00cfd7` の clean archive + 掲載 bridge のみ。`cargo build --locked --release -p hu-postflop --example p1_river_sequence_lp_1122`、build jobs 2、`.cargo/config.toml` の `-C target-cpu=native`。`Cargo.lock` SHA-256 `e229ebcdea29e472a52237e876e3e728862d3a20a3da55aa01b8b7cde3bac3d8`、`.cargo/config.toml` `144d563007668a15d8bacbadd5b026b3ce346a0e57fa7e73ea8235346090cd21`。
- [`results.json`](evidence-tight/results.json) に実行版 bridge・Python・launcher、各 config、各 policy、係数を含む raw game export と実行バイナリの SHA-256、各試行の時間と数値、分離した区間の中央値を収録。係数 export は再生成でき、永続保存は不要。持ち運ぶ必要があるのはソース、TOML、結果と両方の profile。
- config SHA-256: flush `18140ad1feb8063881c7a55b84ed1fe0e95628711baefa7f9ab63bcab4bacf98`、paired `8c6bda4c1e9e7297afa7e3967eef4935a1e8567e1bbd8b2a7fe01a9fe61b4b86`。ローカル実行 EXE `5c3f5f4b1c287dd3ab5f8d6576f21cecf30c73d67840c39d5b00db021e1a3632`。
- 5 回×2 ケースの実行、保存 LP profile 2 本の別 process での replay（stock f32 読み戻し方策一致、BR 照合）、`sh -n` を実施。workspace test・性能受入・cloud 実行は未実施。
