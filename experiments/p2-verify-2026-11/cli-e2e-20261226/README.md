# 製品CLIの通し（2026-12-26）

[配布計画の手順8](../../../docs/plans/release-preflop.jp.md#33-製品)の確認。6人cash、6人ICM、9人ICMの3卓で、入力の検証、Preflopの2 pass、途中のcheckpointからの再開、再評価と照会、Flopの入力の生成、HU Postflopのsolveとsummaryの出力まで通った。収束、精度、既定の予算での処理時間を測る試験ではない。

## 条件

Windows x64、論理CPU 16。作業中の変更を含まない `af79b1b5f52e0f5bbb272fb0253768da9aea20f7` を `.cache/e2e-src` に detached worktree として取り出し、そこで `cargo build --release -p cli --target-dir target` を実行した。`solvers --version` は `solvers 0.2.1 (af79b1b5)`。終了後にworktreeを削除した。既存のWindows利用者cacheを使った。卓は順番に、P2は2 thread、P1は1 threadで動かした。

- 6人cash（100 BB）は[公開例](../../../examples/mw-preflop/6max_100bb_cash.toml)の2人Flopに50% potのbetを足した[最初の入力](6max-cash.toml)では、見積りが6 GiBの上限を超えた。[通し用の入力](6max-cash-small.toml)では、元のsizeを保ち、Preflopのraiseを2回まで、cold callをblindだけにした。Flopに3人で進む地点は残した。
- [6人ICM](6max-icm.toml)と[9人ICM](9max-icm.toml)は、全員25 BB、額が異なる賞金を全席分指定した。[方式計画のB5](../../../docs/plans/p2-method-redesign.jp.md#4-benchmark)に合わせ、9人も25 BBとした。どちらもopenは2.5 BB、callはBBからだけ、再raiseなし。Flopは50% potでraiseなし、Turn以降はcheckdownとした。
- P2は学習1 board／iteration、評価2 board、第一pass 1 iteration、最終pass 1 iterationで一度止めた。`resume --max-iterations 2` で最終passを1 iterationだけ続けた。Ctrl-Cの代わりに反復上限で止めたため、確認したのは正常終了時のcheckpointからの再開である。`max_time` は累積20分。`bunching`、`leaf_groups`、値の方式、`action_ev` は製品既定のまま。cashの3人Flopだけ、更新ごとの予算を2 flops、学習1,000 deals、値8 dealsに減らした。
- `derive` には全卓で `BTN r2.5, BB c`、`Ks 7h 2d` を指定した。[P1のbase](p1-base.toml)は最初のFlop betをall-inに限定し、2 iteration、256 MiB、5分とした。all-inのためTurn・Riverのruleは一致せず、警告が出る。

## 結果

初回solveの `progress.jsonl` には `first-pass` の0、1と `final-pass` の0、1（合計1、2）があり、`pass1.profile.json` が作られた。再開は `final-pass` の2（合計3）を追記した。cashでは最終passの最初に3人のFlopを30地点解き、checkdownに戻した地点は0だった。

| 卓 | 記録 | solve / resume / evaluate（秒） | P2 solve / resumeのpeak（MiB） | P2 NashConv 初回 → 再開後 | P1 NashConv |
|---|---|---:|---:|---:|---:|
| 6人cash | [ログ](6max-cash-small.log) | 53.17 / 30.29 / 28.06 | 1029 / 1031 | 32.893199 → 14.796425 BB | 1.161729 BB |
| 6人ICM | [ログ](6max-icm.log) | 5.20 / 4.14 / 4.80 | 1037 / 1029 | 40.006821 → 24.338492 賞金単位 | 11.348464 賞金単位 |
| 9人ICM | [ログ](9max-icm.log) | 5.35 / 4.69 / 4.64 | 1029 / 1029 | 30.774368 → 21.812235 賞金単位 | 8.061815 賞金単位 |

3卓の通しで各14 CLI呼び出しが終了code 0。表の秒数はprocess起動から終了までで、cacheの読込みを含む。peakはWindowsの `PeakWorkingSetSize` を実行中に採った値をMiBに丸めた。CLI内部の `wall` は再開前の時間を含むため、processの時間とは異なる。

- `evaluate`（runから、2 boards、seed 0）と `evaluate`（`.mwsol`から）で、NashConvと全席の値・gainが `run.json` と一致した。P2のNashConvは席数で割る前の値であり、P1とは局面も評価対象も違う。
- `export strategy` と `export ev` では、rootと最初のfoldの後（`--node f`）に各169 classの戦略と手番席の値があった。ほかの席の値はnull。保存確率とaction別EVで重み付き平均を取り、exportのEVと一致した。`f` の `inspect --view ev` も同じ値を返した。
- 生成した入力を `validate` し、P1の `.sol` から `export summary` を実行した。単位は全卓でP2と一致した。各コマンド、終了code、時間、peak、席ごとの再評価、成果物のbyte数、P1のsummaryは卓ごとのログにある。
- 元の標準出力と生成物は `runs/cli-e2e-20261226/` の手元だけにある。大きいcheckpointとsolutionの再開後のSHA-256をログに記録した。リポジトリから再現するには上のrevisionをbuildし、ログのコマンドを空のrun先に対して実行する。

## 見つけたこと

- **資源不足（仕様どおり）**：[最初の6人cash入力](6max-cash.toml) を `validate --resources --format json` に渡すと、終了code 0だが `withinLimit: false`（145,590 nodes、17,646,601,848 bytes、上限6,442,450,944 bytes）。同じ入力を `solve … --out <空のrun先>` に渡すと終了code 75。学習を減らしても木の必要量は残るため、通しでは上記の小さい木を使った。[初回ログ](6max-cash.log)
- **手引きとCLI referenceの不一致**：[利用ガイドのP2照会](../../../docs/user-guide.jp.md#p2の照会再評価比較)は `decision` をP1専用とするが、[CLI referenceのexport](../../../docs/cli-reference.jp.md#solvers-export)どおりP2でも使える。再現は6人ICMの通し後に `solvers export runs/cli-e2e-20261226/6max-icm/p2/solution.mwsol decision --node f`。終了code 0で `tree`、`actions`、`strategy`、`ev`、`range` を返した。[再現ログ](decision.log)

この通しで異常な終了や保存値の不一致は見つからなかった。製品コードと利用者文書は変更していない。
