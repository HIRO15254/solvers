# 同じ計算機で独立した4盤面を解く（2026-11-22）

**4面すべての解を保存するまでの時間が、32論理CPUでturnは23%、flopは34%短縮した。** 1面のCFRを速くした結果ではない。各面は独立した完全な木で解き、range・bet menu・rake・停止目標を変更していない。ジョブ数は入力する木の規模とメモリに応じて選び、製品の既定値は変えない。

| 4面の仕事量 | CPU予算 | 1 process (秒) | 2 processes (秒) | 4 processes (秒) | 最良の短縮率 |
|---|---:|---:|---:|---:|---:|
| turn single-raised pot | 16 | 2.706 | **2.344** | 2.424 | 13.4% |
| 同 | 32 | 2.452 | **1.880** | 1.957 | 23.3% |
| flop 4-bet pot | 16 | 9.726 | **7.708** | 8.989 | 20.7% |
| 同 | 32 | 9.415 | 6.748 | **6.206** | 34.1% |

別走の[RSSサンプリング](aws-rss.json)では32 CPUの1/2/4並列で、全solve子processのRSS合計の観測最大はturn **123/184/267 MiB**、flop **274/377/561 MiB**。安い運用でも余分なRAMが要る。[rss.py](rss.py)をrepo rootから`python3 …/rss.py target/release/solvers runs/board-rss --budget 32`で実行。Linux `/proc`を20 ms間隔で読み、全並列数の同時生存を確認。共有pageを重複計上し短いpeakを取り逃し得るため、物理使用量や上限の保証ではない。表の時間はこの監視のない別の3巡を使用。

- AWS EC2 Spot `c6a.8xlarge`, `sa-east-1a`, AMD EPYC 7R13、16物理core・32論理CPU、RAM 66,030,702,592 bytes、swapなし。Ubuntu 24.04 / Linux 7.0.0-1018-aws、Rust 1.97.0、native CPU最適化。同一boot・同一binaryで各構成3回。1/2/4ジョブの順を巡回させ、表はmakespanの中央値。時間範囲はprocess起動から全`.sol`の書込み終了まで。`compare`・試行間の削除・AWS起動は含まない。
- `--threads`、`RAYON_NUM_THREADS`ともに`CPU予算 / 同時ジョブ数`。OSの全thread数を制限したわけではなく、CPU affinityは設定しない。両方のconfigの`[solver.stop] target = "0.1%pot"`、full strategyを保存。すべての構成で公平に`final_checkpoint = false`を指定した。中断・再開用checkpointも必要な運用や巨大な木では別途測る。
- [turn](../configs/turn_srp.toml)・[flop](../../../examples/hu-postflop/flop_4bp.toml)とも5% cap 4 BBのrake。`NashConv/2`は停止診断であり、これらをゼロ和のexploitabilityと呼ばない。4面はそれぞれ異なるdry・draw・paired・monotone系統。全144 solveが`target-reached`。turnは317–398反復、flopは106–222反復。全36試行の各面で反復数・EV・両席の改善利得・NashConvは対照と同一。各CPU予算の初回では非対照2構成の全32組の`.sol`を比較し、比較対象handで`max_strategy_l1 = max_ev_delta = 0`。比較から除外されたhand数も残した。バイナリファイル自体の一致を意味しない。
- 同じ時間単価なら、インスタンスが稼働済みで多数のバッチを連続処理する場合の**変動計算費**もmakespanと同じ比率で下がる。単発のEC2最低課金・起動時間・ディスク・メモリ不足の影響まではこの比率で下がらない。
  例: 起動時単価`$0.2899/時`が続くと仮定し、同じ4面を1,000組処理するEC2計算分を`秒 × 1,000 × 単価 / 3,600`で見積もると、32 CPUでturnは **$0.198→$0.151**、flopは **$0.758→$0.500**。実際に1,000組を課金・測定した数値ではない。

### 浮いた時間で解の誤差を小さくできるか

同じbootで、32 CPUの「直列、0.10% pot」と「上表の最短構成、**0.075% pot**」を4対ずつ、対内の順序を反転して実行した。全8盤面で実際の`NashConv/2`が改善し、8対すべてで厳しい設定の方が早く終わった。[4対の壁時間・盤面別の全精度のEVと利得](aws-quality-budget.json)。この追加試験の停止目標は測定前に決め、CPU配分のみ前の表で選んだ。同じ8盤面での確認であり、未知の木への外挿ではない。

| 4面 | 時間の中央値、直列→厳しい並列 (秒) | 対ごとの時間比の中央値 | 実測`NashConv/2`の範囲、直列→厳しい並列 (% pot) |
|---|---:|---:|---|
| turn | 2.452 → 2.205 | 0.901 | 0.09829–0.09908 → 0.07319–0.07443 |
| flop | 9.450 → 7.518 | 0.798 | 0.08372–0.09993 → 0.07263–0.07471 |

再現はrepo rootで`python3 experiments/p1-improve-2026-11/board-throughput-20261122/quality_budget.py target/release/solvers runs/quality-budget.json`（出力先は新規）。より厳しい目標では別のprofileになるので、前表のような`.sol`同士の一致は合格条件にせず、元の全木の両席BR、pot、実際の終了理由で確認した。

**未使用の盤面での追試。** 並列数・目標を一切変えず、別の4 flop・4 turn（低い連結盤、二対のturn、4枚同スートのturnを含む）で同じ4対を実行した。[生データ](aws-quality-holdout.json)。8面すべてで精度は改善したが、時間はturn **2.428 → 2.451秒**（対ごとの中央値1.009）、flop **10.926 → 10.825秒**（同0.994）で、速度差は約1%以内。新しい盤面で「高精度かつ常に速い」とは言えない。実測した誤差低減はturn 24.6–25.6%、flop 23.5–41.0%。再現は同じ`quality_budget.py`に`--holdout`と別の出力先を指定する。元の8面に使ったdriverはcommit `3b48ae1656`。

## 再現

製品source `ae15da1613fb7c99191861bad8ae573e9a00cfd7`。`cargo build --locked --release -p cli --no-default-features --bin solvers`。Gitを含まないソースarchiveからbuildしたため、CLIのversion内hashは`unknown`。archive SHA-256 `c7745114de1d81b8d5c44fefe80c5e0bd37da295c78530400fcc877cdac920b2`。保存した[全試行・比較・入力とbinaryのhash](aws-results.json)は[計測スクリプト](bench.py)の出力である。

```sh
# repo root、既存でない出力先を指定。1構成=同じ4面のsolveをすべて保存。
python3 experiments/p1-improve-2026-11/board-throughput-20261122/bench.py \
  --binary target/release/solvers --out runs/board-batch --budget 16 32 --rounds 3
```
