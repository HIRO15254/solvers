# 実験・検証の記録

仕様・計画・[Preflopの品質記述](../docs/mw-preflop.jp.md)・コード・CI・進行中の課題が参照する記録と、その再実行に必要な資料を置く。採否・受入条件の正本は[文書索引](../docs/README.md)、作業状態の正本は[Linear](../docs/status.jp.md)からたどる。個別の実験に成功しても、製品全体の品質を認定したことにはならない。

残した記録の設定とツールのフラグは当時のものなので、再実行には記録にあるコミットからビルドしたバイナリを使う（1.0.0では一部の設定キーと実験用フラグを削除した）。GTO Wizard由来の入力・比較値は配布しない。必要なローカル資料がなければ公開チェックアウトだけでは再実行できない。

## 保持する記録

| 分野 | 記録と根拠 |
|---|---|
| P1 solver core・速度 | [性能計画の実測一覧](../docs/plans/p1-performance.jp.md)に、手の領域の縮小、bit一致、CFRと終端の高速化、受入を収録。[GCP新旧比較](p1-perf-2026-10/gcp-ab-20261006/README.md)ではFlopの求解が5.3〜5.8倍速かった。[32 threadsの内訳](p1-perf-2026-10/smt-breakdown-20261008/README.md)は終端が約半分。[11月の改善](p1-improve-2026-11/README.md)は複数盤面の並列実行と保存方策の再利用を区別する。 |
| storage・memory | [資源効率計画の実測一覧](../docs/plans/p1-efficiency.jp.md)、[i16精度](p1-perf-2026-10/i16-precision-20261007/README.md)、[mixed storage](p1-perf-2026-10/mixed-storage-20261007/README.md)、[収束の精度床](p1-efficiency-2026-10/storage-floor-20261029/README.md)、[memory見積り](p1-efficiency-2026-10/memory-estimate-20261029/README.md)。旧見積りは最大5.1 GiB不足、新見積りは測った31件のRSSを下回らなかった。 |
| 収束・既定値 | [0.1% potまでの収束](p1-perf-2026-10/convergence-20261007/README.md)、[f32の受入](p1-perf-2026-10/accept-t9-t10-20261007/README.md)、[DCFR係数と旧i16のreset依存](p1-perf-2026-10/dcfr-pdcfr-20261007/README.md)、[131本の曲線での適応評価](p1-perf-2026-10/adaptive-check-20261008/README.md)、[木の雛形](p1-efficiency-2026-10/templates-20261009/README.md)。 |
| nodelock・profile | [nodelock後の性能](p1-efficiency-2026-10/nodelock-perf-20261029/README.md)、[両席同時評価](p1-efficiency-2026-10/profiled-dual-eval-20261029/README.md)、[祖先固定の部分木solve](p1-efficiency-2026-10/subtree-freeze-product-20261029/README.md)、[部分木storage](p1-efficiency-2026-10/subtree-storage-20261029/README.md)、[指定した線の解き直し](p1-improve-2026-11/line-resolve-product-20261110/README.md)。 |
| artifact・I/O | [checkpoint・solutionの逐次保存](p1-perf-2026-10/streaming-save-20261006/README.md)、[戦略の逐次出力](p1-perf-2026-10/sol-strategy-stream-20261007/README.md)、[戦略の並列生成](p1-perf-2026-10/sol-strategy-par-20261007/README.md)、[値の符号化](p1-perf-2026-10/sol-encode-20261008/README.md)。 |
| 配布 | [CPU基準](release-2026-10/cpu-baseline-20261015/README.md)、[v0.1.0受入](release-2026-10/v0.1.0-acceptance/README.md)、[v0.2.0受入](release-2026-10/v0.2.0-acceptance/README.md)、[Preflopを含むCLIの通し](p2-verify-2026-11/cli-e2e-20261226/README.md)（cash・ICMの短い求解から照会・derive・HU Postflopまで）、[配布するGUIでのPreflopの操作](release-2026-10/gui-preflop-20261228/README.md)。 |
| P1の品質・参照 | [同一木の外部比較](p1-efficiency-2026-10/pfs-compare-20261009/README.md)、[参照fixture](hu-postflop-reference/README.md)、[定和riverの独立LP](p1-improve-2026-11/river-sequence-lp-20261122/README.md)と[両席の双対検算](p1-improve-2026-11/river-lp-dual-20261122/README.md)。狭いrangeの検算で、レーキ付き一般和やフルFlopの正解ではない。 |
| P2の方式 | [方式の再設計](p2-method-2026-10/README.md)に暫定方式のseed差、L0の検査・誤差・高速化、L1の評価・並列化を収録。[L1 6人の時間集計](p2-method-2026-10/l1-6max/results/time-summary.md)、[物差し](p2-method-2026-10/metrics.md)、[大きい成果物の所在](p2-method-2026-10/artifacts.md)。 |
| P2の抽象化と品質 | [抽象化の作り直し](p2-abstraction-2026-11/README.md)では新しい条件で製品の方式S0に戻した。[個別の品質検証](p2-verify-2026-11/README.md)にはseed差とleaf誤差の切り分け、実際の配り方での採点、foldした札の補正、cash・ICMの検証を収録。 |
| 旧Multiwayの品質・参照 | [品質判断](multiway-2026-09/quality-decision.md)と[保持証拠](multiway-2026-09/quality-evidence/README.md)。有限の候補fitで何が検出できるかを確認したが、全Preflopの品質は未認定。[当時の索引](multiway-2026-09/README.md)から個別の結果をたどれる。 |

## 採らなかった方式

判断は実験時の条件に限る。削除した記録はタグ `archive/pre-1.0-cleanup` にあり、表のパスを `https://github.com/HIRO15254/solvers/tree/archive/pre-1.0-cleanup/<path>` に当てはめて参照できる。最初から非配布の入力と比較値はタグにもない。

| 方式 | 結果と理由 | 場所 |
|---|---|---|
| PDCFR+・PCFR+ | Turnの0.1% pot到達はDCFR 730反復に対し1,760・1,770反復。PDCFR+はf32の保存領域も1.5倍。 | [係数の掃引と予測](p1-perf-2026-10/dcfr-pdcfr-20261007/README.md) |
| HS-DCFR・線形CFR・CFR+ | いずれもDCFRより遅い。基準の大きなFlop木は0.1% potまで575反復。 | [収束比較](p1-perf-2026-10/convergence-20261007/README.md) |
| allocatorの差し替え | mimalloc・jemalloc・glibcの調整は効果なし。同じ計測では停止後の保存が約122秒（全体の11%）を占めた。 | [性能計画のT6](../docs/plans/p1-performance.jp.md) |
| 同順位群を1回だけ走査（T8a） | bit一致だが、32 threadsで最大2.5%、1 threadで最大8%遅い。 | [精度とT8a](p1-perf-2026-10/cfr-precision-20261007/README.md) |
| 4本の累積器で依存を切る（T17） | 1・16 threadsでは約5%速いが、32 threadsで2〜3%遅い。 | [終端kernel](p1-perf-2026-10/f32-kernel-ilp-20261008/README.md) |
| 相手reachが0の手を終端で飛ばす（T18） | kernel単体は0.74〜0.79倍の時間だが、32 threadsで0.1% pot到達は0.99〜1.06倍。 | [疎なreach](p1-perf-2026-10/f32-sparse-reach-20261008/README.md) |
| 1,326 comboの密配置（T24） | kernel単体は速くても、32 threadsの実際の木で目標到達が1.14〜1.16倍遅い。 | [密配置](p1-perf-2026-10/dense-compat-20261008/README.md) |
| regretによる枝刈り・Monte Carloでの初期化・PGO | 枝刈りは省ける仕事が最大約25%で目標到達は遅い。Monte Carloは2万反復でも7% potにとどまり、PGOでも速くならなかった。 | [3方式の試行](p1-efficiency-2026-10/rejected-20261009/README.md) |
| AVX-512の配布ビルド | i16の評価は最大約14%短縮したが、1反復はAMDで全条件が遅く、一貫して5%以上の改善はなかった。 | [AVX-512](p1-efficiency-2026-10/avx512-20261029/README.md) |
| relock時のwarm start | 全状態の引継ぎは小さいTurn incentiveで385→81反復だが、lock 3種で反復が増えた。効果の範囲が狭く、初期化費用もあり見送った。 | [実験](p1-efficiency-2026-10/relock-warm-start-20261029/README.md)・[収束と適用範囲](p1-efficiency-2026-10/relock-warm-start-bias-20261029/README.md) |
| export改修と同時のnode索引・`.sol`圧縮 | 当初は5〜8%の容量減の案を見送り、木の再構築を先に短縮。索引と圧縮は後日のv4で採用した。 | タグ `experiments/p1-io-2026-10/export-rebuild-20261012/` |
| 小さい行動確率を切り捨てる | 40件中38件で悪化。0.1% potで止めた後の1%切捨てで逸脱利得は1.19〜3.44倍。 | タグ `experiments/p1-improve-2026-11/threshold-20261110/` |
| 低reach部分木を飛ばす | 閾値10⁻³では4本中3本が0.1% potに届かず、反復を増やしても値が下がりきらない。 | タグ `experiments/p1-improve-2026-11/reach-threshold-20261110/` |
| regret更新直後の方策で親に返す | 0.1% potまでの反復はFlop 2本で0.74〜0.82倍、Turn 2本で1.42〜1.77倍。開始streetだけでは判別できず中止。 | タグ `experiments/p1-improve-2026-11/instant-update-20261110/`・`experiments/p1-improve-2026-11/instant-update-trees-20261110/` |
| PDCFR+の予測を弱める | 最速の予測なしでも既定DCFRの1.36〜1.62倍の反復が必要で、予測を弱めるだけでは解消しなかった。 | タグ `experiments/p1-improve-2026-11/pdcfr-shrunk-prediction-20261110/` |
| Riverだけ現在の方策にする | 平均戦略が0.1% potに達した時の逸脱利得が9〜34倍。 | タグ `experiments/p1-improve-2026-11/river-current-profile-20261110/` |
| Riverの平均を間引いて更新 | 2反復ごとなら1.00〜1.06倍、5反復ごとで1.18〜2.22倍に悪化。十分に間引けず、自分の到達重みも省けない。 | タグ `experiments/p1-improve-2026-11/river-snapshot-average-20261110/` |
| mixedから途中でf32に切替 | 9件とも固定f32より少ない反復で到達できず、小型Flopで6〜7%遅く、ピークも増えた。 | タグ `experiments/p1-improve-2026-11/precision-promotion-20261122/` |
| 片席の全方策を修正 | 2件で逸脱利得を半減したが、同品質までの取得・出力込みは通常DCFRの5.55・6.10倍。 | タグ `experiments/p1-improve-2026-11/free-flow-20261122/`・`experiments/p1-improve-2026-11/free-flow-cost-20261122/` |
| 席ごとに過去の最良方策を選ぶ | 5反復間隔の評価では到達が早まる例もあるが、独立評価の費用を取り戻せない。自動評価の0.02% potでは到達反復も同じ。 | タグ `experiments/p1-improve-2026-11/certified-seat-portfolio-20261122/` |
| 片側ずつbetサイズを減らして解く | 2回の求解は全木1回より遅く、4盤面のうちdry RiverとTurnで抽象化損失の下限が正。 | タグ `experiments/p1-improve-2026-11/one-sided-menus-20261122/` |
| sequence-form LPを通常の求解に使う | 定和の小木で独立検算に使えるが、cap付きの例でも準備済みLPと検算20.9 msに対しDCFRと検算14.2 ms。速度優位は確認できなかった。 | [定和LP](p1-improve-2026-11/river-sequence-lp-20261122/README.md)・[双対検算](p1-improve-2026-11/river-lp-dual-20261122/README.md)、タグ `experiments/p1-improve-2026-11/river-rake-certificate-20261122/` |
| レーキで利得和が変わる木を零和化 | 代用LPは元の木の0.1% pot条件を4件中3件で外した。元の両席の最適応答で検算が要る。 | タグ `experiments/p1-improve-2026-11/river-rake-certificate-20261122/`・`experiments/p1-improve-2026-11/river-rake-interactions-20261122/`・`experiments/p1-improve-2026-11/river-rake-support-20261122/` |
| 異なる時点の方策を混ぜる | 固定候補の混合は一次比較で0.001ポイントの改善条件に届かず、同品質まで速くならなかった。レーキ付きの2例でも、手別・両席の連続混合で半減できないと確認。 | タグ `experiments/p1-improve-2026-11/realization-hull-20261122/`・`experiments/p1-improve-2026-11/raked-cross-time-20261122/`・`experiments/p1-improve-2026-11/hand-hull-lp-20261122/`・`experiments/p1-improve-2026-11/continuous-hull-20261122/` |
| 平均戦略の累積を前の行動から復元 | 無補正では4,360値中4,002がbit不一致。補正を保存するとbit一致するが、戦略和の節約は1.68〜6.15%で10%条件未達。 | タグ `experiments/p1-improve-2026-11/average-flow-residual-20261122/`・`experiments/p1-improve-2026-11/average-flow-corrections-20261122/` |
| 別レーキに方策をそのまま移す | 9組中、0.1% potを満たしたのは1組、0.001%を満たしたのは0組。 | タグ `experiments/p1-improve-2026-11/rake-transfer-20261122/` |
| range変更を差分で再評価・共有回答を選択読込み | 差分キャッシュは32件でも0.953倍、共有回答の読込みは0.938倍で、必要な0.90倍に届かない。共有保存の生成・全展開は32件で0.874倍だが単発では未達。 | タグ `experiments/p1-improve-2026-11/range-cache-20261122/`・`experiments/p1-improve-2026-11/selected-range-read-20261122/`・`experiments/p1-improve-2026-11/shared-range-answer-20261122/` |
| 照会を常駐させる | 毎回検証では2.42〜2.96倍遅く、全ファイルをRAMに置くとピーク1.29〜1.42倍。ファイル保持・一時コピー版は手元のWindowsで条件を満たしたが、製品や他OSの受入は行っていない。 | タグ `experiments/p1-improve-2026-11/orbit-dialog-20261122/`・`experiments/p1-improve-2026-11/orbit-owned-dialog-20261122/`・`experiments/p1-improve-2026-11/orbit-dialog-lease-20261122/`・`experiments/p1-improve-2026-11/orbit-spool-dialog-20261122/` |
| 模様・前streetを覚える細分化、Riverのequity組 | 従来の組を細かくする案は補助指標が6〜18%しか下がらず、メモリ4〜17倍。到達range内の順位を採用し、Riverは役を使った。 | [相対の組の結果](../docs/research/2026-10-08-p2-s4-2b-improvements.jp.md)・[実行記録](p2-method-2026-10/l1-relative/) |
| 平均戦略のreachでL1の組を決める | 10 comboのpriorは速度を落とさず薄いrangeを安定させた。平均reachは後の追試で32 boardの誤差を12.07→10.07% potに戻すだけで、崩れを解消しなかった。 | [到達rangeの試験](p2-method-2026-10/relative-reach/)・[追試](p2-method-2026-10/README.md) |
| 3bet・4bet Flopに小さいサイズを足す | 4betへのcallは出ず、1反復が1.85倍になった。 | タグ `experiments/p2-method-2026-10/lowspr-menu/` |
| 最大サイズを幾何サイズにする | 同じ1,000反復で元の木より悪く、1反復2.2〜2.5倍。 | タグ `experiments/p2-method-2026-10/geo-menu/` |
| L1の値を反復間で平均 | β=1と同程度の効果だが、併用しても改善しない。 | [方式計画のリスク比較](../docs/plans/p2-method-redesign.jp.md)・[L1評価](p2-method-2026-10/l1-core/README.md) |
| QRE用のprior・参照reach、Flop部分集合、期間別の標本・組分けなど | 調整用の実験フラグは既定を置き換える根拠にならず、12月17日に削除した。例えば固定参照reachのE4は総合では当時のE2に勝てず、メモリも増えた。 | [方式計画 §3.4](../docs/plans/p2-method-redesign.jp.md)・[公開の試行出力](p2-method-2026-10/gtow-fixed/results/qre-reach/) |
| HUのleaf差を3人に読み替える | BBの6 nodeを診断し、補正を引きすぎると確認。製品への導入ではなく原因の確認にとどめた。 | [差の読み替え](p2-verify-2026-11/leaf3-transfer-20261121/README.md) |
| 3人leafの補正と実現率モデル | 自前の3人解との差は約半分まで説明したが、1,000反復で解き直した比較でどちらも全基準を満たさなかった。 | [3人の比較](p2-verify-2026-11/leaf3-self3-20261122/README.md) |
| 3人Flopを学習中に全面更新する旧試作 | 100反復ごとの版ではBBのcallの値が低く、M3の3群が基準外。別の補正でも3木中2木だけ合格。製品には後の小さい解き直しを採用。 | [学習内の更新](p2-verify-2026-11/leaf3-d-20261123/README.md)・[M3の診断](p2-verify-2026-11/leaf3-m3-20261129/README.md) |
| 固定の組・手札だけの組 | 128 boardで固定の組を選び直してもK1・K3はS0が良かった。手札だけの組は別の条件横断比較で誤差が約2倍。 | [Step 4](p2-verify-2026-11/step4-sb-20261121/README.md)・[抽象化の比較](p2-abstraction-2026-11/summary.md) |
| 片側ずつサイズを制限して値を挟む | 9 Flopで全不等式は成立したが、幅は平均0.34% potで、手のclassごとの差を測れなかった。 | [N4](p2-verify-2026-11/n4-size-bracket-20261119/README.md) |
| e-treeのbetサイズ | 2卓×5帯すべてで50%の木とKPIは同等。suited connectorの差も縮まらなかった。 | [e-tree](p2-verify-2026-11/e-tree-20261206/README.md) |
| drawの細分化 | 5.2→10.6 GBを使っても、drawを分けるだけでは誤差の改善を示せなかった。 | [細分化](p2-verify-2026-11/hand-split-20261208/README.md) |
| boardを独立に抽出 | 1・10・100反復分の散らばりを点検し、学び直した比較で差が見えなかったので従来の配り方を維持。 | [board sampling](p2-verify-2026-11/board-sampling-20261209/README.md) |
| 学習用boardの既定を32枚から64枚に増やす | 1反復が1.85倍。手によって戦略が動いたものの、外部参照には近づかず既定は32枚を維持。評価用の枚数とは別。 | [64枚の学習](p2-verify-2026-11/boards64-simple-20261208/README.md) |
| さらに大きいカード抽象化 | 時間4倍で誤差が約0.2下がったが、16倍での上積みは小さく悪化する線もあった。メモリ4倍も条件をまたいだ改善なし。 | [資源の比較](p2-abstraction-2026-11/summary.md) |
| 3人表の中間更新を省く・短い2試行を合成・引継ぎ後の一律外挿 | 更新省略は再採点した逸脱が1.34〜1.40倍。合成より1本を長く学ぶ方が良く、引継ぎ後の外挿も逸脱が1.03〜1.05倍に悪化した。 | タグ `experiments/p2-efficiency-2026-12/large/`（`omit-both.json`・`ensemble.json`・`direction.json`） |
| 旧Multiwayの周期割引・相手列挙・継続重視の配札 | 割引はseed 0・11・29で結果が変動。列挙は学習時間1.073倍で平均戦略のsupportが減り、継続重視も単一seedで1.101倍、品質改善とは言えなかった。 | [品質判断](multiway-2026-09/quality-decision.md)・タグ `experiments/multiway-2026-09/average-continuation-20260910/` |

## 採用済みの変更・診断のアーカイブ

以下のパスも同じタグにある。現行の使い方は仕様・手引きを参照する。

| 記録 | 確立したこと | タグ内のパス |
|---|---|---|
| Preflopの計算資源と採点枚数 | HUの更新範囲、途中評価、3人の役判定を軽量化し、学習則・学習board数・割引は維持。**NashConvでPreflop方式を比べるときは評価用に4,096 boardが必要。** 同じ状態でも256・1,024・4,096枚で0.0441・0.0202・0.0118 bbと変わり、256枚では反復を増やした効果を見分けられなかった。 | `experiments/p2-efficiency-2026-12/large/` |
| 盤面report | 使う手だけのOOP equityで狭い3面Flopの3反復が55〜60%短縮。profileなしで全木の閲覧indexと子孫の表示情報の生成を省き、最後の変更では4-bet Flopの0.1% pot到達が2.108→2.012秒。 | `experiments/p1-improve-2026-11/report-equity-20261122/`・`experiments/p1-improve-2026-11/report-root-only-20261122/`・`experiments/p1-improve-2026-11/report-builder-metadata-20261122/` |
| `.sol` のexportと索引 | 木の再構築の短縮、v3の部分読込みを経て、v4では木と索引を保存。大きい例の1 node exportは38.6→5.8→0.41秒、出力はbyte一致。 | `experiments/p1-io-2026-10/` |
| Nodelockの頻度目標 | 小さいRiverで3目標とも絶対誤差0.01未満。旧実行とはbit一致せず最大頻度差0.0028。 | `experiments/p1-nodelock/n4-frequency/` |
| engine回帰・storage順・レビュー受入 | hot loopの1.13〜1.33倍の回帰を切り分けて戻した。storage順走査は25条件でNashConvがbit一致し、AWSの最終版の1反復は旧版の0.96〜0.99倍。 | `experiments/p1-perf-2026-10/engine-regression-20261013/`・`experiments/p1-perf-2026-10/storage-order-20261013/`・`experiments/p1-review-fixes-2026-10/aws-accept-20261013/` |
| P1のメモリと到達量の診断 | Riverがstorageの98.4〜99.8%を占め、厳密にreachが0の終端評価は8〜45%だった。広いFlopのreportでは、ピークは出力より前のarena確保で決まった。 | `experiments/p1-improve-2026-11/storage-by-street-20261110/`・`experiments/p1-improve-2026-11/opponent-reach-census-20261110/`・`experiments/p1-improve-2026-11/report-phase-memory-20261122/` |
| 旧Multiwayの実装と抽象化 | checkpointの読書き・初期化の同一性、dense mergeのロールバック、戦略driftの保存量、旧K128の構成を記録。現行の解の品質を示すものではない。 | `experiments/multiway-2026-09/`・`experiments/multiway-abstraction-2026-07/` |

## 保存する最小セット

新規runはignoredの `runs/` に出力する。仕様・計画・品質記述・CI・コード・進行中の課題が使う根拠と、再実行に必要な依存だけを `experiments/<campaign>/<experiment>/` に残し、この索引からたどれるようにする。

- 問い、関連する要件、採否と理由、適用範囲、未達の条件を短いREADMEに記録する。
- 実行設定・コマンド、ソースのコミットと未コミット差分の識別子、seed・予算・環境、事前に決めた受入条件を残す。
- 小さい必須入力、集約結果、検証方法と結果を追跡し、SHA-256のmanifestで結ぶ。大型資料は保管先、hash、取得方法を記し、失われた入力も明示する。
- 再現状態を `verified`（手順どおり再実行済み）、`partial`（必要な手順や入力の一部が未検証）、`historical-only`（過去の結果としてのみ保持）で示す。保存ファイルのhash照合と求解の再実行を区別する。

整理する前に参照先と再実行の依存を確かめ、採否の理由を残す。検証対象のファイルを書き換えない。未追跡・ignoredの資料はGitから復元できるとは限らない。
