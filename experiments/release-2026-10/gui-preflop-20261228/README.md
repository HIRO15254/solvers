# 配布するGUIでのPreflop solverの操作確認（2026-12-28）

[Preflop solverのリリース計画](../../../docs/plans/release-preflop.jp.md)の手順9の証拠。
release workflowが作ったWindows版のarchiveを展開し、同梱の`solversd`と`ui/`をbrowserで操作した。

## 対象

| 項目 | 値 |
|---|---|
| commit | `bd33598a`（branch `gui/guide-evidence`） |
| release workflow | [52202087706](https://github.com/HIRO15254/solvers/actions/runs/52202087706)（手動実行、Releaseは作らない）。version、notices、web、6 buildがsuccess |
| archive | `solvers-1.0.0-x86_64-pc-windows-msvc.zip`、SHA-256 `6a8295885bc8e7cfd5bfd681a839fed40dad95058c23d9fbd89f3286cf3947a3` |
| `solvers --version` | `solvers 1.0.0 (bd33598a)` |
| 計算機 | Windows 11、x86-64（手元のPC） |
| 起動 | `solversd.exe --runs runs --bind 127.0.0.1:38223 --token … --cache-dir <空のdirectory>`。`--ui`は付けず、同梱の`ui/`を配信させた |
| browser | headless Chromium、1440×1000 |

## Preflop solver

| 操作 | 確認した結果 |
|---|---|
| 例の読み込みとsolve | Load templateで`3max_smoke`を読み、Solveした。Runsへ移り、cacheが空なので「Building the two-player showdown table. …」と経過時間が出た。表の作成は59秒・211秒・148秒（並行してbrowserを操作した）、cacheは130 MB。solveは2 iterationで`completed`になった |
| 入力の編集 | Tableでstackを2から6 BBへ、RangeでBTNのrangeを文字列で、Treeでscript（`raise [2.5, a]`）、Solverで反復数・評価間隔・memory上限を変えた。Edit TOMLに、変えた値がすべて反映されていた |
| 検証の誤り | 反復数を0にすると「NLH003: solver.stop.max_iterations: must be positive」と出て、Solveを押せなくなった |
| memoryの上限 | 上限を1 GiBにすると「Not enough memory to solve」と必要量（1.38 GiB）が出て、Solveを押せなくなった。2 GiBに戻すと押せた |
| 待機列と進捗 | 実行中に2本目をSolveすると`queued`になり、1本目の後に始まった。反復数、NashConv、図、席ごとのEVが更新された |
| cancel | 78 iterationで`canceled`になり、checkpointと解が残った。ResumeとResultsの両方が使えた |
| resume | 78 iterationの続きから進み、100 iterationの評価が同じ図に加わった |
| 中断と失敗 | solverのprocessを外から止めると`interrupted`になり、Resumeが出た。checkpointを1,000 byteに切り詰めてResumeすると`failed`になり、「checkpoint is shorter than its header」と理由が出た |
| CLIで始めたrun | 同梱の`solvers.exe`で同じ`runs/`へsolveしたrunが、Refreshの後に一覧へ出て、名前と%potのNashConvも表示された |
| 結果の閲覧 | rootと、`raise to 6`、`call`、`fold`と進んだ各判断で、169 classの戦略を見た。EVとRangeはrootで見た。終端は「End of Preflop」と残りのrangeを表示した。rangeから外したhandは空で表示された。reloadすると最初の判断に戻る（たどった線は残らない） |
| CSV | ExportのCSV（`raise to 6`の後のSBの判断、169 class）は、CLIの`export … strategy --format csv`の出力と一致した |
| 行動の色 | いちばん大きいraiseの色を変えると、カードの色が変わった。reload後も残り、Reset to defaultで紫（`#8b40b2`）に戻った |
| tournament ICM | `tournament_icm`の例をsolveした。NashConvは%prizesで、EVのgridも表示された |

## HU Postflop solver（影響の確認）

| 操作 | 確認した結果 |
|---|---|
| 例のsolveと閲覧 | `river_small`の例を解き、戦略を見た（rootはcheck 99.9%） |
| Lock & re-solve | gridの横に開いた。rootをbet 100%に固定して解き直すと、新しいrunに「Relocked from」とlockの内容が出て、rootはbet 100%になった |

Guideのページでは、画像10枚がすべて読み込まれた。

## 確かめていないこと

- `start-gui.cmd`のダブルクリックでの起動。このcmdが呼ぶ`solversd`を直接起動した。
- Open TOMLとSave TOMLでのfileの読み書き。
- macOSとLinuxのarchiveでのGUIの操作。3つのOSで`ui/`は同じで、smokeはCLIだけを動かす。
- 大きい卓での操作。使った卓は、どれも3人の短いstackである。
