# 実験・検証証拠

現在の作業とLinearへの入口は[開発状態](../docs/status.jp.md)、製品の品質目標と利用者決定は
[製品定義](../docs/products.jp.md)を参照する。ここは根拠の索引であり、作業状態や公開契約の正本ではない。
[文書の優先順位](../docs/README.md)に従い、入力・製品・CLIの規範を優先する。
GTO Wizard由来の参照入力・観測値はlocal-onlyで配布しない（`packaging/gtow-local-only.json`）。
過去の実験scriptや記録にその入力を使うものがあり、公開checkout単体では再実行できない。

## 現在の実装を支える実験

各行のリンクは実験の報告または結果へ直接通じる。判断IDと受入条件の正本は
[P1性能計画](../docs/plans/p1-performance.jp.md)、[資源効率計画](../docs/plans/p1-efficiency.jp.md)、
[Nodelock計画](../docs/plans/p1-nodelock.jp.md)、[P2方式計画](../docs/plans/p2-method-redesign.jp.md)、
[配布計画](../docs/plans/release-v0.1.jp.md)にある。実験の成功は製品全体の品質認定ではない。
PF11のauto選択自体は利用者決定であり、実測による見積りの較正はC5を参照。

### P1 solver core・速度

| 機能・判断 | 実験 | 確立したこと |
|---|---|---|
| PF1 support hand | [P1 compact hand domain](p1-perf-2026-10/compact-hands-20261006/README.md) | 2026-10-06。f32新旧一致、i16の200/500反復progress、Turn速度・Flop storage見積り、format移行境界 |
| T2 EV/BR統合 | [P1 engine評価pass統合](p1-perf-2026-10/engine-bitwise-20261006/README.md) | 2026-10-06。EV/BR統合走査・action並列・allocation削減が変更前・thread数間でbit一致 |
| T5 zero reach | [P1 全0相手reach部分木](p1-perf-2026-10/dead-subtree-20261007/README.md) | 2026-10-07。T5の全0割合、旧経路とのengine差分。GCP受入は次行 |
| T5・T3c・T6受入 | [P1 GCP受入（T5・T3c・T6・reset）](p1-perf-2026-10/gcp-accept-20261007/README.md) | 2026-10-07。T5の旧新・thread間一致と0.1%到達5〜8%短縮、T3cの`.sol`区間、T6のgtow_b到達、reset無し比較、profile・allocator・保存時間 |
| T20 終端kernel | [P1 f32終端kernelの自身handのloopとfold・showdownの融合（T20）](p1-perf-2026-10/terminal-own-hands-20261008/README.md) | 2026-10-08。32 threadsの1 iterationが8〜9%短く、目標到達は4本の木で0.93〜0.98倍。効いたのは融合で、showdownのloop単独は32 threadsで差なし。f64はbit一致 |
| T22 CFR loop | [P1 CFR passのhandごとのloopのvector化（T22）](p1-perf-2026-10/cfr-loops-20261008/README.md) | 2026-10-08。T20後のprofileで`cfr_pass`の45%が境界検査付きのscalar loop。`zip`で書き直し、32 threadsの1 iterationが0.75〜0.82倍、目標到達0.75〜0.85倍、評価0.92倍。出力はbit一致 |
| T21 終端融合 | [P1 相手nodeの終端の子をnodeの値へ直接加える（T21）](p1-perf-2026-10/opponent-terminals-20261008/README.md) | 2026-10-08。T22の上で32 threadsの1 iterationが0.93倍前後、目標到達は大きい3本の木で0.89〜0.94倍。f64はbit一致、f32の相対誤差は最大9.3e-7 |
| T23 scratch | [P1 全要素を上書きするscratch bufferの0埋めを省く（T23）](p1-perf-2026-10/scratch-overwrite-20261008/README.md) | 2026-10-08。CFR passで読む前に全要素を書くbufferの0埋め（memset）をやめ、32 threadsの1 iterationと目標到達が0.978〜0.983倍。出力はbit一致。T23後のprofileも記録 |
| T25 lane batch | [P1 chanceの無い部分木の終端を8 laneでまとめて評価する（T25）](p1-perf-2026-10/lane-batch-20261008/README.md) | 2026-10-08。f32のCFR passで、river部分木の終端を同じboardごとに最大8個まとめて1回のsweepで評価し、32 threadsの1 iterationが0.82〜0.84倍、目標到達が0.81〜0.90倍。f64はbit一致。T25後のprofileも記録 |
| T26 fold lane | [P1 lane batchの出力の写しを速くし、riverのfoldを専用のlane kernelへ分ける（T26）](p1-perf-2026-10/lane-fold-20261008/README.md) | 2026-10-08。lane値を出力行へ8 handずつ写し、riverのfoldを順位sweepの無いlane kernelで評価する。32 threadsの1 iterationが0.93〜0.94倍、目標到達が0.89〜0.96倍。f64はbit一致 |
| C1 i16 kernel | [P1 i16 storage kernelの融合・vector化](p1-efficiency-2026-10/i16-kernels-20261009/README.md) | 2026-10-09。C1、8 threadsの新旧交互計測・中央値、Turn/Flopのi16・mixed改善、f32 control、0.1%到達反復数、linked AVX2 loopと必須検証 |
| C2 評価 | [P1 厳密EV/BRのf64 lane batch](p1-efficiency-2026-10/eval-speed-20261009/README.md) | 2026-10-09。C2、交互OLD/NEWの評価中央値、3 storageのbit一致、Full Flopのmetrics・全保存payload比較 |
| C1・C2受入 | [P1 C1・C2のGCP受入](p1-efficiency-2026-10/gcp-accept-20261009/README.md) | 2026-10-09。c2d-highcpu-32の16・32 threadで新旧交互。i16の0.1%potまで0.81〜0.83倍、評価1回0.80〜0.85倍、f32の1反復は不変 |
| S5 storage順 | [P1 CFR batchのstorage順走査（S5）](p1-perf-2026-10/storage-order-20261013/result.json) | 2026-10-13。main baseline・変更前・変更後の25条件でNashConv bits一致、必須検証とrecursive bit回帰が合格。16 threadの交互3回中央値は参考値のみ。受入はAWS受入。表は4 bytes/action＋Vec余剰capacity |
| engine回帰修正 | [P1 engine hot-loop regression](p1-perf-2026-10/engine-regression-20261013/results.json) | 2026-10-13。16 threads、各variant交互3回。fused regret deltaと量子化iteratorを戻し、action値の0初期化と子順加算を復元。main比中央値f32 0.976倍、i16 0.990倍、mixed 1.002倍。25条件NashConv一致・必須検証合格。AWSでの確認はAWS受入 |
| review修正受入 | [P1 review修正のAWS受入](p1-review-fixes-2026-10/aws-accept-20261013/README.md) | 2026-10-13。c6a.8xlargeの16・32 threadで新旧交互。engine sliceの1.13〜1.33倍の回帰を見つけて戻した。最終の1反復は旧の0.96〜0.99倍、S5は約0.98倍、c_gtowbの0.1% potまでは0.994倍。反復数・NashConvはbit一致 |
| C4 nodelock後の性能 | [P1 nodelock後の点検と高速化・省メモリ化](p1-efficiency-2026-10/nodelock-perf-20261029/README.md) | 2026-10-29。nodelock前後でprofileの無いrunの1反復・peak・反復数は不変で出力はbit一致（評価だけ32 threadで1.01〜1.02倍）。採った8 commitをc6a.8xlarge Spotの16・32 threadで交互に測り、i16の1反復0.77〜0.83倍、評価0.84〜0.91倍、build後memory 0.30〜0.41倍、peak 0.73〜0.97倍、lock付きrunの0.1% potまで0.85〜0.87倍。不採用7件と、On-demand・Spot回収を含む機械の記録 |
| C6 THP助言 | [P1 Transparent Huge Pagesの検討](p1-efficiency-2026-10/huge-pages-20261029/README.md) | 2026-10-29。Linuxで64 MiB以上のregret・戦略arenaへ`MADV_HUGEPAGE`。THP既定`madvise`のc6a.8xlargeで交互5回、1反復が8条件とも1.5〜6.8%短く、peakは不変、出力はbit一致。全体設定never/madvise/alwaysの比較も記録 |
| P1の時間・費用・誤差（2026年11月） | [全改善の採否・再現手順・Spot費用](p1-improve-2026-11/README.md) | 指定した線の解き直し、盤面reportの3変更、独立盤面の並列実行を、river検算・保存方策の再利用・採用しなかった解法と区別して記録。11月10日の事前計測から11月22日の最終比較までを含む |

### storage・memory

| 機能・判断 | 実験 | 確立したこと |
|---|---|---|
| PF2・PF3 精度床の判断 | [P1 i16 precision](p1-perf-2026-10/i16-precision-20261007/README.md) | 2026-10-07。V0〜V4、River 3000 / Turn 1500、確率的丸めとhand列指数の比較。PF2・PF3の根拠。試作sourceは削除済み |
| PF2・PF3 mixed storage | [P1 i16-f32avg storage](p1-perf-2026-10/mixed-storage-20261007/README.md) | 2026-10-07。T6、regretの旧i16 bit一致、checkpoint v5、旧f32/i16のv2 payload比較、Turn 3000反復と3 backendの資源見積り |
| C5 memory見積り | [P1 memory見積りの較正](p1-efficiency-2026-10/memory-estimate-20261029/README.md) | 2026-10-29。常駐量（process・compiled game・profile slot・thread scratch）とcheckpoint encoderを数えた見積りの較正（p1_bench 80 run）と、31件のsolveのmax RSSとの照合。新しい見積りは全件でmax RSS以上（flopの大きい木で1.01〜1.16倍）、変更前は最大5.1 GiB不足。c6a.8xlarge Spot |
| PF11 autoがi16を選ばない | [P1 storageの収束と計算量](p1-efficiency-2026-10/storage-floor-20261029/README.md) | 2026-10-29。f32・i16-f32avg・i16の長い収束曲線と0.2〜0.01% potへの到達、32 threadの1反復（flop_srp 0.156 / 0.137 / 0.135秒、c_gtowb 0.744 / 0.632 / 0.613秒）。i16は後半に0.02〜0.09% pot付近で停滞・悪化し、i16-f32avgは0.005〜0.03% pot付近まで下がる。floorを事前に予測する規則は得られずPF11を維持。c_gtowbの深い曲線はSpot回収で未完 |

### 収束・既定値

| 機能・判断 | 実験 | 確立したこと |
|---|---|---|
| 収束基準 | [P1 0.1% potまでの収束](p1-perf-2026-10/convergence-20261007/README.md) | 2026-10-07。GCP 32 threadsでschedule別・i16・DCFR係数掃引の0.1%到達、gtow_b 575 iteration、CLI全体の新旧比較 |
| PF5・PF6 CFR精度 | [P1 CFR passの精度（f32化）とT8a](p1-perf-2026-10/cfr-precision-20261007/README.md) | 2026-10-07。f32 kernel・norm f32の1 iteration 9〜10%短縮と0.1%到達、深い目標の曲線、thread間一致。bit一致T8a候補の不採用。PF5・PF6の根拠 |
| PF5・PF6 f32既定受入 | [P1 GCP受入（T9 f32既定・T10 regret解放）](p1-perf-2026-10/accept-t9-t10-20261007/README.md) | 2026-10-07。`"f64"`の旧版bit一致、f32既定の0.1%到達10〜20%短縮、T10の出力一致と保存peak、gtow_aを64 GB機で0.1%まで、thread scaling・profile |
| PF4・PF7・PF8 DCFR既定 | [P1 DCFR係数の掃引とPDCFR+](p1-perf-2026-10/dcfr-pdcfr-20261007/README.md) | 2026-10-07。DCFR係数の掃引と10の木・3 storageでの確認（PF7の根拠）、旧i16のreset依存（PF8の根拠）、PDCFR+試作（T11）の不採用 |
| PF10 自動評価間隔 | [P1 目標到達の評価間隔](p1-perf-2026-10/adaptive-check-20261008/README.md) | 2026-10-08。保持した131本の収束曲線で適応的な評価間隔を模擬（0.1%までの費用 平均0.957倍・最悪1.004倍）。PF10の根拠 |
| PF9・PF10 保存・評価 | [P1 GCP受入（T14 保存並行・T15 適応評価・T16 prefault）](p1-perf-2026-10/accept-t14-t16-20261008/README.md) | 2026-10-08。gtow_bのprocess全体625.6→572.0秒（最後のcheckpoint無しで496.0秒）、auto評価で停止まで3%短縮、確保直後の3 iteration 10.7→3.7秒、`.sol`生成中のprofile |
| 同梱木の既定 | [P1 木の雛形の資源と時間](p1-efficiency-2026-10/templates-20261009/README.md) | 2026-10-09。GTOWに倣ったSRP・3BP・4BPと従来の同梱例を16・32 threadで0.1%potまで。同梱flop_srpを置き換えた根拠（時間5.4分の1、peak 6.7分の1） |

### nodelock・profile

| 機能・判断 | 実験 | 確立したこと |
|---|---|---|
| D8・NL3 頻度目標 | [P1 N4 River頻度とEV loss順lock](p1-nodelock/n4-frequency/README.md) | 2026-10-28、2026-10-29にcommit済み`853a46c0`から再実行。3目標の頻度誤差（全て絶対0.01以内）、素朴なcombo lockとのseat別BR利得・真のEV比較。旧partial実行とはbit一致せず、最大差は頻度0.0028、真EV 0.00037 BB、λ 0.012（旧作業木が残らず原因は特定不能） |
| C5 profile付き両seat評価 | [P1 profile付きrunの両seat同時評価](p1-efficiency-2026-10/profiled-dual-eval-20261029/README.md) | 2026-10-29。lock・incentive付きrunの評価を両seat同時の走査に。16・32 threadの交互計測で評価1回0.87〜0.91倍、評価が足すpeak 112〜259 → 18〜42 MiB、評価値とsolveの出力はbit一致。c6a.8xlarge Spot |
| PF12 部分木solveの根拠 | [freeze_upstream部分木の実験](p1-efficiency-2026-10/subtree-freeze-20261029/README.md) | 2026-10-29。固定祖先の下の最大対象部分木だけを走査する試作（`p1_bench --subtree-only`、`1530db00`）。全木走査と50・200反復でbit一致。1反復はlock_flop 0.66倍、lock_turn 0.34〜0.38倍、深い1 node 0.007倍。全木NashConvが部分木分と基準解の残差の和になることと製品化の論点 |
| PF12 部分木solve | [freeze_upstream部分木の製品経路](p1-efficiency-2026-10/subtree-freeze-product-20261029/README.md) | 2026-10-29。全木0.1% potまでのsolveが旧全木freeze比でflop lock 0.66倍、turn lock 0.17〜0.18倍、深い1 node 約0.001倍、process全体0.30〜0.77倍（c6a.8xlarge Spot、32 thread）。報告値と独立した全木評価の差は最大1.2e-8 BB。freezeの無いrunはbit一致。残る時間はcheckpoint・`.sol`保存と基準戦略の読出し |
| C8 部分木storageと見積り | [freeze_upstreamのcompact storage](p1-efficiency-2026-10/subtree-storage-20261029/README.md) | 2026-10-29。部分木modeの反復stateを部分木の分だけに（checkpoint v8）。旧`853a46c0`→新`b74962db`の交互2回でprocess時間はflop 0.94〜0.95倍、turn 0.76倍、深い1 node 0.64倍、頻度目標0.79倍、max RSSはそれぞれ0.91、0.66、0.44、0.94倍。頻度目標は部分木で更新し達成頻度・λが旧全木と一致。selectorを解決する見積り（`214df3a9`）は全件max RSS以上で1.07〜1.37倍。c6a.8xlarge Spot、32 thread |
| NL8 線の解き直し | [`freeze_upstream.line`の製品経路](p1-improve-2026-11/line-resolve-product-20261110/README.md) | 2026-11-10。全handに1つの行動を与えるlockの先を、線のnodeのpot基準で止め、行動の先の部分木だけを反復する（指定した時だけ）。Turn木と4-bet potのFlop木の19本すべてが線のnodeのpotの0.1%以下で止まり、旧経路で53・96反復だった線は172・205反復。親がrootの線は木全体376反復・1.76秒が275反復・0.30秒。`--line`なしの4本は旧binaryとbit一致。手元のPCだけで、時間は参考値。3-bet potのFlop木は未実行 |

### artifact・I/O

| 機能・判断 | 実験 | 確立したこと |
|---|---|---|
| T3 checkpoint逐次保存 | [P1 checkpoint・solution逐次保存](p1-perf-2026-10/streaming-save-20261006/README.md) | 2026-10-06。v4直接resume、v2 packed block bit一致、保存peak/time、新旧CLI比較 |
| T3b 戦略逐次保存 | [P1 `.sol`戦略block逐次出力](p1-perf-2026-10/sol-strategy-stream-20261007/README.md) | 2026-10-07。T3b、戦略保持除去、v2 payload・固定wall圧縮bytes一致、資源見積りとFlop peak/time |
| T3c 戦略並列生成 | [P1 `.sol`戦略block並列生成](p1-perf-2026-10/sol-strategy-par-20261007/README.md) | 2026-10-07。T3c、上限付き1 batch、旧新payload・同thread圧縮bytes一致、2組のFlop計測と資源見積り、既存thread間codec差 |
| T19 値block符号化 | [P1 `.sol`の値block符号化（T19）](p1-perf-2026-10/sol-encode-20261008/README.md) | 2026-10-08。保存の律速は書き手threadの1 byteずつのserialize。EV workerで一括符号化し、tmpfsで停止後の保存20.7→13.8秒、payloadはbit一致 |
| SOL-14 export・compare | [P1 artifact読込みの木再構築・bulk export・compareの短縮](p1-io-2026-10/export-rebuild-20261012/README.md) | 2026-10-12。並列の木構築とpreflight省略で、c013の1 node exportを38.6→5.8秒にした。c001の`actions --node all`は837.6→3.3秒、c013のcompareは123.9→21.7秒。出力はbyte一致した。node索引（v4）と`.sol` size削減（5〜8%）は見送った |
| SOL-14 .sol v4 | [P1 `.sol` v4: 木とindexの保存](p1-io-2026-10/sol-v4-20261013/README.md) | 2026-10-13。読込みで木を再構築しない。c013の1 node exportは5.8→0.41秒、peakは2.8→0.66 GB。c001は0.84→0.06秒。compare c013は21.7→17.8秒。`.sol`はc001で8.3%、c013で3.9%縮んだ（level 3＋u16 shuffle）。出力はbyte一致した。v3以前は再solveを案内して拒否する |

### 配布・packaging

| 機能・判断 | 実験 | 確立したこと |
|---|---|---|
| Preflopを含む配布の手順8 | [製品CLIの通し（2026-12-26）](p2-verify-2026-11/cli-e2e-20261226/README.md) | 6人cash、6人ICM、9人ICMで、短い2 passと再開から、照会・derive・HU Postflopのsolveとsummary出力まで確認。入力、資源の見積り、実測、手引きとの不一致を記録 |
| RD6 CPU基準 | [配布バイナリのCPU基準（SOL-40）](release-2026-10/cpu-baseline-20261015/README.md) | 2026-10-15。i7-10700KFでx86-64・v2・v3・nativeを交互3回。NashConvは4種でbit一致。flop_3bp 16tでv3はx86-64の0.76〜0.83倍（native同等）、v2は0.81〜0.96倍。共有PCで雑音大。RD6（v3と`compat`のv2を配布）の根拠 |
| D7・RD1–RD6 v0.1.0受入 | [P1 v0.1.0の受入（SOL-46）](release-2026-10/v0.1.0-acceptance/README.md) | 2026-10-15。release workflowは6 buildとsmokeがsuccess。`--include-ignored`の受入は1071 pass（P2の1件はSOL-47として除外）。初めて実行したignored試験の不備を3件直した |
| RV1–RV3 v0.2.0受入 | [P1 v0.2.0の受入（SOL-58）](release-2026-10/v0.2.0-acceptance/README.md) | 2026-10-29〜30。release workflowは6 buildとnoticesがsuccess（第三者表記を再生成）。`--include-ignored`の受入はP2の1件（SOL-47）を除外。配布archiveのGUIで、profile編集・Lock & re-solve・上流固定・River再solve・待機中runのcancelと再起動を確認 |

### 品質・参照

| 機能・判断 | 実験 | 確立したこと |
|---|---|---|
| P1 同一木の外部比較 | [P1とpostflop-solverの同一木比較](p1-efficiency-2026-10/pfs-compare-20261009/README.md) | 2026-10-09。decision nodeまで一致させたriver・turn・flopで、P1の0.05%potまでの時間は0.28〜0.48倍（反復0.36〜0.74倍、1反復0.61〜0.77倍）。残る差は評価の費用・i16・thread scaling |

### P2（方式・品質は未確定、D5）

[P2方式計画](../docs/plans/p2-method-redesign.jp.md)のP2D1〜P2D8は候補の判断であり、製品方式の確定を意味しない。

| 機能・判断 | 実験 | 確立したこと |
|---|---|---|
| S4の判断材料、L1の抽象化の選択 | [P2方式の再設計の実験索引](p2-method-2026-10/README.md) | 2026-10-06〜。索引のREADMEの「現在地」に、実装の既定、実験の基準、KPIの候補をまとめ、実験を「現行の根拠」と「アーカイブ」に分けた。数値は[物差しの一覧](p2-method-2026-10/metrics.md)のIDで読む（KPIは`m-kpi`、計画のP2D10）。大きいfileの置き場所と、2026-10-29に消したfileは[artifacts.md](p2-method-2026-10/artifacts.md) |
| L1の抽象化の作り直し（条件の一貫性と資源の段） | [P2抽象化の作り直し（2026-11）](p2-abstraction-2026-11/README.md) | 2026-11-04〜。進行中。目的・Phaseごとの文書に分けた（入口のREADMEから辿る）。条件K1〜K8の木と参照の解。[Phase 1](p2-abstraction-2026-11/phase1.md)ではSB-nを選んだが（C14）、新しいK1の木でのPhase 2ではどの段でも今の製品の決め方`olh`（S0）が最も正確だったので、基準をS0に戻した（C17）。木とsizeはlocal-only |
| P2の計算資源（2026-12） | [同じ計算で更新領域と途中評価を減らす](p2-efficiency-2026-12/large/README.md) | 2026-12-18〜25。HU更新領域を片側に限定し、一様な平均の評価と3人の役判定を軽量化。3人・4人Cash、4人ICMで平均戦略と評価を照合。学習則・学習board数・割引は製品の既定のままを最終版とした（利用者の判断、2026-12-25）。方式の比較には評価board 4,096枚が必要（[採点の枚数](p2-efficiency-2026-12/large/README.md#小型の木で方式を比べる前に採点の枚数)）。外部の解と比べた値はlocal-only |
| P2の検証（2026-11）：改善策を順に確かめる | [P2の改善策の検証（2026-11）](p2-verify-2026-11/README.md) | 2026-11-11〜。進行中。2026-11-28から、精度の見直しで挙げた6つの方策を本線にしている（[計画](p2-verify-2026-11/plan.md)）。入口のREADMEから、[まとめ](p2-verify-2026-11/summary.md)、判断、費用、計画、用語と、下の各実験へ辿る。参照（外部の解）と比べた数値と、参照に由来するmenuで測った数値はlocal-only |
| P2の検証（N6）：解の選び方と判断に届く誤差 | [seedだけが違う2つの解のクロスプレイと、判断に届く誤差](p2-verify-2026-11/n6-crossplay-20261119/README.md) | 2026-11-19。E2のseedの対（10月の設定）で、Preflopを席ごとに入れ替えたときの値の変化は0.05 bb/100以下（NashConvの約40分の1）。Preflopの判断で最善が入れ替わる大きさなのは、seedの差ではなくleafの誤差。報告は[REPORT.md](p2-verify-2026-11/REPORT.md)。再現状態partial |
| P2の検証（W）：外部のICMの解との比較 | [外部のICMの解と同じ卓を解いて、Preflopをnodeごとに比べる](p2-verify-2026-11/w-wizard-icm-20261119/README.md) | 2026-11-19。参照のmenuをnodeごとのruleにするgeneratorを作り、木は参照が示す全nodeで一致した。木はL1のleaf 272、slot 4.79億。手元のPCの記憶の上限に収まらないので、AWSのSpotで2000 + 2000 iterationを解いた（約$4.5）。最後の解のNashConvは0.00205。3点で比べ、参照との差は収束不足ではなく、blindがcallして3人以上でflopに進む判断に集まった。比較の数値はlocal-only。再現状態partial |
| P2の検証（P2D2）：3人以上のflopのleaf | [3人以上のflopのleafの採点と、2人のleafの差の読み替え](p2-verify-2026-11/leaf3-transfer-20261121/README.md) | 2026-11-19〜21。Wの差の原因は、3人以上のflopをcheckdownの値で終える決まりだった。実験用のmode `--l1-leaf3-transfer`（既定はoff）は4つの点検を通り、Wの木の解き直し（1000 iteration、約$1.15）で先に決めた基準を全部満たしたが、引きすぎた。平均を取るrangeは原因ではない。利用者の選択で、原因の確認までで区切った。製品のP2D2は変えていない。再現状態partial |
| P2の検証：3人以上のleafの作り直し（U11） | [自前の3人の正解と、BとCの解き直し](p2-verify-2026-11/leaf3-self3-20261122/README.md) | 2026-11-22。自前の3人のPostflopの道具（手元、$0）では、BとCが3人のleafの差を半分程度まで当てた。Wの木の解き直し（各1000 iteration、計約$2.2）では、どちらも先に決めた基準を全部は満たさなかった。cashの確かめは行わず、Dの段を伺っている。製品の既定は変えていない |
| P2の検証：3人のflopのleafを学習の中で解く（Dの段、U12・U15・U16・U19〜U21） | [Dの段：3人のflopのleafを、学習の中で解く](p2-verify-2026-11/leaf3-d-20261123/README.md) | 2026-11-23〜25。実験用のmode `--l1-leaf3-transfer d`（既定はoff）は、100 iterationごとに3人のleafを全部、粗い3人のPostflopで解き直す。手元の確かめで、classを固定したときのflopの重みの誤りを見つけて直した。Wの木の解き直し（1000 iteration、約$2.26）では、主の基準、守りの4群、3人以上のflopの割合は満たしたが、M3は3群とも外れた（blindのcallの値が低すぎる）。3人のPostflopを細かくしても（raise、2 size、64 bucket）blindの値はほとんど動かない。K1のcash（約$1.8）ではNashConvの基準は満たしたが、3人以上のflopの割合がoffの約7倍になった。cold callのあるcashの外部の解の木（約$3.28）では、戦略の距離と3人以上のflopの割合は参照に近づいたが、callの値は外れた。原因の調べ（約$2.45）で、外れは打たない手の値の測り方から来て、実際に打たれる手ではDのほうが参照に近いと分かった。NashConvが大きいのは主に収束の遅さによる。製品の既定は変えていない |
| P2の検証（N4）：複数sizeの値を挟む | [N4: bracketing a multi-size tree by two one-sided trees](p2-verify-2026-11/n4-size-bracket-20261119/README.md) | 2026-11-19〜21。K1の3betのL06の9 flopで、不等式は全部成り立った。挟む幅は平均0.34% pot（うち約0.20は解の誤差）、値の差は0.07、classごとの差は0.84と0.67で、挟む方法ではclassごとの差を測れない。SRPはL01の16 flopで複数sizeの正解を0.1% potまで直接解いた（約$2.53。数値はlocal-only）。記録は英語。再現状態partial |
| P2の検証（Step 4）：S0とSB-nの比べ直し | [Step 4（SB-nの選び直し）のStage B：jobと起動の経過](p2-verify-2026-11/step4-sb-20261121/README.md) | 2026-11-21〜22。正解12本を0.1% potで解き直し（B0）、SB-nを1因子ずつ選び直し（B1）、128 boardで比べ直した（B2、SA）。正解の精度を上げてもS0とSB-nの優劣はほぼ変わらない。選び直しで変わるのはSPRの低い5 line（4 × 8・規則なし）だけで、12本全体では128 boardでS0との差が範囲内になったが、K1とK3ではS0のほうが良いまま。AWSのSpotで約$3.70。結果は[まとめ](p2-verify-2026-11/summary.md)の問い5にあり、数値の詳細はlocal-only。再現状態partial |
| P2の検証（U23、U24）：見えている札だけで組を決める | [組を決めるときに、まだ配られていない札を使わない](p2-verify-2026-11/public-cards-20261127/README.md) | 2026-11-27〜28。L1がflopとturnの組を決めるとき、まだ配られていない札と重なる手を母集団から抜いていた。見えている札だけで決める実験用のmodeを足し、Step 4と同じ12本・同じ正解で今のS0と比べた。D1では範囲内、128 boardでは少し良く、悪くなったlineは無い。2人の小さい木（B6）では、Preflopの戦略の違いはseedの違いより小さい。標本を増やすと悪くなる現象は直らない。利用者の判断で製品の決め方にした（P2D15）。手元だけ（$0）。lineごとの数値はlocal-only。再現状態partial |
| P2の検証（方策2、U26・U27）：実際の配り方での採点 | [実際の配り方での採点を、2人のflopの木まで延ばす](p2-verify-2026-11/real-deal-20261128/README.md) | 2026-11-28〜29。2人でflopへ行くleafのある木の解を、入力のgameの配り方で採点する実験用の評価（`trunk_solve --real-deals`）を足した。2人の木（B6）ではmodelと一致した。6人・20bbの木（B7、1,000 iteration）では、modelは席の値を高く見ていて、BBで2.7 bb/100、6席の和で5.6 bb/100だった。製品の大きさの木（100bbのK1、2,000 iteration、AWSのSpotで約$2.46）でも、BBで1.9、6席の和で6.1 bb/100だった。6〜7割は全員foldの回数の見積りから来る。付け込める量の下限はB7で0.32、K1で0.90 bb/100で、大きいとは示せなかった。大きいfileはgit管理外でhashを記録。再現状態partial |
| P2の検証（方策3、U28）：3人のflopの値の診断 | [方策3：3人のflopを学習の中で解く（Dの段の再開）](p2-verify-2026-11/leaf3-m3-20261129/README.md) | 2026-11-29。実験用の3人の道具（既定はoff）の指摘（配れないclassがあると残りのclassも飛ばす）を直した。保存したDの段の表には影響が無かった。保存した解のleaf 14本を1本ずつ測った。leafの解は足りている。範囲の外の手の値は42席のうち30席で低すぎ、手をまとめずに直接解いた値との共通の差はpotの1.5〜3.6%だった。範囲の中の手の共通の差は0.3〜0.8%である。classごとの応じ方の値と共有の戦略の値を混ぜる形（`--l1-leaf3-d-own`、既定はoff）は、別のleafとflopで、3つの木のうち2つで先に決めた条件を満たした。組を増やすと、範囲の外の手はかえって悪くなる。手元だけ（$0）。Preflopの解への効き方は未測定。製品の既定は変えていない。再現状態partial |
| P2の検証（方策6、U29〜U32）：foldした席の札の補正 | [方策6の試し：foldした席の札を、残りの席の配り方に入れる補正](p2-verify-2026-11/fold-cards-m6-20261129/README.md)、[次の段：補正をsolverに入れて、B7を解き直す](p2-verify-2026-11/fold-cards-m6-20261129/stage2.md)、[補正を入れて、K1を解き直す](p2-verify-2026-11/fold-cards-m6-20261129/k1.md) | 2026-11-29。modelが席の値を高く見る原因（foldした席の札を山に残す）を直す近似の補正を、解は変えずに、保存した解（K1、B7）の上で測った（example `fold_cards`）。全員foldで終わる所の値の誤差は、6席の和でK1が4.12 → 0.44 bb/100、B7が3.31 → 0.34 bb/100になり、先に決めた「効く」に当たった。2人で終わる所は「一部効く」。次の段で、補正をsolverの実験用のmode（`fold_cards`、既定はoff）に入れ、B7（20bb）をcloudで解き直した（約$1.75）。modelの値の誤差は、6席の和で5.59 → 0.61 bb/100。先頭のraiseはHJ〜SBで0.5〜1.5点減り、seedのゆれより大きい。実際のgameで付け込める量の差は、示せなかった（+0.21 ± 0.26）。1 iterationは約3割長い。K1（100bb）もcloudで解き直した（約$3.79）。modelの値の誤差は6.05 → 0.69 bb/100。今の解は、補正を入れたmodelの応じ方に、実際の配りで3.60 ± 0.64付け込まれ（「大きい」）、解き直した解は2.48 ± 0.56で、差（+1.12 ± 0.84）は示せなかった。1 iterationは約1.5%長いだけである。外部の解との距離は、全体では変わらなかった（数値はlocal-only）。製品の動きと仕様は変えていない。K1の設定と解はlocal-only。再現状態partial |
| P2の検証（方策6の続き、U33）：残った相手同士の札の重なり | [方策6の続き：残った相手同士の札の重なりを数える](p2-verify-2026-11/disjoint-hands-20261130/README.md) | 2026-11-30。利用者が、補正を製品に入れる方向で進め、もう少し正確にすると決めた。3人以上で残る所で、相手同士が同じ札を持つ配りを数えない実験用のmode（`disjoint_hands`、既定はoff、`fold_cards`と一緒に使う）を足した。Postflopを打たない6人・20bbの木（B3）で、3つのmodelの値を実際の配りと比べた。全員が同じ確率で打つ戦略では、3〜5人で残る所の誤差がSEの中に入った（6席の値の和は1.14 bb → 0.00007 bb）。解けた戦略でも、3人で残る所の卓全体の誤差が+0.30 → +0.00 bb/100になった。時間は`fold_cards`に対して約6%増える。今のmodelの解は、補正を入れた応じ方に、実際の配りで0.50 ± 0.15付け込まれ、補正を入れた解では、SEの3倍に届く応じ方が無かった。補正を2枚の組ごとに持つ形は、今の形と差が無かった。残る誤差でいちばん大きいのは、foldした席の札がboardに出ない分である（2人で残る所で、6席の絶対値の和1.7 bb/100）。6席とも約2割の手で始める設定では、補正を入れて解いた解のほうが、実際の配りで多く付け込まれた。手元だけ（$0）。製品の動きと仕様は変えていない。解いた戦略と採点の元のJSONはlocalだけ。再現状態partial |
| P2の検証（方策6の続き、U34）：狭いrangeの形、boardの分、製品の既定 | [方策6の続き：狭いrangeの形とboardの分を直し、製品の既定にする](p2-verify-2026-11/board-cards-20261201/README.md) | 2026-12-01。どこかの席のrangeが全部の手でないとき、foldした席の線の確率を2つの山での配りの数の比として数えるように、solverの形を直した（全部の手の木の値はbit単位で同じ）。foldした席の札がboardに出ない分を、T2をboardのrankごとに分けた表と1次の近似で、Preflopで2人が残るshowdownに入れた（`board_cards`）。Postflopを打たない6人・20bbの木（B3）では、modelの値の誤差（6席の絶対値の和）が4.56 → 0.74 bb/100になり、SEの和（1.03）の中に入った。3つを合わせたmodelで解き直した解は、前の解（`disjoint_hands`）が実際の配りで1.00 ± 0.16付け込まれた応じ方に、付け込まれなかった。6席とも約2割の手で始める設定では、付け込める量の下限が62.63 → 1.94 bb/100になった。時間はboardの分で約1%増える。chip EVのtrunkで`[solver] bunching`を既定onにした（製品の規範の変更）。手元だけ（$0）。解いた戦略と採点の元のJSONはlocalだけ。再現状態partial |
| D5 暫定方式の比較基準 | [暫定方式のseed間の差](p2-method-2026-10/legacy-seed-noise/README.md) | 10倍の計算で深さ0〜4のseed差は概ね縮むが、深さ7は0.83倍にとどまる。再現状態partial |
| P2D1・P2D2 L0表 | [L0 hand-class tables](p2-method-2026-10/trunk-tables/README.md) | T2の全entryの整合性と一部の総当たり、T3の標本値を検査 |
| P2D1 モデル内評価 | [L0評価器の検査と暫定方式の測定](p2-method-2026-10/l0-evaluator-check/README.md) | 独立計算との一致を検査。B3の暫定解は10倍の計算でNashConvが約1/6.5 |
| P2D1 L0誤差 | [L0の誤差の測定](p2-method-2026-10/l0-real-check/README.md) | L0の値と最適応答を入力ゲームで評価し、モデル誤差と標本誤差を分けた |
| P2D1 実ゲームでのBR | [入力のゲームでの最適応答](p2-method-2026-10/real-br-fit/README.md) | B3のclass単位NashConvを0.0395 ± 0.0009の下限と0.0445の上振れ推定の間に絞った |
| P2D1 trunk DCFR | [trunkのDCFR solver](p2-method-2026-10/trunk-solver/README.md) | B1の目標とB3の時間・解を測定し、評価器と整合を確認 |
| P2D7 solver内近似 | [trunk solverの高速化](p2-method-2026-10/trunk-speedup/README.md) | B3で近似solverのNashConvは厳密solverの0.97〜1.02倍で採用条件を満たした |
| P2D8 L1評価 | [L1の核と評価器](p2-method-2026-10/l1-core/README.md) | 総当たり参照との一致を検査。B6の評価のばらつきとB7の費用を測定 |

### 品質・参照の境界

| 機能・判断 | 実験 | 確立したこと |
|---|---|---|
| D5 P2品質未認定 | [旧Multiway品質の保持証拠](multiway-2026-09/quality-evidence/README.md) | 有限fitの検出力と限界。全Preflopの品質は未認定。判断は[品質判断](multiway-2026-09/quality-decision.md)を参照 |
| SOL-8 参照fixture・RD7 | [公開可能なfixture関連資料](hu-postflop-reference/fixtures-2026-10/) | 6件の木の統計と取得・比較script。GTOW由来の比較値等はlocal-only、非配布 |
| P1の独立なriver検算 | [定和riverのsequence-form LP](p1-improve-2026-11/river-sequence-lp-20261122/README.md) | 2つの小さい公開ゲームで両席の方策を製品に戻し、独立double BRと比較。有限精度・狭いrangeの検算で、rake付き一般和やfull flopのoracleではない |

## 詳細・履歴

以下は不採用・後継に置換・過去の診断・local-onlyの記録。記載された判断は当時の条件に限る。
各報告の「次」「active」「完了」は当時の記述で、現在の開発優先順位や実行許可ではない。

### P1の不採用・過去の比較

| 状態 | 記録 | 内容 |
|---|---|---|
| historical-only | [P1 GCP新旧計測（T1＋T2）](p1-perf-2026-10/gcp-ab-20261006/README.md) | 2026-10-06。c2d-highcpu-32で1〜32 threads、Flop木5.3〜5.8倍・評価約10倍・peak 1/2.7、同梱Flop例が64 GB機で解ける |
| 不採用 T17 | [P1 f32終端kernelの依存chain短縮（T17）と相手reachの0の割合](p1-perf-2026-10/f32-kernel-ilp-20261008/README.md) | 2026-10-08。1・16 threadsで約5%速いが32 threads（SMT）で2〜3%遅く不採用。評価された終端でも相手handの64〜86%はreach 0。T18の根拠 |
| 不採用 T18 | [P1 f32終端kernelで相手reachの0を飛ばす（T18）](p1-perf-2026-10/f32-sparse-reach-20261008/README.md) | 2026-10-08。従来のf32とbit一致。kernel単体0.74〜0.79倍、1・16 threadsで約6%速いが、32 threadsの0.1%到達は0.99〜1.06倍で不採用 |
| historical-only 診断 | [P1 32 threadsでの1 iterationの内訳](p1-perf-2026-10/smt-breakdown-20261008/README.md) | 2026-10-08。memory帯域は律速でない。終端kernelが約半分、32 threadsではその半分以上が自身のhandのloop。戦略和の加算は約4%。T20の根拠 |
| 不採用 T24 | [P1 combo順の密配置でf32の包除和とfold kernelをvector化する（T24）](p1-perf-2026-10/dense-compat-20261008/README.md) | 2026-10-08。kernel単体は全supportのrangeで0.52〜0.89倍だが、実際の木で32 threadsの1 iterationが1.12〜1.14倍、目標到達1.14〜1.16倍に遅く不採用。kernel benchは実際のrangeでも測る |
| 不採用 RBP・MCCFR・PGO | [P1 RBP・MCCFR warm start・PGO](p1-efficiency-2026-10/rejected-20261009/README.md) | 2026-10-09。刈れる仕事は最大約25%で、RBPは全変種で目標到達が遅い。MC warm startは20,000反復でも7%pot。PGOは速くならない |
| v4に置換 | [P1 `.sol` v3の索引付きchunkと部分読込み（SOL-14）](p1-io-2026-10/sol-index-20261012/README.md) | 2026-10-12。c001/c013のexportを22→3.2秒・92→38.6秒、peakを4.3→0.33 GB・10.7→2.8 GBに縮めた。summaryはmetadataだけで0.04秒。export出力はbaseとbyte一致した。`--node`の繰り返しで4 nodeを1回の読込みで出せる |
| 不採用 C6 AVX-512 | [AVX-512 CPU基準の比較](p1-efficiency-2026-10/avx512-20261029/README.md) | 2026-10-29。Zen 4（c7a）とSapphire Rapids（c7i）でx86-64-v3・v4・nativeを交互3回。i16の評価はv4で最大約14%短いが、1反復はAMDで全条件v3より遅く、5%以上の一貫した改善なし。NashConvは全variantでbit一致。v4配布は追加しない |
| 不採用 C6 relock warm start | [relock warm startの実験](p1-efficiency-2026-10/relock-warm-start-20261029/README.md) | 2026-10-29。checkpoint全引継ぎはincentive_turnで0.1% potまで385→81反復だが、lock 3種では増え、対象nodeの戦略差が残る。regret保持・sum消去・反復番号0は4 profileとも0.91〜0.98倍の反復。warm開始の初期化はlock_flopで約8秒（bench）。試作sourceは`3f153de6`。利用者決定（2026-10-29）で見送り |
| 不採用 C7 warm startの収束差 | [relock warm start: 収束差と適用範囲](p1-efficiency-2026-10/relock-warm-start-bias-20261029/README.md) | 2026-10-29。turn incentive（+5% pot）でwarm・coldの差は0.01% potまでに真EV −0.00019 / −0.00038 BB、到達重み付き戦略差0.018へ縮み、cold自身の0.05%→0.01%の変化（0.040）より小さい。残る差は接戦hand。効果はturnの小さいincentiveだけで、+20% pot・flop incentive・lock併用では無いか遅い。checkpointは3.03 GB、setupが約6.8秒増える。試作sourceは`b0bc637b`。利用者決定（2026-10-29）で見送り |

### 旧Multiway・参照

旧Multiwayは再構築前の記録で現行方式の品質認定ではない。[当時の詳細索引](multiway-2026-09/README.md)も参照。

| 状態 | 記録 | 内容 |
|---|---|---|
| historical-only | [Multiway抽象化](multiway-abstraction-2026-07/README.md) | 旧K128/current-streetの由来。現行P2はD5のとおり方式未確定 |
| historical-only | [HU Postflop旧参照](hu-postflop-reference/README.md) | 2026-07の比較条件。現行の参照候補は選び直した |
| local-only | [Ks7h2d flopの公開可能な補助出力](hu-postflop-reference/cases/ks7h2d-flop/gw-check-2026-10-09-run.json) | 同caseのREADMEと、`cases/ks7h2d3c8d-river/README.md`はGTOW由来のrange・値を含み非配布 |
| local-only | [P2 L1 6maxの公開可能な集計](p2-method-2026-10/l1-6max/results/time-summary.md) | `p2-method-2026-10/l1-6max/README.md`はGTOW比較を含み非配布。script・集計は同directoryに保持 |
| historical-only | [deep-prefix監査](multiway-2026-09/deep-prefix-audit-20260910/README.md) | 深い枝の保存・監査範囲 |
| historical-only | [条件付き深度](multiway-2026-09/conditional-depth-20260910/README.md) | 希少枝の到達と条件付き評価 |
| historical-only | [配札proposal](multiway-2026-09/preflop-proposal-20260910/README.md) | 条件付き配札と補正、後続実験の共通設定 |
| historical-only | [一判断の逸脱](multiway-2026-09/endpoint-deviation-20260910/README.md) | fitとheld-outの分離、候補のcoverage |
| historical-only | [balanced endpoint](multiway-2026-09/balanced-endpoint-20260910/README.md) | HU 3bet・4betと3人riverの比較 |
| historical-only | [counterfactual](multiway-2026-09/preflop-counterfactual-20260910/README.md) | actual/opponents-prefix、訂正後のbr1結果 |
| historical-only | [平均戦略の深さ](multiway-2026-09/average-depth-20260910/README.md) | 複数seedの平均coverageと費用 |
| historical-only | [Postflop継続](multiway-2026-09/average-continuation-20260910/README.md) | 継続重視proposalの限定試験 |
| historical-only | [相手探索率](multiway-2026-09/opponent-exploration-20260910/README.md) | supportと費用の限定比較 |
| historical-only | [Preflop endpoint基準](multiway-2026-09/preflop-endpoint-20260910/README.md) | rootから深い判断までの診断基準 |
| historical-only | [割引 seed 0](multiway-2026-09/preflop-discount-20260910/README.md) | 周期割引のseed依存性。既定採用なし |
| historical-only | [seed 11](multiway-2026-09/preflop-discount-seed11-20260910/README.md) | 周期割引のseed依存性。既定採用なし |
| historical-only | [seed 29](multiway-2026-09/preflop-discount-seed29-20260910/README.md) | 周期割引のseed依存性。既定採用なし |
| historical-only | [レイズ後の相手列挙](multiway-2026-09/raised-opponent-20260910/README.md) | 全Preflop censusと費用screen |
| historical-only | [全Preflop逸脱](multiway-2026-09/whole-preflop-deviation-20260910/README.md) | 初回の候補fitと全席held-out結果 |
| historical-only | [fit予算校正](multiway-2026-09/whole-preflop-fit-calibration-20260910/README.md) | 16倍fitでの検出力と限界 |
| historical-only | [checkpoint読込み](multiway-2026-09/checkpoint-streaming-20260910/README.md) | streaming読込みの時間・メモリ・状態同一性 |
| historical-only | [checkpoint書込み](multiway-2026-09/checkpoint-write-20260910/README.md) | 借用writerの3組比較と保存バイト同一性 |
| historical-only | [tree初期化](multiway-2026-09/tree-initialization-20260910/README.md) | 木とlayout構築の段階別計測 |
| historical-only | [production初期化](multiway-2026-09/production-initialization-20260910/README.md) | fresh・restoreの並列化と状態一致 |
| historical-only | [dense merge](multiway-2026-09/dense-merge-20260910/README.md) | sweep失敗時rollbackと出力一致 |
| historical-only | [strategy drift](multiway-2026-09/strategy-drift-20260910/README.md) | compact保存のメモリ・時間・値一致 |
| local-only（報告）・historical-only | [multiway-convergence-round4-20260909](multiway-2026-09/multiway-convergence-round4-20260909/c4-performance.md) | GTOW比較を含むREADMEは非配布。リンク先は公開可能な残存資料 |
| local-only（報告）・historical-only | [multiway-convergence-round5-20260909](multiway-2026-09/multiway-convergence-round5-20260909/parallel-traversal.md) | GTOW比較を含むREADMEは非配布。リンク先は公開可能な残存資料 |
| local-only（報告）・historical-only | [simple-depth-coverage-20260910](multiway-2026-09/simple-depth-coverage-20260910/result.json) | GTOW比較を含むREADMEは非配布。リンク先は公開可能な残存資料 |

旧R0工程の証拠（SOL-2資産棚卸し、readiness）と旧ロードマップは再構築で削除し、git tag
`archive/pre-two-products-2026-10-04`に残した。過去の参照比較・Multiway評価の設定は削除済みの旧形式
（`solvers.multiway-preflop/v1`、`solvers.postflop/v1`）で書かれている。
現行CLIは`solvers.nlh/v1`だけを読み、これらを`NLH001`で拒否する。旧成果物の照会・再開もできない。
再実行は各manifestのsource revision、または上記tagからbuildしたbinaryで行う。
新形式への自動変換は無い。現行の条件で測り直す場合は、共通Inputで設定を書き直し、別の実験として記録する。

## 保存する最小セット

新規runはignored `runs/`へ出力する。現行の採否判断・受入・回帰検証で使う実験だけ、
`experiments/<campaign>/<experiment>/`へ次を保持し、この索引から辿れるようにする。

- 問い・関連する作業/要件・採否・適用範囲・未達条件を記した短いREADME。
- 実行設定、source revisionとdirty差分の識別子、seed/予算/環境、実行前宣言。
- 集約結果、検証方法と検証結果、小さい必須入力。これらをignored outputに置かない。
- 現在の相対パスとSHA-256を結ぶmanifest。大型入力は保管先・hash・取得方法、または欠落を明記。
- 再現状態: `verified`（記載手順で再実行済み）、`partial`（必須入力/手順に未検証部分）、
  `historical-only`（過去結果として保持、現手順での再実行を保証しない）。保持hashの検査とsolver再実行は区別する。

旧runの全log・全binary・同一checkpointを機械的に残す必要はない。現在の判断が参照する結論、
負の結果、互換性境界を先に短く残し、参照関係と独自入力の保管状況を確認してから整理する。
untracked/ignoredファイルがGit履歴から復元できるとは限らない。
