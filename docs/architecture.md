# アーキテクチャ: HU vector engine と Multiway trunk / sampled engine

本書は現行コードの責務、依存方向、計算と保存の境界を記す。
公開入力は[共通Input規範](nlh-input-v1.jp.md)、計算と成果物は
[P1規範](hu-postflop.jp.md)・[P2暫定規範](mw-preflop.jp.md)、操作は
[CLI reference](cli-reference.jp.md)を参照する。仕様や既定値を本書へ複製しない。
移行の経緯と手順は[再構築計画](plans/two-product-restructure.jp.md)、
作業状態の管理先は[status.jp.md](status.jp.md)、検証手順は[development.md](development.md)に置く。

## 0. 維持する設計原則

1. **HU は public-tree / range-vs-range の vector CFR。** builder が作った木を走査し、
   per-hand の reach と counterfactual value をベクトルで扱う。ゲームルールを各 hand の走査中に再解釈しない。
2. **ルールの拡張は build/query 境界へ置く。** storage と terminal evaluator は generics で特殊化し、
   iteration ごとの discount schedule は動的 dispatch を許す。ゲーム定義の一般化と hot loop の表現を分ける。
3. **HU の terminal utility は build 時に焼き込む。** rake と utility model から各 terminal の
   P0 win / tie / P1 win の両者の値を計算する。rake や大会効用を engine 内へ持ち込まない。
4. **zero-sum は検証された場合だけ使う最適化。** 一般和では両者の payoff と BR を個別に計算する。
   3 人以上の sampled profile の測定値を HU の全 BR や Nash 保証と同一視しない。
5. **HU と Multiway は独立した計算経路。** `Player` / `PerPlayer<T>` は HU 専用を維持する。
   Multiway は共有実カード world、2–9 seat の状態・精算、専用 policy arena と sampled traversal を使う。
6. **再開用 state と閲覧用 artifact を分ける。** 平均戦略、保存時の値、未保存領域の再計算を区別し、
   config と実行 source の identity を検証証拠へ結び付ける。
7. **oracle の独立性を守る。** `cfr-ref` は凍結し、hu-engine/hu-postflop と実装を共有しない。
   外部実装のcodeを流用しない規則は [AGENTS.md](../AGENTS.md)、第三者のライセンスは [LICENSE-POLICY.md](../LICENSE-POLICY.md) にある。
8. **SIMDはLLVMの自動vectorizationを基本にする。** 手書きSIMDは実測で必要と分かった箇所だけ検討する。
   thin LTOでは単一crateのpre-LTO assemblyから最終binaryのvectorizationを断定しない。監査は対象CPUの
   linked binaryで行い、scalar命令の存在だけで最適化課題とせず、hot pathの寄与とA/B差を確認する。
9. **module分割は責務と編集範囲で決める。** ファイル行数だけを理由に公開APIや形式versionを変えない。

## 1. crateの責務

| crate | 現行の責務 |
|---|---|
| `nlh` | card・combo・range・役判定・hand category式・suit同型・chip/seat型、NLH bettingと精算、tree scriptの汎用処理系 |
| `economics` | 共通rake条件・控除・配分、ICM、utility設定 |
| `spot` | 共通Inputのparse・正規化・line再生・製品判定、Spot IR、tree方言 |
| `hu-engine` | HUのpublic tree、vector CFR/BR、storage、discount schedule |
| `hu-postflop` | P1のlower・木・payoff・資源preflight・solve/resume、checkpoint、`.sol`、typed queryとboard report。payoffを通すtoy gameはunit testまたは`test-support` feature限定 |
| `mw-preflop` | P2のlower・session・資源preflight・EHS²・dense arena・sampled solve・停止評価、checkpoint、`.mwsol`、typed query |
| `runfiles` | run directoryの共通DTO・manifest・events・HU metrics・config hash |
| `cli` | `solvers`の引数・dispatch・cache policy・signal、run lifecycle、符号化と表示、P1 REPL、P2 `browse` REPL、exit code |
| `protocol` | daemonのHTTP request/responseとrun wire型 |
| `daemon` | `solversd`の認証・queue・子process管理・監視・artifact配信 |
| `cfr-ref` | 凍結した独立CFR/BR oracle。test専用 |

## 2. レイヤ構成と workspace

normal workspace dependencyは次のとおりである。external crateとdev-dependencyは省く。
`cargo tree -p <crate> --edges normal --depth 1`で確認できる。

```text
nlh, runfiles, cfr-ref → workspace内の依存なし
economics              → nlh
spot                   → nlh, economics
hu-engine              → nlh
hu-postflop            → nlh, economics, spot, hu-engine, runfiles
mw-preflop             → nlh, economics, spot, runfiles
protocol               → runfiles
daemon                 → runfiles, protocol
cli                    → spot, hu-postflop, runfiles, mw-preflop (optional: p2)
```

`cli`の`p2` featureは既定で有効で、optional dependencyの`mw-preflop`を含める。
`cargo build --release -p cli -p daemon --no-default-features`はP1専用配布buildであり、
P2とderiveの計算・codecをリンクしない。共通Input・runfilesとdaemonの監視は製品非依存のまま保つ。
P2入力・成果物の拒否と移行案内はCLI境界で行う（[CLI reference](cli-reference.jp.md)）。

製品crateは`cli`・`protocol`・`daemon`へ依存しない。CLIが公開APIで必要とする下位型は
製品crateが個別にre-exportする。`Player`・`PerPlayer`はHU専用であり、P2のseat型へ一般化しない。
P2固有のsweep・bucket・deviator CIは`mw-preflop`の型に残す。

```text
TOML → spot::Document → Spot IR + 製品別settings節
                          ├→ hu-postflop::prepare/input → P1 game → run/queries/report
                          └→ mw-preflop::prepare/input  → P2 session → run/views
製品のtyped observation → CLI observer → runfiles progress/events/manifest
製品のsummary/query     → CLI encoder  → run.json・stdout・CSV/JSON
製品のstate/profile     → 製品codec     → checkpoint・solution
P2 .mwsol + line/board → mw-preflop::derive → combo weightと未訪問class
                       → spot::derive + 任意base → hu-postflop::prepare → P1実効Input
```

製品がsolve loop、停止・資源判定、artifactの読書きを所有する。CLIは実効configとrun identityを
記録し、observerで進捗とeventを保存する。製品は`AtomicBool`のcancel flagを明示的に受け取る。
P2のcache利用APIはpathを受け取り、場所の選択はCLIに残す。P1にはmachine cacheが無い。

`mw_preflop::derive`は保存public treeとの整数action照合と平均確率によるrange計算を所有し、
`views`の確率lookupを共有する。`spot::derive`はline再生、baseの共通条件照合とdocument組立てを行う。
CLIの`derive` adapterはmanifest・solution hash・入出力・警告表示を担当し、
P1の`prepare`で検証した正規化Inputだけを書き出す。

`mw_preflop::browse`は保存解のindex・到達rangeを所有する。class-profileの任意configは
`trunk::l0::game_from_config`とL1 trunk treeで検証し、正規化入力のposition・rangeと
各edgeのbetting state再生から得るpot・残stackを補う。CLIはREPLとterminal描画を担当する。

## 3. コア表現(hu-engine crate)

実装入口は [tree.rs](../crates/hu-engine/src/tree.rs)、[solver.rs](../crates/hu-engine/src/solver.rs)、
[storage/mod.rs](../crates/hu-engine/src/storage/mod.rs)、[schedule.rs](../crates/hu-engine/src/schedule.rs)。
以下は責務の要約であり、Rust 型の定義を複製しない。

`TreeSpec` / `TempNode` を `PublicTree::compile` が immutable な public tree へ変換する。
各 `Node` の子は `first_child` からの連続範囲、`aux` は storage/deal/terminal の参照である。
builder 固有の action label や history は `tags` 経由で対応付け、engine はその意味を解釈しない。
`CompiledGame<E>` は木、terminal evaluator、root ranges、compatible root pair の normalizer、
zero-sum 判定を束ねる。

Chance branch の `Deal` は重みと両者の `ReachMap` を持つ。

- `Identity`: 私的状態を変えない。
- `Mask`: 公開カードと衝突する hand を共有 mask で除く。
- `Transition`: `SparseTransition` の疎行列で私的状態を写し、入出力次元が異なってよい。
  reach は forward、value は backward に写す。

ノードごとの `StorageRef` が hand 次元を持つ。これらの演算は
[次元変化の試験](../crates/hu-engine/tests/dimension_changing_transitions.rs)で検査されるが、
Stud/Draw のルール・観測・情報集合を実装済みとするものではない。

Storage は action-major の連続 arena を持つ `F32Storage` と、scale 付き量子化を行う
`I16Storage`、regretだけ同じi16量子化・戦略累積をf32にする`MixedStorage`（`i16-f32avg`、6L＋4N bytes）。subtree の storage span を DFS 順に配置し、chance 子の並列処理へ互いに重ならない
view を渡す。`ParConfig` が chance depth と fan-out を制御する。メモリ削減量・速度・精度は
ゲームと設定に依存するので、採用条件は測定証拠とともに評価する。
実装は`hu-engine/src/storage/`の`mod.rs`（契約・state）、`f32.rs`、`i16.rs`、`mixed.rs`に分け、
共通の`normalize.rs`でf64の厳密正規化とCFR用f32正規化を提供する。量子化更新のscratchはworker-local poolからleaseし、pass・view分割を越えて再利用する。
Linuxでは64 MiB以上のregret・戦略累積arenaの内部に収まる2 MiB境界の領域へ、zero pageのparallel prefault前に`MADV_HUGEPAGE`を要求する。これはOSへの助言であり失敗時も通常pageで動作する。他OSとscratch poolは変更しない。

`DiscountSchedule::at(t, planned_iters)` は iteration ごとに正/負 regret と平均戦略への係数、
regret floor、平均 reset を返す。`Vanilla`、`CfrPlus`、`Dcfr`、`HsDcfr` と `linear_cfr`
を備える。CLI の選択肢と既定値は規範仕様に置き、本書には別の既定値表を作らない。

`CfrPrecision`をengineとP1 evaluatorで共有し、P1 driverが入力値を両方へ渡す。CFRは`eval_cfr`、評価と保存EVは厳密な`eval`を使い、平均戦略の正規化も精度選択から独立する。
f32では、chanceを含まないaction subtreeのstorage要素数が`2 * ACTION_PAR_MIN_ELEMENTS`未満なら、
最初に到達したrootで非再帰の3段階passへ入る。この条件は`ActionViews::split_for`のAmbient条件と一致し、内部で並列化しない。
storageのDFS前順にactionの戦略・子reachを用意し、全終端へ従来のnode id順で`eval_cfr_batch`を1回呼び、storageの逆順で子順の値合成・regret更新・戦略累積を行う。`PublicTree`はsref indexからaction node idへの表（4 bytes/action、Vecの余剰capacityを除く）をcompile・shape復元時に作る。部分木のsref spanをsliceし、node値とreach metadataの行はnode idで索引する。f64、EV/BR、終端batchの組分け、保存形式は変えない。
不変reachは入力または祖先arenaのindexを共有し、全0相手reachのPRUNEでも下の更新nodeを訪問する。
sigma・scaled reach・node値をscratchからLIFOで取得し、終端参照のmetadataもworkerごとに再利用する。node値は0初期化したarenaへ子順に加算する。regretは再利用するaction-major bufferへ子の値からnode値をf32で引いて書き、storage更新へ渡す。量子化更新もiteratorではなくsliceを8要素のlaneへ分け、従来の独立lane最大値と演算順を保つ。
既定batch hookは個別の`eval_cfr`、P1の同一board終端は種類別に最大8 laneで評価する。
showdownは順位走査、River foldは専用の互換reach kernelを使う。f64は従来の再帰passを維持する。
このsubtree経路の外では、以下の直下終端の処理を使う。
f32のCFRでは更新playerのaction直下の終端を、共通の相手reachで`eval_cfr_siblings`へ子順の最大2件batchとして渡す。
action-majorのCFV行を先に埋め、逐次・並列の子再帰ではその終端を飛ばす。行はscratchで0初期化し、
全0相手reachのpruningと`ActionViews`のstorage分割を維持する。既定hookは個別の`eval_cfr`を呼ぶ。
P1は同一boardのfold・showdownをf32 kernelで融合する。
相手playerのactionでは、f32かつ全0相手reachの省略経路でない場合に、終端の戦略行を
`opp_reach * sigma`へ上書きし、最大2件のstack batchで`add_cfr_opponent_terminals`へ渡す。
PRUNE時は全0の子reachを除く。終端を子順で先に`out`へ加算し、逐次・並列とも終端再帰と
並列の終端行加算を飛ばした後、非終端の値を子順で加算する。`ActionViews`とscratchの
取得・返却規律は維持する。既定hookはtmpを0初期化して`eval_cfr`、加算の順で処理する。
P1の同一board fold・showdownは異なる子reachでも1回の自hand loopで直接加算し、
単独終端も直接加算する。dead自handの値は変更しない。f64のCFR経路と`eval`は従来どおりである。

`Solver<E,S>` は alternating update を行い、平均戦略を解として扱う。
`TerminalEvaluator::eval(terminal, player, opp_reach, out)` が compatible opponent hand に関する
未正規化 payoff を返す。EV と best response は同じ compiled tree / evaluator を使う一方、
その正しさは独立 oracle で照合する。非 zero-sum では両者を個別に計算する。

`profile`はaction nodeのstorage参照でlockとincentiveを索引する。CFRとBRは自由actionに最適化を制限し、
完全lockの更新を省く。戦略累積は自由成分を保存し、読取り時に固定確率とconfidenceを合成する。
incentiveは`TerminalEvaluator::compat_mass`の相手互換reachで重み付けし、所有playerの値へ加えて祖先へ伝える。
収束評価は加点を含み、真のEVとnode別の値は加点を除く。flat batch経路はprofileの影響を受けない部分木だけで使う。
`Solver::set_profile`がsref前順のlock数とlock・incentive数の累積表を作り、部分木のsref spanで1回の比較で判定する。
CFRはlockもincentiveも無い部分木、EV/BRはlockの無い部分木（加点を含む評価ではincentiveも無い部分木）でbatchを使う。
`profile_mut`で変えてよいのはincentiveの加点値だけで、lock・incentiveの有無や次元を変えるときはprofileを入れ直す。
profile自体はengine stateに含めず、製品側がconfigから再構築する。
P1の`freeze_upstream`はprofile対象のうち別の対象の子孫ではないnodeを根とする最大部分木を選ぶ。
部分木外の戦略は基準solutionの平均戦略からコピーし、その戦略で部分木へのreachを計算して各部分木を反復する。
外側の戦略が欠ける場合、対象が空またはrootを含む場合、外側のNashConv/2が停止目標以上の場合は木全体の反復へfallbackする。
frequency目標があってもそれ自体はfallbackせず、部分木内で更新する。
上流固定に必要な戦略が無い場合は従来どおり拒否する。停止・報告の評価とsolution出力は木全体で行う。
部分木modeの反復stateは対象部分木だけをcompactに保持し、外側の戦略は基準solutionから供給する。
checkpointはcompactなversion 8で、計算modeと部分木identityを結び付け、
新modeを選んだ再開時は旧whole-tree modeのcheckpointを拒否する。


test-support機能の`expected_values_at` / `best_response_values_at` は指定 node、
`expected_values_everywhere` は全 action node の値を 1 回の走査で計算する。production保存は`visit_expected_values`を使う。
CFR は相手 reach の全要素が厳密に 0 の終端評価と、相手 action の regret matching・
reach と戦略の乗算・子 CFV 加算を省く。相手 action の子へは scratch で初期化した
全 0 buffer を使い回す。更新 player の action と chance の演算、chance/action 並列、
`ActionViews` の分割は通常の走査と同じ。全呼出し元が `out` を 0 で初期化することを
不変条件とし、scratch の 0 初期化と再利用 child buffer の clear で維持する。
記録不要の EV/BR は、chanceの無いaction部分木のstorage要素数が`2 * ACTION_PAR_MIN_ELEMENTS`未満なら、
戦略・相手reachの前準備、厳密終端batch、子順のEV/BR合成の3段で処理する。
`eval_batch`の既定hookは個別の`eval`。P1は同一board・同種の終端を最大4 laneで評価する。
foldはglobal combo順、showdownはrank順・group total順を保ち、各laneのf64演算は個別kernelとbit一致する。
戦略正規化・reach乗算・EV加算・BRのmaxも元の順序を保つ。chance/action並列の上位分割は変更しない。
記録不要の EV/BR は全 0 部分木を省く。全 node の値記録と `.sol` 用
`visit_expected_values` は元の走査・演算を維持し、符号付き 0 を含む保存値を保つ。
`Solver::evaluate()`は、両seatのEV/BRを`solver/dual.rs`の1回の走査で求め、各nodeの平均戦略の
storage読込みと正規化を両seatで共有する。各channelのf64演算順は個別の走査と同じでbit一致し、chanceの無い小さい部分木は
同じ3段のbatchを両seatで共有する。外側のchance分割が並列のとき、内側のchance子は逐次に処理してworker scratchの保持を抑える。
profile付きでも同じ走査を使う。lockは共有した戦略へ合成し、incentiveは各seatのEV/BR行へ加え、lockを持つhandのBRは
`locked_best_response`で個別走査と同じ式・順序で求める。lockもincentiveも無い部分木だけをbatchで処理する。
`exploitability()`はprofile付きまたはzero-sumのとき、従来のseat別の走査（`ev_and_br`）を使う。

HUのchance-sampled driverは未使用のため、2026-10-13の利用者決定で削除した。
Multiwayのexternal-sampling MCCFR経路は変更しない。

SIMD は compiler の自動 vectorization を基本とする。hot loop の変更は対象 hardware の
linked binary と A/B 測定で検証する。

## 4. Payoff pipeline(hu-postflop::game module)

`hu_postflop::input::NlhPayoff`がSpot IRのeconomicsと実際の卓stackをP1へ接続する。
共通rakeとICMは`economics`にあり、CLIはpayoffを構築しない。
`game::PayoffPipeline`はterminalのfold/showdown・pot・contribution・stackから
P0 win / tie / P1 winの両者のutilityを`BakedPayoffs`へ焼き込む。
engineは定数を読む。反復中にrakeやICMを評価しない。
terminalのnet potは一度だけ計算し、3 outcomeへ共有する。`NlhUtility`の開始時baselineは構築時に検証・キャッシュする。
toy gameと試験用`PercentCapRake`は`cfg(any(test, feature = "test-support"))`でのみ公開し、製品rakeは共通`economics`を使う。

木のeffective stackと、実際の卓stack・foldした席・outside fieldを区別する。
`run::subgame_ev`とartifact writerは同じ開始時基準を使う。
blocker付きの相手reachでCFVを正規化してからutility offsetを加える。
単位とbaselineの正本は[P1規範](hu-postflop.jp.md)である。

## 5. Mode A: hu-postflop crate(exact postflop)

`StreetTree`は共通Inputの`Rule<spot::TreeVar>`とactor履歴だけを保持し、source順で適用する。
旧menu constructor・別rule方言・river専用shimは持たず、5-card開始も同じbuilderを使う。
test/benchの共通rule fixtureは`test-support`限定で、`nlh`の独立parser方言もunit test限定である。

`postflop`がFlop/Turn/River開始の木を作る。`PostflopHands`は席別の開始range supportを
global combo昇順で保持し、global→local逆引きとexpand/compactを提供する。card abstractionは持たない。
reach/value/storageの次元は木全体で席別support長に固定し、配牌で衝突するhandは席別maskで0にする。
suit同型の枝・確率・compact空間の席別商transitionはbuilderが決める。supportの閉包違反は内部不変条件のerrorである。
`kernel`は5-card boardのsorted card setでdedupeした席別rank tableを使う。
local index・2枚のcard index・同順位group境界をbuild時に用意し、役順のmergeでshowdownをO(n_oop＋n_ip)で評価する。
foldは開始supportの包除原理と席間の同一combo対応表を使う。f64累積は役順、同順位内のglobal combo順を保つ。
memory preflightもactorのsupport長を数える。global表記・class集計・equityとの変換はquery/report境界で行う。
`nlh::category`はboardとholeからmade handと独立draw flagを分類し、category式を解析・照合する。
分類の定義は[P1規範](hu-postflop.jp.md#hand-category)に置く。
`profile`はSpot IRのnode・action・hand selectorを木とsupportに解決し、
engineのlock/incentiveと頻度目標を作る。基準解の上流固定とsuit同型制限も製品側で扱う。
`run`は頻度controllerのλを更新・checkpointへ保存し、profileのsummaryをsolutionに渡す。

combo indexの逆変換は`nlh::range`の固定tableを共有する。整数size解決は`nlh::SizeContext`と
`scale_u32`/`scale_u64`に集約し、P1のu32 chipとP2のu64 chipの上限・丸め・加算規則を維持する。BB指定は`table.bb_chips`と`table.chip_rounding`で整数chipへ変換し、`Nc`は正確に扱う。

`prepare`はSpot IRをlowerし、tree/rule-hit測定、memory limit、stop targetとstorageのauto選択を解決する。
入力の`Settings<StorageChoice>`から具体backendだけを持つ`Settings<Storage>`へ変換し、
f32が上限に収まればf32、次にi16-f32avgを選ぶ（i16は自動選択しない）。
validateの正規化は入力choiceを維持し、run用の実効configと成果物は具体storageを保存する。
木の構築とmemory preflightの計数は最初のchance nodeのdealをRayonで並列に処理する。
構築はdealごとのforkが作ったmask・transition・rank table・terminal・node tagを直列walkの初出順で再採番して連結するため、
sref・node idは直列構築と一致し、checkpoint・`.sol`の互換性を保つ。
rank tableの不変内容はfork間のboard単位once cacheで共有し、両seatのunionにあるcomboを1回ずつrankする。
table IDは従来どおりlocal encounterとabsorb順で決まり、共有cacheの並行実行順には依存しない。
終端の配当（`BakedPayoffs`）は構築後にf64のbit列が同じものを共有表へまとめ、終端は表のindexを持つ。
Linux（glibc）では`run::build_profiled`の最後に`malloc_trim`で構築中に解放したheapをOSへ返し、solver storageの確保前のRSSを下げる。
betting stateのboardは固定長配列で、historyは構築walkerだけが持つ。root・street end・deal後の遷移は
静的generic dispatchで構築と計数が共有し、計数にnode/label/rank処理を加えない。
checked builderは空menuを構築中にtyped errorで拒否する。resource preflightは`prepare`で1回計数する。
保存済みartifactの読込み（`prepare_artifact`）は埋込みconfigを解析・lowerするだけで、木を構築せずmemory preflightもしない。`storage = "auto"`はmetadataの具体storageで解決する。
`run::run`はlocal poolでf32/i16/i16-f32avgのgeneric driverを呼び、solve/resume・checkpoint cadence・停止を扱う。
`Observation`はprogress・checkpoint・stopを、`Diagnostic`は表示用の測定を渡す。
callbackのprogress書込み失敗は呼出し元へ返す。CLIがrunを失敗として記録する。

`index`は木の閲覧用index（`GameIndex`: action label・deal card・pot・street・parent・hand support・root range）とその符号化を持つ。
liveのsolveは構築時のnode情報から`GameIndex`を作ってnode情報を捨て、`.sol`は木とindexを1つのframeへ保存する。
読込みは`PublicTree::from_shape`で木の派生field（子配置・sref・storage範囲）を再計算し、configからhand supportとroot rangeを再計算する。
`TreeView`はliveと`.sol`で共通のnavigation（history・action・pot・chance label・historyからのnode解決）を提供する。
`sol`と`checkpoint`はcodecである。`artifact`はsolution export、config検証、
stored block coverageの検証と`SolProvider`を持つ。未保存Riverへのstrategy queryはreachを再構築し、
同じ設定でRiverをlazy re-solveする。`viewer`はhistory replayとsubgame再構成を担当する。
`queries`はlive inspection、reach・action frequency・class grid・equity・combo queryを返す。
`views`は保存済みのsummary/tree/actions/strategy/EV/rangeと比較dataを返す。`RiverResolve`指定時だけ、未保存Riverの戦略と値を`SolProvider`の再解決で返す。
bulk node exportは要求nodeと祖先だけを1回のforward passで辿り、path-local reachで行を計算して指定node順（重複も含む）に連結する。reachの乗算順は根からの個別path照会と一致する。
compareはnode別deltaを再利用bufferでRayon並列計算し、node順に集計する。historyはerrorか最終最大差nodeの表示に必要な場合だけ生成する。
木/index共有は保存index checksumとconfigから復元したsupport・root range・開始streetが全て一致する場合だけ行う。共有する右indexもchecksum検証し、異なれば通常読込する。
live queryとboard reportは`Solver::evaluate()`のEV/BR同時評価を使い、最終iterationで既に評価済みなら再利用する。
`report`は全boardを先に検証し、boardごとの数値とOR集約したrule-hit警告を返す。
profile無しの`report`は、通常のゲーム木を構築しながらrootの実際のaction labelだけを記録する。子孫の表示用node情報も全木の`GameIndex`も作らない。条件付きのbetting ruleと精算には通常どおり全履歴・ゲーム状態を渡す。profile付きではselector・freezeの適用に必要な従来のindexを使う。いずれも同じsolverの反復・停止・cancel経路を通る。
board行のOOP equityは両席のroot supportの和集合だけを順位付けし、OOPの非零weightのhandを全合法runoutで集計する。両席の全combo（自身のweightが0のhandも含む）を返す公開`range_equity`とは計算範囲だけが異なり、順位・blocker処理・打消し時の再計算は共通。CFRの停止や評価は変えない。
これらのmoduleはstdout/stderrやCLI引数を持たない。

## 6. mw-preflop::card_abstraction module(Multiway の bucket)

`card_abstraction::Ehs2Abstraction`はcanonical boardとcomboをEHS² percentile bucketへ写す。
Preflopは169 hand class、Postflopはstreet別のbucketを使う。P1のexact combo経路とは分ける。
cacheのbuild/loadと互換性検証は製品側にある。CLIはcache rootを渡し、診断だけを表示する。

`trunk` module（P2の既定の方式。[P2規範](mw-preflop.jp.md#trunk方式)）は、
169 hand classと、L0モデルの2人showdown表（厳密）・3人の順位表（Monte Carlo）を持つ。`trunk::l0`はPostflopに
判断の無い木で、class単位のprofileに対するseat別の最適応答の利得と`NashConv`をL0モデルの中で計算する
（example `l0_eval`）。`trunk::l1`はFlopで木を切り、leafにPostflopの抽象化木を付ける。
入力のgameの配り方（全seatの手とboardが重ならない）でprofileを採点する実験用の評価は、`trunk::l0::real`と
`trunk::l1::real`（2人のFlop leafを含む木。example `trunk_solve --real-deals`）にある。
CLIは`browse --config`でclass-profile JSONをtrunk treeと照合するときだけ使う（第2節）。

## 7. 正当性検証

testは計算層と利用者境界を分けて置く。

- `nlh`・`economics`・`spot`: betting/精算、単位、rake/ICM、schema・normalizer・line再生。
- `hu-engine`: storage、reach、chanceの次元変化、CFR/BRとstate復元。node単位の試験用評価APIは`test-support`で公開する。
- `hu-postflop`: kernel、payoff、f32/i16/i16-f32avg、iso、保存coverageと値、River re-solve。
  [toy oracle差分](../crates/hu-postflop/tests/toy_oracle_diff.rs)と
  [postflop oracle差分](../crates/hu-postflop/tests/oracle_diff.rs)は凍結`cfr-ref`と独立に照合する。
- `mw-preflop`: dense arena、固定seed、thread数独立のmerge、平均profile、停止評価、checkpointとviews。
- `cli/tests`: 公開入力、help、出力、run lifecycle、signal/resume、artifact dispatchとexit code。
- `daemon`・`protocol`: HTTP、認証、queue、event offset、再起動とartifact配信。

整数構造の回帰pinは[P1 tree identity](../crates/hu-postflop/tests/tree_identity.rs)と
[P2 tree identity](../crates/mw-preflop/tests/nlh_tree_identity.rs)にある。
P2 tree identityはv1 public treeのnode数・整数状態・action順のhashを固定し、正規化前後の同一性を確認する。
小規模例とfirst-actor上書きの明示拒否は通常suiteに含む。multi-million nodeの4件はignoredで、
深さ・node数で打ち切らずにreleaseで明示実行する。木の入力は性能用と共用の`examples/bench/`、
その他のP2 fixtureは`crates/mw-preflop/tests/fixtures/`にある。
P2のabstraction identityは`crates/mw-preflop/tests/fixtures/tree_abstractions.json`で固定する。
浮動小数点の戦略・EVはhashで固定しない。移動の検証では保存済みbaselineと同条件の実行を比較する。
必須checkとexpensive ignored testは[development.md](development.md)、品質基準は
[products.jp.md](products.jp.md)、参照候補は[HU検証計画](plans/hu-postflop-validation/README.md)を参照する。

## 8. config・保存・query の境界

`spot::Document`が共通Inputをparse・正規化する。製品の`input`が自分のsettingsを解釈する。
`run.toml`は実行したeffective configであり、config hashがartifactと計算identityを結ぶ。
額のkeyとlineの額は全卓で`Nc`に正規化し、tree scriptは本文を保持する。実効configの再正規化は同じbytesとなり、keyとlineの額の丸めwarningは生じない（丸めで変わるscriptのBB sizeは再読込でも警告する）。人向けhistory・action labelは卓の尺度に応じた表示表記を使う（[共通Input第5節](nlh-input-v1.jp.md#chip単位)）。
HU resumeはhistorical/embedded configとcheckpointの互換hashを検証する。
operational overrideは互換identityから分ける。P2はsessionのgame/abstraction/algorithm identityも検査する。

| 保存物 | 所有箇所 | 内容 |
|---|---|---|
| `.ckpt` | `hu_postflop::checkpoint`、`run` | HUの再開stateとconfig、累積solve時間 |
| `.sol` | `hu_postflop::sol`、`artifact` | 量子化平均戦略・per-hand値、保存範囲、configとmetadata |
| `.mwckpt` | `mw_preflop::checkpoint` | trunkのphase・state（Postflop戦略累積を含む）・config・identity、または旧方式のpolicy・RNG・停止確認 |
| `.mwsol` | `mw_preflop::mwsol`、`views` | trunk v6のPreflop平均profileと評価metadata、または旧方式のprofile |
| run記録 | `runfiles`とCLI | manifest、progress、event、結果summary |

P1 checkpoint v5/v6はborrowしたstorage配列から64 KiB単位で逐次LE書込み・並列圧縮し、resumeは最終arenaへ直接展開する。頻度目標付きv6はcontrollerのλも保存する。metadataのbackendは3種類のenumで、Mixedの配列順はregrets（i16）、strategy_sum（f32）、regret_scales（f32）。backendと配列長は書込み前に検査し、v1〜4は再solveを案内して拒否する。
solve/resumeの`drive`は、終了時に新たなcheckpointが必要で`S + W + 2C ≤ limit`ならrun用Rayon poolの`join`でcheckpointと`.sol`を並行生成し、regretを保持する。その他は最後のcheckpoint（P1の`run.final_checkpoint = true`、既定値、の場合）→ `Solver::release_regrets`でregret arenaとscaleを解放 → `.sol`の順とする。falseは全停止理由で最後のcheckpointだけを省く。反復中のcheckpointとcurrent strategyを提供するlive queryはregretを保持する。memory preflightは`max(storage, storage − regret + save_bytes) + compression_bytes`を使う。
`.sol`は両seatのEV pass中にpath-local reachで値を量子化してsref slotへ置き、全nodeのf32値やreachを保持しない。
戦略はEV passに先立ってstorageからsref昇順に計算し、1 batch分ずつ量子化してchunk writerへ渡す。EV pass後の値slotもsref順にchunk writerへ渡し、block用Vecへ移し替えない。
writerはmetadataの後にindex frameを1つのzstd streamとして64 KiB bufferで逐次書き、次に約1 MiBのchunkをu16 byte shuffleして16個ずつ並列圧縮して順に書き、directoryとheaderを最後に書く。読み手（`SolReader` / `SolStore`）はmetadataとdirectoryだけを開く。node照会はindex frameを1回展開し、照会nodeを含むchunkだけを展開・逆量子化する。
`SolStore`は複数threadから照会できる。file読込みとcache管理だけを直列化し、chunkの展開と逆量子化は並列に行う。同じchunkを要するthreadは1回の展開を待つ。
checkpointは再開用、solutionは閲覧用である。保存時の値と未保存Riverの再計算を区別する。
CLIはtyped viewをJSON/CSVへ符号化する。P1のREPL loop・navigation state・文字表示はCLIにある。
artifact形式と公開操作の意味は製品規範と[CLI reference](cli-reference.jp.md)を参照する。

## 9. アプリケーション境界

`solversd`はCLIを子processとして起動し、自身ではsolveしない。永続状態はrun directoryから読む。
`protocol`と`daemon`はsolver crateへ依存しない。Web GUIはCargo workspace外の`web/`（React + TypeScript）にあり、daemonのHTTP clientとして`solversd --ui`から配信する。
CLIのviewer queryは製品APIを使う。HTTP・job・画面状態はdomainへ入れない。
現行のHTTPとviewer境界は[app-architecture.md](app-architecture.md)に記す。

## 10. Multiway Production経路

`prepare`がSpot IRのlower・資源preflightを担う。既定のtrunk経路は`trunk::l0`のPreflop treeとDCFR、`trunk::l1`のheads-up Postflop leaf・評価器、`trunk::tables`のT2/T3（bunchingではboard rank別のT2も）を組み合わせる。foldした席のcardの近似は`trunk::l0::fold_cards`が持つ。own leaf groupsは第一passのclass profileから第二passを構築し、phaseをcheckpointする。EHS²とtablesはmachine cacheに置き、configにpathを持たせない。

run層はsolve/resume・時間制限・協調cancel・checkpoint・停止評価を所有し、progress/eventとJSON/CSV表示はCLIが担う。`views`がartifact query・比較・profile評価を、`derive`が保存済みPreflop平均戦略からP1用combo rangeを返す。P2固有量を`spot`・`runfiles`の共通DTOへ移さない。

以下のarenaとcheckpointの詳細は明示指定された旧MCCFR方式に適用する。

### 10.1 arena と通常の学習・停止評価

Productionはpublic decision treeを列挙し、全Node × current-street bucket × actionの
policy arenaを確保・page touchしてからsweep 0を開始する。new/resumeの資源admissionは
直列・non-retainingで実施し、確認済みnode数の範囲内でpublic treeを構築する。
materializationは解決済みrun thread数のprivate poolを使い、bounded frontierと順序付き
mergeで直列と同じnode ID・arena配置を保つ。error時は並列一時領域を解放後に直列で
再実行する。coreの既存直列constructorも残り、全game adapterへState: Sendを要求しない。
Hot traversalはsampled
world、legal action、regret update、Linear average strategy updateだけを行う。

dense sweep mergeはseat/sample IDと進捗counterを事前検証し、消費済みdeltaの
`Vec<f64>`へ更新前の有限`f32`値を退避する。全slotの加算が成功してからtouchedと
進捗を確定し、途中のerrorでは処理済みslotを逆順に復元する。arena全体のcloneや
追加のevent-sized journalは不要で、重複columnの加算順・丸め・prune floorは保つ。
保証単位は1 sweepであり、同batch内の先行する成功sweepは取り消さない。
cooperative cancelの判定単位は引き続きbatch境界である。

進捗表示はcompleted sweep/traversal/hand-update counterをO(1)で読む。正式な
profile EVとtrained deviationは設定された停止判定境界だけで評価する。

### 10.2 checkpoint と strategy drift のメモリ境界

Multiway checkpointの読込みは、検証済みchunkから所有型のstateを逐次復元する。
全展開payloadを別のRAM bufferへ保持しない。stagingは圧縮chunk、展開chunk、
chunk境界を跨ぐ単一field用の再利用bufferであり、復元後のpolicy/historyや
solver arena自体のメモリは別に必要となる。codecが早く終了しても残りのchunkを
検査してから戻るため、全payloadのchecksum・長さ検査を省略しない。

production checkpoint書込みはlive solverを不変借用し、policyの値やaction labelを
複製せず逐次serializeする。整列・祖先scratchはpublic node数に比例する。
既存owned snapshot/capture APIを保持し、
state 4/container 7のbytesを同じ順序で書く。raw一時fileと4MiB chunk圧縮は共通である。
正式solutionを作る経路にはowned snapshotのstagingが引き続き必要となる。

productionのstrategy driftは`StrategyDriftTracker`へ前回の正規化profileを保持する。
column ID、action数、連続したf32確率を使い、InfoKeyごとのHashMapと
小vectorを保持しない。初回・resume時のbaseline、初出columnのゼロ寄与、node順の
f64集計は既存方式と同じである。tracker領域はarena予算外。
solverはtoy testも含めてdense arenaのみを使い、full recallの構築・復元は明示errorで拒否する。
