# CLI リファレンス

`solvers`は`solvers.nlh/v1`だけを入力として読む。table・line・boardからheads-up Postflopまたは
Preflopを決める。入力は[共通Input規範](nlh-input-v1.jp.md)、
計算・単位・成果物は[Postflop規範](hu-postflop.jp.md)・[Preflop規範](mw-preflop.jp.md)を参照する。
本書は`solvers`と`solversd`のコマンド、flag、終了code、HTTP APIを記す。

## build featureと配布範囲

`cargo build --release -p cli -p daemon`で、PostflopとPreflopの両方を扱う`solvers`・`solversd`を作る。製品を選ぶbuild featureはない。`derive`はPreflopの保存解からPostflopの入力を作る。
配布版の入力から外した[研究用key](nlh-input-v1.jp.md#100で外したkey)は、`cargo build --release -p cli --features research`で作ったCLIで使える。

## 共通のflagと環境変数

| flag / 変数 | 意味 |
|---|---|
| `-h` / `--help` | helpを表示。各subcommandでも使える |
| `-V` / `--version` | `solvers <version> (<git-hash>)`を表示 |
| `--cache-dir DIR` | machine cacheの場所。全subcommandで指定できる |
| `SOLVERS_CACHE_DIR` | `--cache-dir`が無い場合のcache。未指定ならOSの利用者cache directory |
| `NO_COLOR` | ANSI色を無効にする |
| `SOLVERSD_TOKEN` | daemonのbearer token。`--token`を優先する |

cache pathはconfigに書かない。PreflopのEHS² tableは初回に構築し、以後は互換cacheを読む。
cacheのbuild/load通知はstderrへ出す。

versionはworkspaceのsemver（現行`1.0.0`）で、release tagは`v1.0.0`の形式にする。
git-hashはbuild時の`git rev-parse --short=8 HEAD`の結果、Git情報が無ければ`unknown`である。
`solversd --version` / `-V`は`solversd <version> (<git-hash>)`を表示する。
`manifest.json`の`cliVersion`は表示用のhash・build種別を含めず、plain semverだけを保存する。

## `solvers config new`

```sh
solvers config new [--product postflop|preflop] [--template minimal|full] [--out PATH]
```

| flag | 既定 | 意味 |
|---|---|---|
| `--product` | `preflop` | 生成する製品。どちらもschemaは`solvers.nlh/v1` |
| `--template` | `minimal` | `minimal`は短い有効例、`full`は実効configの全section・key。額とlineの額は表示表記（既定tableではBB数値、例`sb = 0.5`）で書く。既定の無い任意keyは省略 |
| `--out PATH` | stdout | templateの出力先 |

Preflopのminimalは6max/100bb cash、Postflopは小さいHU River spotである。
Preflopはminimal・fullとも`[solver.values] three_way`の既定値を明示する。ひな形の`[tree] script`は3人でFlopへ進んだときのbetをpotの50%の1種類、raiseなしとする。scriptを省略した入力にこのruleは追加されない。fullは学習用`boards = 32`など、ほかの[既定値](nlh-input-v1.jp.md#p2multiway-preflop)も明示する。
Postflopの`[solver.stop] check_every`は`"auto"`が既定で、full templateにも明示する。target有りは3〜50 iterationの適応評価、target無しは固定25である。正の整数は従来の固定間隔で、旧版と同じ停止を得るには`check_every = 25`を明示する。
Preflopの設定例は[3max_smoke.toml](../examples/mw-preflop/3max_smoke.toml)、
[6max_100bb_cash.toml](../examples/mw-preflop/6max_100bb_cash.toml)、
[selectors_checkdown.toml](../examples/mw-preflop/selectors_checkdown.toml)、
[straddle.toml](../examples/mw-preflop/straddle.toml)、
[tournament_icm.toml](../examples/mw-preflop/tournament_icm.toml)を参照する。他の例は[examples索引](../examples/README.md)にある。

## `solvers line`

```sh
solvers line <CONFIG> [--moves COMMA-LIST] [--format human|json]
```

卓の初期状態からline prefixをreplayし、次の手番と合法な入力候補を返す。
solver・tree・range・board・economicsなど卓以外の設定は検証しないため、
未完成のconfigでもlineを組み立てられる。TOML自体はparse可能である必要がある。
`--moves`なしではconfigの`spot.line`を従来の厳密なline規則でreplayする。
指定時はcomma区切りのtoken列で置換し、`--moves ""`は空prefixである。
省略された途中のactionを補わず、prefix末尾から次の手番を返す。
`--format`の既定は`human`。不正なmoveは`NLH004`で1-basedのmove indexを示しexit 2となる。
`spot.line`と`--moves`のbet / raise額は、接尾辞なしまたは`bb`付きのBBと整数chipの`Nc`表記を混在できる。BB額は`table.chip_rounding`で整数chipへ丸め、`Nc`は正確に扱う。構文と行動の合法性は丸め後も検査する。
数値は各単位で最短表記とする。例えば`bb_chips = 1000`では`r2.5`、`r2.5bb`、`r2500c`が同額で、
`r2.50`は`NLH004`。`bb_chips = 3`では`r1`と`r3c`が同額である。
実効configの`spot.line`は常に`Nc`へ正規化する。人が見る表示は下記の表示表記に従う。

JSONは次のobjectである。特記以外の金額はBB単位のnumber。

| field | 型・意味 |
|---|---|
| `moves` | string[]。replayした明示token列 |
| `line` | string。prefixのcanonical line表記 |
| `bbChips` | number。1 BBあたりのchip数 |
| `actions` | replayしたaction object[]。各objectは`street`、`seat`、`position`、`action`、`implicit` |
| `street` | `"preflop"` / `"flop"` / `"turn"` / `"river"`。cursorのstreet |
| `pot` | 現在のengine stateのpot（terminal時の未call額refund適用前） |
| `button` | buttonの固定seat ID（number） |
| `seats` | 卓の時計回りの固定seat ID順のseat状態object[]（下記）。fold / all-inした席も含む |
| `complete` | terminalでなく、active playerが2人以上で、現在streetのactionが無いpostflop開始状態ならtrue。solver入力全体が有効という意味ではない |
| `boardCards` | postflop開始streetに必要な枚数（3 / 4 / 5）、それ以外はnull。実際のboardの検証結果ではない |
| `players` | foldしていないplayer数（all-inを含む） |
| `next` | 次の手番object、手番が無ければnull |
| `terminal` | hand終了またはall-in runoutを含む、これ以上のbetting手番が無い状態 |

`seats`の各objectは`seat`（固定ID）、`position`（position名）、
`stack`（残りstack）、`wager`（現在streetへの投入額）、
`committed`（ante・blindを含むhand全体への投入総額）、
`status`（`"active"` / `"folded"` / `"allIn"`）を持つ。
金額はすべてBB単位で、全席の`committed`の合計は`pot`となる。
streetが閉じた直後は全席の`wager`が0になる。GUIはこれらの値を用い、
blind・ante・stackやseat状態を独自に再計算しない。

`next`の全fieldは`seat`（number）、`position`（string）、`street`（上記street）、
`toCall`（callに必要な額）、`stack`（残りstack）、`wager`（現在streetの投入総額）、
`options`（合法入力候補object[]）。seatは既存の固定IDでBTN=0、SB=1、BB=2、
UTG=3、HJ=4、CO=5であり、現在の手番順の連番ではない。

`options`は`kind`、`token`、必要な場合だけ`amount` / `min` / `max`を持つ。
不要な金額fieldはnullではなく省略する。

| `kind` | `token` | 金額 |
|---|---|---|
| `fold` | `f` | 無し |
| `check` | `x` | 無し |
| `call` | `c` | `amount`は実際のcall額（toCallと残りstackの小さい方）。all-in callも`call` / `c` |
| `bet` | `b` | `min` / `max`は合法なbet-toの範囲 |
| `raise` | `r` | `min` / `max`は合法なraise-toの範囲 |
| `allIn` | `a` | `amount`はall-inのstreet投入総額。bet / raiseの場合だけ |

bet / raiseの金額は追加投入額でなくstreet投入総額であり、
候補の`b` / `r`に金額を付けて`b3` / `r9`のように送る。
`a`はall-in bet / raise専用である。
`actions`は既存replay形式を維持する。`street`は上記、`seat`は固定ID、
`position`はposition名、`implicit`は暗黙foldならtrue。
`action`はfold/checkなら`"fold"` / `"check"`、それ以外は
`{"call":{"amount":1,"all_in":false}}`、
`{"bet-to":{"to":3,"all_in":false,"full_raise":true}}`、
`{"raise-to":{"to":9,"all_in":false,"full_raise":true}}`の形である。
この`action`内の`amount` / `to`も`validate --format json`と同じBB単位である。

## `solvers validate`

```sh
solvers validate <CONFIG> [--format human|json] [--show-effective]
                         [--write-effective PATH] [--resources]
```

| flag | 既定 | 意味 |
|---|---|---|
| `--format` | `human` | 説明文またはJSON |
| `--show-effective` | 無効 | 既定値を展開し、外部tree sourceをinline化した実効configも表示 |
| `--write-effective PATH` | 無効 | 再parseできる実効TOMLを保存 |
| `--resources` | 無効 | 木の規模とsolveに必要なmemoryの見積りを表示 |

human表示は製品（`product=Postflop`または`product=Preflop`）、開始状態、lineの行動、treeのparam・展開済みrule、警告を示す。
BB指定値が丸めで変わった場合は、key、lineのaction、script位置または既定SBの位置、指定BB値、結果のchip数と丸め方式を警告に表示する。
Preflopの開始rangeでclass内のcombo weightが異なる場合は、該当する席とclassを標準エラーに警告する。JSON表示では`warnings`にも含める。
実効configは全tableで額のkeyと`spot.line`の額を`Nc`文字列とし、受け付けるkeyの既定値を明示する。stackが異なる場合は全positionを`[table.stacks]`に書く。tree script本文はそのまま保持する。1.0.0で外したkeyは固定値と同じなら出力せず、固定値と異なる保存値や研究用の値は残す。
`--show-effective`・`--write-effective`、`run.toml`、`--print-config`、solutionとcheckpointに埋め込むconfigはこの形式である。再正規化は同じbytesになり、keyとlineの額の丸め警告を繰り返さない（tree scriptは書いたまま残すため、丸めで変わるscriptのBB sizeは再読込でも警告する）。
profileの出力順はlock、incentive、frequency、freeze_upstreamであり、旧版の順で保存されたrunとcheckpointの互換性hashは維持する。
人が見る額（validate、node history、action label、tree、export、inspect、GUI）は、`bb_chips`の素因数が2と5だけなら最短の接尾辞なしBB10進数、それ以外なら`Nc`で表示する。Postflopのline表示の`*`は暗黙foldである。utilityはcashでBB、ICMで賞金単位である。
Postflopのprofile指定時は実際の木へselectorを解決し、humanでは一致node・hand数と各selectorの内訳、
JSONでは`profile`に`matched_nodes`・`matched_hands`・`iso_restricted`・`selectors`・`resolved_nodes`を返す。
不正なselectorやactionは入力errorである。profileが無い場合はfieldを追加しない。
profileの`node`にはrootを示す`root`または空文字列も使える。lockとfrequencyの同一node・同一handへの重複はerror。
`freeze_upstream`はsuit非対称selectorで基準解より細かく展開された木にも対応し、基準戦略をsuit置換して利用する。
基準解側のgroupingがより細かく代表を対応付けられない場合はerror。
`output.solution_streets = "no-rivers"`でもRiverのprofileと固定祖先を保存し、遅延再solveに適用する。
基準fileのSHA-256はvalidate・solve時に大文字・小文字を区別せず照合するが、freeze由来の`.sol`の読込・export・比較時には再読込・再hashしない。
`freeze_upstream`のsolveはprofile対象の最大部分木を自動選択して反復し、外側に基準解の平均戦略をコピーする。
外側の戦略が保存されていない場合、対象が空またはrootを含む場合、または部分木外の残差が停止目標以上の場合は木全体の反復に戻る。frequency目標自体はfallbackの理由にならない。
上流固定に必要な戦略の欠落は従来どおりerror。停止・進捗・結果の評価は木全体で行う。
部分木modeの反復stateはcompactに保持し、外側の戦略は基準解から用いて全木のsolutionを保存する。再開時はmodeと部分木identityを照合し、新modeを選んだ場合は旧whole-tree modeのcheckpointを拒否する。
JSONの主要fieldは次のとおり。共通診断IRのfieldはsnake_case、CLIの追加fieldはcamelCaseである。

| field | 内容 |
|---|---|
| `status` / `schema` / `gameKind` | `valid` / `solvers.nlh/v1` / `hu-postflop`または`mw-preflop` |
| `product` | `HuPostflop` / `MultiwayPreflop` |
| `start` / `effective_stack` | 開始状態とeffective stack。Preflopではstackはnull |
| `actions` | line再生結果。暗黙foldを含む |
| `tree.params` / `tree.rules` | paramのname・kind・value・description、展開済みrule |
| `warnings` | 警告文字列の配列 |
| `amountUnit` / `utilityUnit` | `BB` / `BB`または`prizes` |
| `table` / `economics` / `ranges` | Preflopの卓・経済条件・席別range診断 |
| `ruleHitStatus` | Preflopのみ。`not-checked` |
| `icm` | PostflopとPreflop共通。cashならnull。ICMのfieldPlayers・paidPlaces・mode（15人以下`exact`、16人以上`quadrature`）・quadratureNodes（exactはnull） |
| `resources` | `--resources`指定時のみ。下表を参照 |
| `effectiveConfig` | `--show-effective`指定時のみ。実効configのobject |

| resources field | 製品 | 意味 |
|---|---|---|
| `nodes` / `terminals` / `f32Bytes` / `i16Bytes` / `i16F32avgBytes` | Postflop | 木のnode・terminal数とstorage別bytes |
| `storage` | Postflop | 解決済みstorage名。human表示はautoから選択したことも示す |
| `memoryEstimateBytes` / `memoryLimitBytes` / `withinLimit` | Postflop | `max(storage + checkpointWorkspaceBytes, storage − regret + saveWorkspaceBytes + compressionWorkspaceBytes) + residentBytes`、解決済み上限、上限内か |
| `saveWorkspaceBytes` / `compressionWorkspaceBytes` | Postflop | full `.sol`のpacked値block・sref slot・保存対象/street配列＋上限付き1 batch分の並列戦略作業領域 / `.sol`のchunk圧縮・directory・metadataの書込み予算（thread数によらない） |
| `checkpointWorkspaceBytes` | Postflop | `threads`個のworkerで圧縮するcheckpointのzstd encoder |
| `residentBytes` / `gameBytes` / `profileBytes` / `threads` / `threadWorkspaceBytes` | Postflop | storage以外の常駐量（process領域32 MiB＋`gameBytes`×17/16＋`profileBytes`＋`threads`×`threadWorkspaceBytes`）、compiled game（公開木・終端評価器・viewer索引）、`[profile]`のnode slotと解決の残り、見積りに使うrun threads数、1 workerのengine作業領域。式は[Postflop規範第7節](hu-postflop.jp.md#7-solとcheckpoint) |
| `nodes` / `slots` / `trainingBufferSlots` / `strategyBytes` / `tableBytes` / `workspaceBytes` / `treeBytes` / `memoryEstimateBytes` / `memoryLimitBytes` / `withinLimit` | Preflop | 順に、Preflopの木のnode数、一緒に学習するPostflopの戦略のslot数（passの大きい方）、run threads数のworkerが同時に持つ学習bufferのslot数（地点ごとに8 boardあたり2本と戦略の2行を、大きい順に`threads`個の地点で数え、passの大きい方）、戦略のbyte（1 slotあたり16 byte）、表のbyte、作業領域のbyte、木のbyte、この4つの合計、上限、上限内か。`workspaceBytes`は学習buffer 1 slotあたり10 byte＋地点数×boards×64 KiB＋threads×64 MiBで、threadsとboardsが大きいほど増える。`treeBytes`は1 nodeあたり4096 byteで、`output.action_ev = true`ではaction別の値の分（actionの総数×169×8 byte＋node数×169×8 byte）を足す。`solver.bunching`では`tableBytes`にT2のboard rank表と、terminalごとのfoldした席のcardの係数（2組）を足し、ICMではfoldごとのfoldした席の係数も足す。見積りは実測による保守的な近似 |

Postflopは通常validateでも木の見積りで未使用ruleを確認する。未一致ruleの番号は展開後の各street内で1から数える。
Preflopは`--resources`の有無にかかわらずrule hitを測らず、`rule hits: not-checked`と
`warning: unused tree rules are not checked for preflop configs`を表示する。
validateの正規化出力（`--show-effective` / `--write-effective`）はautoを維持する。autoで両方式が超過した場合、resourcesはi16-f32avgの必要量と`withinLimit: false`を返す。

Postflopのregret bytesはf32で4L、i16・i16-f32avgで2L＋4N（L=storage要素数、N=action node数）。solve/resumeは最後のcheckpointを新たに書き、`storage + saveWorkspaceBytes + compressionWorkspaceBytes + checkpointWorkspaceBytes + residentBytes ≤ memory上限`ならregretを保持してcheckpointと`.sol`を並行生成する。それ以外はcheckpoint（指定時）→ regret配列とscaleの解放 → `.sol`の順とする。solve開始の見積り式は変わらない。

Preflopの通常の`validate`も、Preflopの木を作り、actionの無い手番（空のaction menu）と、512 nodeの深さの上限を検査する。human出力は、両製品とも`economics:`を1行の文で、`resources:`を見出しと、1行に1つのkeyと値で表示する。`target`が無いときは、両製品とも`warnings`に`no stop target: runs until max_iterations or max_time`が入る。

validateはmemory超過を表示し、solve/resumeは確保前に拒否する。
rule hitの定義は[共通Input第9節](nlh-input-v1.jp.md#未使用ruleの警告)を参照する。
PostflopではPreflop ruleがあれば、
効果が無いruleを1つのwarningにまとめる。validateはhuman表示とJSONの`warnings`、
solve/resumeはstderr、reportはboard集合に対して1回だけ表示する。

`[tree]`の未知keyは`NLH002`となる。攻撃回数はscriptの最後の
`flop, turn, river when aggressions >= 3 { remove raise }`などで制限する。
卓の額面は`table.bb_chips`（既定1000）、BB額と計算sizeの丸めは`table.chip_rounding`で指定する。
sizeの百分率は保持された比率へ戻る10進百分率を復元し、他のsize係数とrake率は保持された数値を往復できる最短の10進数として計算する。
額は`stack = 100`、`sb = "1c"`のように単位を値に書く。数値・文字列`"N"`・`"Nbb"`はBB、`"Nc"`は整数chip。旧`stack_bb`・`stack_chips`などのkeyは`NLH002`で拒否する（[共通Input第5節](nlh-input-v1.jp.md#chip単位)）。
tree scriptの接尾辞なし数値と`Nbb`はBB、`Nc`はchip、`N%`はpot比である。例えば旧pot 33%は`33%`と書き、`33`は33 BBとなる。`[tree.params]`の数値overrideも同様で、pot比は`"33%"`とする。`Nx`、`Ne`、`N%stack`、`N%effective`、`a`、`min`も使える。
PostflopとPreflopの木はrootを含む各経路が512 nodeを超えると入力errorとなる。保存済み`.sol`にも同じ上限を適用する。
例えば`turn, river { jam bet >= 85%stack jam raise >= 85%stack }`は現在menuの大きい候補だけをall-inへ置き換える。
`jam`は候補を追加しないのでsizeを足すruleの後へ置く。閾値はliteralの到達額変換だけで求め、
最小raiseへの引上げやMでのcapはしない。`tree.rules`でも`turn { jam raise >= 85%stack }`のように表示する。
近いsizeをまとめる`merge bet within 10%`は、大きい候補から順に直前に残した候補との差がpotの10%以下のものを削除する。`within 10`は10 BBである。
`tree.rules`では`flop { merge bet within 10% }`のように表示する。

## `solvers tree`

```sh
solvers tree <CONFIG> [--node NODE]... [--rest-of-street] [--format human|json]
```

Postflop（`hu-postflop`）configのpublic treeをsolveせずに構築し、指定nodeの行を返す。
Preflop（`mw-preflop`）は`NLH005`（exit 2）で明示的に拒否する。戦略・値・run directoryは作らない。
`--node`の既定は`root`。履歴（`xr10c`、配牌を含む`xx[9d]`など）または
slash区切りのaction label（`check/bet 10`）を指定でき、繰り返し時は指定順に行を返す。履歴のbet/raise額は各streetの到達額であり、前streetの投入額を含まない。
selectorとaction labelの額は表示表記のほか、接尾辞なし・`bb`付きBBまたは`Nc`を受け付け、BBは卓の丸め方式でchipに変換して照合する。profileやrelockのselectorも同様である。
履歴selectorは4096 bytes以下、曖昧な`r...c`は16個以下であり、超過は入力errorとなる。
`all`は全action nodeを木順で返す。chance・terminalも明示selectorで選べる。
未知nodeは入力error（exit 2）であり、無視したりrootへ戻したりしない。
`--rest-of-street`は選択した各nodeの行の直後に、同じstreetでそのnodeより後のaction nodeの行を木の先行順で続ける。
chance・terminal nodeで止まり、それらの行は含めない（選択したnode自身がchance・terminalならその行だけ）。
複数の選択は指定順にそれぞれ展開し、重なる選択の行は重複する。

JSONは`export SOLUTION tree`と同じ意味の
`history`、`kind`、`street`、`actor`、`pot`、`actions`、`children`、`child_kinds`だけを持つ行の配列で、
成果物の保存状態を表す`stored`は含まない。potはBB、chance・terminalのactorとpotはnull。
`children`の各履歴をそのまま次の`--node`へ渡せる。human形式（既定）は履歴・kind・street・actor・potと
各actionから子履歴への対応を簡潔に表示する。配牌label・streetの意味は[Postflop第8節](hu-postflop.jp.md#8-exportとreportの値)に従う。

## `solvers solve`

```sh
solvers solve <CONFIG> --out DIR [--threads N] [--memory SIZE] [--max-time DUR]
```

| flag | 意味 |
|---|---|
| `--out DIR` | 必須。新しいrun directory。既存の非空directoryはqueued runのadoptを除き拒否 |
| `--threads N` | `[run] threads`の上書き |
| `--memory SIZE` | `[run] memory`の上書き。bytes整数またはKiB/MiB/GiB、`auto` |
| `--max-time DUR` | `[run] max_time`の上書き。累積solve時間の予算 |

上書きは実効configに保存する。memoryのautoは両製品で物理RAMの80%である。
停止目標を指定すると、Postflopは`NashConv / 2`、Preflopは`NashConv / 席数`を目標と比べる。
Postflopの`check_every = "auto"`は初回25 iteration、以降は評価iterationとNashConv / 2の履歴から間隔を決める（[入力規範第10節](nlh-input-v1.jp.md#10-solver)）。progressは評価ごとに出すため、target有りでは不等間隔になる。autoの中断・max_time・定期checkpoint判定は25 iteration以下のsub-batch境界で行い、整数では指定間隔で行う。
Preflopの`check_every = "auto"`（既定）の評価間隔は100 iterationである。`max_iterations`の既定は最終passの6000 iterationで、第一passがあるときは別に`first_pass_iterations`（既定1000）を使う。
Postflopは構築前の見積りでrule hitを確認し、未一致ruleを警告する。Preflopのsolve/resumeはrule hitを確認しない。
Preflopの`solve` / `resume`は、class内のcombo weightが異なる開始rangeを標準エラーに警告し、class内の平均weightを使う。

| file | 内容 |
|---|---|
| `run.toml` | 正規化・inline化した実効config |
| `manifest.json` | run identity、state、pid、configSchema、gameKind |
| `run.lock` | process終了まで保持する排他OS lock。artifactには含めない |
| `events.jsonl` / `progress.jsonl` | 状態・checkpoint等のevent / 評価境界の進捗 |
| `run.json` | 終了区間のsummary。両製品で`kind`、`gameKind`、`configSchema`、`status`を記録する |
| `checkpoint.ckpt` / `solution.sol` | Postflopの再開state / 閲覧用戦略・値 |
| `checkpoint.mwckpt` / `solution.mwsol` | Preflopの再開state / 閲覧用平均profile。第一pass中の時間切れ・キャンセルではsolutionを生成しない |
| `pass1.profile.json` | Preflopを2つのpassで解くときの、第一passのprofile |

Preflopのprogressは`phase`（pass）、`iteration`（両passの合計）、`phase_iteration`（各pass内）、`elapsed_secs`、`nash_conv`と補助指標を記録する。
第一passの最後と最終passのiteration 0（均一profileの評価）は同じ`iteration`になることがある。`phase`と`phase_iteration`で区別する。
`run.json`の`evaluation`には席ごとのEV・gainとNashConvを記録する。progressと`run.json`のNashConvは、席数で割る前の値である。
両製品とも停止理由を`run.json`の`status`、`done:`行の`status=`、manifestの`completion`に記録する。
停止理由は`target-reached`、`max-iterations`、`time-limit`、`cancelled`である。
Preflopの`done:`行は`ev_BTN`、`gain_BTN`のようにposition名を使う。
Preflopで複数の停止理由が同時に当てはまるときは、`target-reached`、`max-iterations`、`cancelled`、`time-limit`の順に優先する。
3人のFlopの値を更新すると、最後のpass内のiteration、解いた地点の数、賭けない値へ戻した地点の数、所要秒数を表示し、`events.jsonl`にも記録する。
Postflopのprofile付き`run.json`には`profile`を追加する。`summary`は一致node・hand数、
iso制限とselector内訳、`frozen_nodes`は上流固定node IDの配列、`general_sum`はrake・卓外の選手を含むICM・加点などによる一般和の有無、
`frequencies`は各目標の`entry`・`node`・`target`・`achieved`・`error`・`lambda`である。
到達weightが無い場合の`achieved`と`error`はnull。評価時の頻度はstdoutにも表示し、
既存の`progress.jsonl`形式は変えない。profile無しでは`profile`自体を出さない。
`freeze_upstream`指定時の`profile.solve_scope`は`subtree`または`whole-tree`、`subtree_roots`は部分木根の数、
`fallback_reason`は非fallback時null、fallback時は`no-targets` / `root-target` / `missing-base-strategy` / `outside-residual`である。`outside-residual`は部分木外のNashConvの半分が停止目標以上の場合に選ぶ。
これらはrun summaryに追加し、`.sol`のprofileには追加しない。
`freeze_upstream.line`（`relock --line`）のrunは、評価境界ごとにstdoutへ`iter=N line={...}`を線ごとに出し、
終了時に`line: parent=... action=... node=... pot=...bb reach=... exploitability=... target=...`と
`note: conditional result: ...`を線ごとに出す。`run.json`には`profile.conditional = true`と`profile.lines`
（各要素は`parent`・`action`・`node`・`pot_bb`・`reach`・`exploitability`・`target`）を加える。
`iter=N expl_p0=...`の行、`progress.jsonl`、`run.json`の`explP0`・`explP1`・`nashConv`は従来どおり木全体の値である。
意味は[Postflop規範](hu-postflop.jp.md#線の解き直しfreeze_upstreamline)に従う。

Postflopのstorageは`auto`（既定）・`f32`・`i16`・`i16-f32avg`。autoは解決済みmemory上限にf32の必要量が収まればf32、次にi16-f32avgを選び、i16は選ばない。両方超過なら両必要bytesと上限を示しexit 75。solve表示は具体backendと自動選択の理由を1行で示す。run.toml・checkpoint・`.sol`は具体値を保存する。`config new --product postflop --template full`にもこの選択肢を表示する。
Postflopの`.sol`は通常version 7、profile付きversion 8、no-riversのRiver制約付きversion 9、checkpointは通常version 5、木全体で頻度目標付きならversion 6、部分木modeならversion 8を受理する。非対応の旧成果物はconfigを現行形式へ移行して再solveする。
成果物の内容・version・互換性hashは[Postflop第6〜7節](hu-postflop.jp.md)・[Preflop第6節](mw-preflop.jp.md)を参照する。
checkpointとsolutionは用途が異なる。Preflopのsolutionは未保存columnや量子化前の完全stateを復元できない。
Preflopは`.mwckpt` version 11と`.mwsol` version 10を使う。`.mwsol`と`run.json`にはFlopの人数別とTurn・Riverの値の出し方を記録する。旧versionの診断は[拒否と終了code](#拒否と終了code)を参照する。

### 0.xの互換方針

入力の互換性単位はschema `solvers.nlh/v1`であり、binaryのversionとは別に扱う。
`.sol`とcheckpointの形式versionは0.xのminor releaseで変更し得るため、旧成果物の互換性は保証しない。
未対応の旧形式は明示errorで拒否する。configを現行の`solvers.nlh/v1`へ移行して再solveする。
変更点と配布物の制約は[CHANGELOG](../CHANGELOG.md)を参照する。


## `solvers relock`

```sh
solvers relock <SOURCE> (--out DIR | --print-config)
    [--add FILE|-]... [--node SEL [--hands RANGE | --category EXPR]
    --strategy "check=0.25,bet 1=0.75" [--confidence P]]
    [--replace] [--clear-profile] [--freeze-upstream [--line]]
```

Postflopの既存解を基にprofileを編集して再solveする。`SOURCE`は`run.toml`と
`solution.sol`を持つrun directory、またはconfigを埋め込んだPostflop `.sol`である。
Preflopは対象外。既定では上流も自由にして木全体を再solveする。

| flag | 意味 |
|---|---|
| `--out DIR` | 実効`run.toml`を書き、`solvers solve <config> --out DIR`と同じ成果物・進捗・終了codeでsolveする |
| `--print-config` | merge後の実効configをstdoutに出し、solveしない。`--out`とどちらか一方を指定 |
| `--add FILE|-` | `[[profile.lock]]` / `[[profile.incentive]]` / `[[profile.frequency]]`のTOML断片を追加。繰り返し指定でき、`-`はstdin |
| `--node SEL` | 1件のlockを簡単に追加するnode selector。`--strategy`と併用 |
| `--hands RANGE` / `--category EXPR` | quick lockの対象hand rangeまたはcategory式。省略時は全hand |
| `--strategy` | quick lockのaction labelと確率をカンマ区切りで指定 |
| `--confidence P` | quick lockのconfidence |
| `--replace` | 追加するentryと同じ種類・同じ`node`文字列の既存entryを追加前に除去 |
| `--clear-profile` | 追加前に元の`[profile]`全体を削除（既存の`freeze_upstream`も含む） |
| `--freeze-upstream` | 追加したprofileの上流をSOURCEのsolutionに固定する |
| `--line` | `--freeze-upstream`と併用する。実効configに`freeze_upstream.line = true`を書き、lockで固定した行動の先の線だけを解き直す |

通常は既存profileに追記する。重複は通常のprofile検証で拒否される。
`--clear-profile`は最初に適用し、`--freeze-upstream`はSOURCEのsolutionを新たな基準として設定する。
不正なSOURCE、Preflop、断片、strategy構文、profile selectorの解決errorはexit 2。
lock確率の和は絶対許容誤差1e-6で検証する。f32演算を含む正確な境界は[共通Input規範](nlh-input-v1.jp.md)を参照。
`export <sol> lock`で得た断片も`--add`に使える。

`--line`は、到達の小さい線を「親nodeに着いた全rangeがその行動を取る」という仮定で解き直す。
全handに1つのactionを確率1で与えるlock（`--node P --strategy "ACTION=1"`、`--hands`・`--category`・`--confidence`無し）だけを
profileに置く。停止条件はその線のexploitabilityで、`%pot`のtargetは線のnodeのpotを基準にする。
親がrootでも、その行動の先の部分木だけを反復する。結果は仮定つきで、stdout・`run.json`・`.sol`のsummaryに表示する。
`--line`を付けない呼び出しの動作は変わらない。`--freeze-upstream`無しの`--line`はexit 2。
条件に合わないprofileは`NLH003`（exit 2）。`--line`のrunは`solvers resume`で再開できない。

## `solvers resume`

```sh
solvers resume <RUN> [--out DIR] [--threads N] [--memory SIZE] [--max-time DUR]
                     [--checkpoint-interval DUR] [--max-iterations N] [--stop-target X]
```

`RUN`はrun directoryまたは自己完結した`.ckpt` / `.mwckpt`である。
directoryでは製品のcheckpointを選び、埋込みconfigの互換性を検査する。1.0.0で入力から外したkeyが保存済みconfigにあっても、保存された値を使って再開できる。非対応の形式や互換性hashの不一致で再開できない場合は、現行configから再solveする。
solveとresumeは出力directoryの`run.lock`をfile更新前に排他取得し、process終了まで保持する。元directoryが使用中のin-place resumeはdirectoryとmanifestのpidを示してexit 1で拒否し、config・manifest・eventを変更しない。`--out`は出力先だけをlockし、実行中sourceからもforkできる（sourceは書き換えない）。crash後のlock fileの残存自体は再開を妨げない。
両製品とも`[run] final_checkpoint`（既定true）がfalseなら、停止理由によらず終了時のcheckpointを省く。定期checkpoint、Preflopのpass間のcheckpoint、解の保存は変わらない。`run.toml`で再開前に変更できる。keyの無い旧runはtrueになる。CLI flagは無い。
Postflopのcheckpoint置換失敗は約10秒間backoffして再試行する。定期保存が失敗すると警告し、次の間隔で再試行する。最終保存が失敗した場合は`.sol`出力後にエラー終了する。checkpoint metadataが16 MiBを超える場合は反復開始前に拒否する。
最終checkpointを省いたrunの再開は最後に保存したcheckpointから続ける。progressの既存行はcrash再開と同じく残して追記するため、同じiterationの行が再度現れ得る。checkpointが無ければ再開できず、`run.toml`から再solveする。
Postflopのautoはrun directoryの`progress.jsonl`からcheckpoint iteration以下の評価履歴を復元し、同じiterationの重複は最後の行を採用する。同じ方式で次の評価iterationを再計算する。progressが無い・読めない場合（裸のcheckpointを含む）は履歴無しでcheckpoint iteration＋25から評価し、max_iterationsで切る。この場合は一度に解いたrunとの評価iteration一致を保証しない。checkpoint形式は変えず、旧run.tomlの`check_every = 25`は固定25で再開できる。

| flag | 適用 | 意味 |
|---|---|---|
| `--out DIR` | 両製品 | 新しい空directoryへfork。未指定なら元directoryを更新 |
| `--threads` / `--memory` / `--max-time` | 両製品 | run設定の上書き。max_timeは再開前を含む累積予算 |
| `--checkpoint-interval DUR` | 両製品 | wall-clock checkpoint間隔 |
| `--max-iterations N` | 両製品 | `solver.stop.max_iterations`の上書き。累積上限。Preflopでは最終passの上限（第一passは別予算） |
| `--stop-target X` | 両製品 | `solver.stop.target`の上書き。cashは`N%pot`か`Nbb`、tournamentは`N%prizes`か`Nprizes` |

両製品とも、run directoryの`run.toml`で変えられるのは`[run]`、`[meta]`、`solver.stop.max_iterations`、`solver.stop.target`である。Postflopの[1.0.0で外したkey](nlh-input-v1.jp.md#100で外したkey)のうち、CFR精度を変更できるのは研究用buildだけである。
checkpointの設定より`run.toml`が優先され、flagはさらに優先される。再開後の`run.toml`には実際に使った値を保存する。
ほかのkeyがcheckpoint内の設定と異なるときは、`checkpoint config does not match run.toml at <key>; refusing to resume. …`を表示してexit 3で断る。ファイルは書き換えない。
checkpointを直接渡した場合は埋込み設定を使う。Preflopではdirectoryに`run.toml`が無い場合も埋込み設定を使う。
`--out`で再開する場合は元のdirectoryの`run.toml`を読み、元の`progress.jsonl`を出力先へ写す。
上限が保存済みの反復数より低い場合は、`--max-iterations`または`solver.stop.max_iterations`を示して`NLH003`（exit 2）で断る。
Postflopの再開では、次の変更も`NLH003`（exit 2）で断る。

- 予定上限を学習の割引に使う方式で解いたrunの反復上限は変更できない。
- 頻度目標があるrunの反復上限は、上限で変わる評価の間隔が学習に影響するため変更できない。
- `freeze_upstream`があるrunの停止目標は、目標の設定で計算範囲を決めたため変更できない。

Preflopは、checkpointの置き換えに失敗すると、約10秒のあいだ繰り返す。それでも定期の保存または第一passの終わりの保存に失敗したときは、`warning: checkpoint save failed; will retry at the next interval: …`を表示して解き続け、次の間隔でもう一度保存する。最終passの終わりの保存に失敗したときは、`solution.mwsol`と`run.json`を書いたうえで、checkpointのpathを示してrunを失敗にする（[Preflop規範第5節](mw-preflop.jp.md)）。
Preflopのgame fingerprintはchip単位のgame設定を識別するscheme v3である。
Preflopのcheckpointの識別情報は、FlopとTurnの手の組を決めるcomboの範囲（そこまでに配られたcardと重ならないcombo。2026-11-28から）を含む。それより前のcheckpointは再開を拒否するので、再solveする。
同じdirectoryへの再開はmanifestのidentityを保ち、eventsのseqと進捗を追記する。
events/progressのwriterは再開前に最後の改行以降の不完全な末尾だけを切り捨て、完全な行は保持する。Postflopの評価履歴も不完全な最終行だけを無視し、改行済みの不正JSONがあれば従来どおり履歴無しへ戻る。
終了時にsolution、run.jsonを更新する。Postflopは直前のcheckpointと同じiterationの終了時再保存・eventを省く。Preflopは保存したpassから再開し、第一passで止まる場合はsolutionを生成しない。

## `solvers status` / `solvers watch` / `solvers runs ls`

```sh
solvers status <RUN> [--format human|json]
solvers watch <RUN> [--from OFFSET] [--poll-secs SECS] [--format human|json]
solvers runs ls <ROOT> [--format human|json]
```

| flag | 既定 | 意味 |
|---|---|---|
| `--format` | `human` | status/listはJSON object、watchは1 eventにつき1行のJSON |
| `--from` | `0` | watch開始のevents.jsonl byte offset |
| `--poll-secs` | `1` | watchのpoll間隔。最小0.05秒 |

statusはstate・進捗・completion・受付時刻（`createdUnixMs`、JSONだけ）と`eventsOffset`を返す。runningのpidが消えた場合は同一hostで
`interrupted`を導出し、JSONの`recordedState`へ記録状態を残す。`resumable`は停止状態とcheckpointの存在による表示である。
Windowsではprocessの終了とcreation timeを確認する。run開始時刻より1秒超遅く作成された同じpidは別processとみなし、access deniedは保守的にaliveとする。
watchは停止時までeventを追い、不完全な末尾（最後の改行以降）をoffsetに含めない。statusの`eventsOffset`も同じ完全record境界であり、progressも不完全な最終行を無視する。runs lsはROOT直下だけを列挙する。
heads-up postflopの`completion`は`target-reached`、`max-iterations`、`time-limit`、`cancelled`のいずれかで、statusとruns lsに表示される。旧runの記録値は変更しない。
event追記の失敗時は警告を一度出し、そのsolveまたはresumeの残りの実行中は以後のevent追記を停止する。これはPreflop solverにも適用される。
これらはconfigをparseせず、旧run directoryも読める。JSONの`configSchema` / `gameKind`は記録値を保つ。
旧runの`resumable`表示は現行CLIの再開互換性を保証しない。
`status`・`runs ls`・daemonの一覧では、両製品とも`progress`に最後に記録したiteration数を返す。読めないrunは一覧から除き、ほかのrunの照会・復旧を続ける。

## `solvers inspect`

```sh
solvers inspect <CONFIG> [--iterations N] [--target-nash-conv X]
solvers inspect --sol PATH [--river-iterations N] [--river-target X]
solvers inspect <RUN|SOLUTION.mwsol> [--node NODE] [--view VIEW] [--actor SEAT]
                                    [--seed N] [--eval-boards N]
```

Postflop configをその場で解いてREPLを開くか、Postflopの`.sol`、Preflopの`.mwsol`またはrun directoryを読む。
CONFIGと`--sol`は排他である。入力やviewが使わないflagを明示すると、flag名を示して入力error（exit 2）になる。flagを省略したときは従来どおりの既定値を使う。

| flag | 既定 | 適用・意味 |
|---|---|---|
| `--iterations N` | config | Postflop live solveの反復上限 |
| `--target-nash-conv X` | config | Postflop live solveのNashConv上限。utility単位 |
| `--sol PATH` | 無し | Postflopの保存solutionを開く |
| `--river-iterations N` | `500` | `--sol`専用。Postflopの未保存Riverを遅延再解決する反復予算 |
| `--river-target X` | 無し | `--sol`専用。その再解決のNashConv上限 |
| `--node NODE` | `root` | Preflopの`summary`以外。root、履歴token、32桁history key、`/`区切りaction label/index。額の表記と照合はexportと同じ |
| `--view VIEW` | `node` | Preflop。`node` / `summary` / `strategy` / `range` / `ev` |
| `--actor SEAT` | nodeのactor | Preflopの`node`と`strategy`のgridのseat |
| `--seed N` | `0` | Preflopの再評価seed。run directoryに対する`--view ev`のrootだけ |
| `--eval-boards N` | configの`eval_boards`（既定1024） | Preflopの再評価board数。2以上の偶数。run directoryに対する`--view ev`のrootだけ |
 
Preflopの`--view ev`が返すものは、入力とnodeで変わる。

| 入力 | node | 返すもの |
|---|---|---|
| run directory | root | `solution.mwsol`を開いたうえで、同じdirectoryのcheckpointから再評価した結果（`evaluate`と同じ形で、`unit`を持つ）。値の表は返さない |
| `.mwsol`を直接指定 | root | 保存済みの最終評価`stored_evaluation`（最終評価がない解では`null`）と、`unit`（`"BB"`または`"prizes"`）、`node`、`actor`、`grid` |
| どちらでも | root以外 | `unit`、`node`、`actor`、`grid`。`stored_evaluation`のkeyは無い |

`grid`は手番の席のstrategy gridで、terminalでは`null`である。`node`は`pot`と`remaining_stacks`をBBで持つ。再評価の結果と`stored_evaluation`の`seats[].seat`は0始まりのseat indexで、`position`にposition名を持つ。`--view summary`の`seats[].seat`はposition名である。
`--eval-boards`と`--seed`は、ほかのview、root以外、`.mwsol`の直接指定では入力error（exit 2）になる。`--view ev`は手番の席の値を返すため、`--actor`は指定できない。
Preflopの戦略とrangeの表では、各cellの`class`が`AKs`などの開始handの種類を表す。戦略表の`status`は、開始rangeにないclassでは`not-in-range`、開始rangeにあるclassでは、戦略行があれば`visited`、なければ`unvisited`である。nodeでの到達weightが0でも、開始rangeにあれば`not-in-range`にはならない。
Preflopのstrategy gridのcell（`--view strategy`、`--view node`の`strategy13x13`、`--view ev`の`grid`）は、`ev`（nodeの値。そのclassを持つ手番の席の値）と`action_ev`（action labelから値へのobject）を持つ。値の無いclassと、値を保存していない解（`[output] action_ev = false`）では、どちらも`null`である。値の定義と単位は[Preflop第7節](mw-preflop.jp.md)を参照する。

PostflopのREPLは次を使う。

| command | 意味 |
|---|---|
| `show` | nodeの手番・action・頻度 |
| `go <action\|index>` | 子へ進む。chanceではcardを指定 |
| `up` / `root` | 親 / rootへ戻る |
| `grid <action\|index>` | class別のaction確率を13×13で表示 |
| `range <oop\|ip>` | root range weightを表示 |
| `eq` | 現board・到達rangeでのOOP class equity |
| `combos <class>` | combo別action確率 |
| `ev` | root summaryのEV・expl・NashConv・iterations |
| `help` / `quit` / `exit` | help / 終了 |

iso併合dealは代表cardに`*`を付ける。member表示のremapは未対応である。
複数のsuit同型cardを表し代表cardが記録されない`[dealN]`の先では`eq`を拒否する。親streetのnodeまたは具体的なcardを持つbranchでは使える。
未保存Riverの戦略・値は再計算値であり、保存時の値ではない。`export --resolve-rivers`も同じ再解決を使う。

Preflopでは、`.mwsol`に対する`export`の`lock`、知らない`--actor`、範囲外のseat index、正しくないnodeの指定は、入力error（exit 2）である。保存した評価を持たないsolutionの`evaluate`もexit 2である。

## `solvers browse`

```sh
solvers browse <FILE> [--config TOML] [--color auto|always|never] [--node NODE]
```

Preflopの保存解をstdin/stdoutのREPLで見る。pipeからのcommandも同じように読む。
拡張子ではなく内容で`.mwsol`または`"format": "p2-class-profile"`、version 1のJSONを判別する。
class-profile JSONは実験用の出力であり、headerにexperimentalと表示する。
`.mwsol`の閲覧対象はPreflopだけであり、Postflopへ進むedgeはPreflop境界として表示する。
Postflopの`.sol`やその他の入力、無効な開始nodeは入力error（exit 2）である。
`.mwsol`の破損・非互換はexit 3である。

| flag | 既定 | 意味 |
|---|---|---|
| `--config TOML` | なし | class-profile JSONに対応する設定。設定からPreflopの木を構築しdecision数・path・actor・actionを検証。`.mwsol`との併用は入力error（exit 2） |
| `--node NODE` | `root` | `export --node`と同じroot、history token（`r2.5c`）、`/`区切りaction label/index。額は表示表記・BB・`Nbb`・`Nc`。`.mwsol`は32桁history keyも受ける |
| `--color` | `auto` | autoはstdoutがterminalかつ`NO_COLOR`未設定のときANSI truecolorを使う。alwaysは常に色を使い、neverはplain text |

| command | 意味 |
|---|---|
| `show` / 空行 | file kind、席名付きpath、actor、保存されているpot/stack、action indexと集計頻度。action labelは`export`と同じ表示表記（`raise to 2.5`） |
| `go <action\|index>` / 裸のindex | 子へ進む。actionの額は表示表記・BB・`Nbb`・`Nc`で書ける |
| `up` / `root` / `path` | 親 / rootへ戻る / `--node`で使えるhistory token（rootでは`root`）を出す |
| `strat` / `mix` | pathとactorの1行headerに続くactorの13×13 class strategy。最大確率actionの短縮名と%。下に短縮名と集計頻度のlegend |
| `grid <action\|index>` | 指定actionのclass別確率（%） |
| `range [seat\|position]` | actor（既定）または指定seat indexまたは既知のposition名（例`range BTN`）の到達range。最大class weight比（%）と総combo数 |
| `combos <class>` | AA、AKs、AKo等のclass単位のaction確率。`.mwsol`に値が保存されていれば、action別の値も並べる |
| `ev` | `.mwsol`の保存済みroot評価に続けて、手番のあるnodeでは、手番の席のnodeの値（class別）を13×13で表示する。値が保存されていなければ`per-node EV: not available`と表示する。class-profile JSONを開いたときは使えない |
| `ev <action\|index>` | 指定actionのclass別の値を13×13で表示する（`.mwsol`のみ） |
| `help` / `quit` / `exit` | help / 終了 |

gridは行・列A〜2、対角にpair、上にsuited、下にoffsuitを置く。戦略とEVのgridでは、開始rangeにないclassを`NIR`と表示する。戦略gridで到達weightが0か不明、または確率が未保存のほかのclassは`--`である。`combos`は、開始rangeにないclassには確率を出さず、`not-in-range`と表示する。
strategyの色はaction mixで合成し、foldは青、check/callは緑、raiseは小さいsizeの橙から大きいsizeの赤、all-inは暗赤である。
到達rangeは開始combo weightに、その席自身がpath上で選んだaction確率だけを掛ける。
range gridはclass内の1 comboあたりweightを最大値で割る。頻度はactorの到達combo数で加重し、
戦略・到達量が既知のclassに条件付ける。既知coverageをcombo数で示し、不明値を0や一様戦略へ補完しない。
`--config`ありのJSONは設定の開始range・positionを使い、各edgeをbetting stateで再生したpot・残stack（BB）を表示する。
照合はtree構造の一致であり、profileの生成元configの同一性を保証しない。EVはnot availableのままである。
`--config`なしのJSONには開始range・position・pot・stackが無いので、全席の開始rangeをfullと仮定してheaderで明示し、
他の値はnot availableとする。REPL内の誤commandはerrorを表示して継続する。

## `solvers report`

```sh
solvers report <CONFIG> (--boards LIST | --boards-file PATH) [--output PATH]
```

Postflop専用。各boardで`spot.board`を置き換えてlineを再生し、root集計のCSVを出す。
boardはlineの開始streetに合う必要がある。storage・並列設定を使い、max_timeはboardごとに判定する。
`--boards`と`--boards-file`はどちらか一方を必ず指定する。

| flag | 意味 |
|---|---|
| `--boards LIST` | カンマ区切りの3/4/5 card board。例`"Ks7h2d,Ks7h2c"` |
| `--boards-file PATH` | 1行1board。空行・`#`で始まる行を除く |
| `--output PATH` | 未指定はstdout |

未一致ruleは全boardで一度も当たらなかったものだけを最後に警告する。
CSV列とEVの基準は[Postflop第8節](hu-postflop.jp.md)を参照する。

## `solvers export`

```sh
solvers export <SOLUTION> <VIEW> [--node NODE]... [--rest-of-street] [--format json|csv] [--output PATH]
               [--resolve-rivers [--river-iterations N] [--river-target X]]
```

VIEWは`strategy` / `actions` / `range` / `ev` / `tree` / `summary` / `decision` / `lock`である。
`decision`はJSON専用で、同じnodeの`actions`・`strategy`・`ev`を1回の読込みで1つのobjectにまとめる。Preflopでは`tree`と`range`も返す。
各keyの行は同名viewの出力と同じ順である。Preflopの終端nodeでは`tree`と`range`の行だけを返す。action別の値を保存していないPreflopの解では`ev`は空配列になる。
Postflopでは`--resolve-rivers`の再解決を3つのviewで共有する。`--format csv`は入力error（exit 2）になる。
`lock`はPostflopの単一action nodeの到達可能comboごとの平均戦略をaction label付き
`[[profile.lock]]` TOMLとして出す。`--node`は1つだけ指定し、`all`・`--rest-of-street`は使えない。
CSVとPreflopでは使えない。`--format`の省略時と`--format json`ではTOMLを出力する。必要なら`--resolve-rivers`を使える。
生成断片をconfigに貼り付けて編集する。確率は保存時の量子化精度に従い、和を1に正規化する。
`.sol`はPostflop、`.mwsol`はPreflopのreaderで読む。Preflopの成果物にPostflop専用のflagを指定すると、flag名を示して入力error（exit 2）になる。

| flag | 既定 | 意味 |
|---|---|---|
| `--format` | `json` | JSONまたはCSV |
| `--output PATH` | stdout | 出力先 |
| `--node NODE` | `root` | node別のviewで使う。Postflopは履歴`xr3.3c`、action/chance label path、`all`を使える。Preflopはroot（空文字列も可）、履歴token、32桁history key、`/`区切りaction label/indexを使う。繰り返すと指定順に行を連結する。額は表示表記、BB、`Nbb`、`Nc`を受け、卓の丸め方式で照合する |
| `--rest-of-street` | 無し | Postflopのnode別のviewで、各指定nodeの後にそのstreetで続くaction nodeを前順で足す。chance・terminalで止まる。`lock`とPreflopでは使えない |
| `--resolve-rivers` | 無し | Postflopの`actions` / `strategy` / `ev` / `decision` / `lock`で、no-riversの未保存River節点を再解決する。Riverのprofileと固定祖先を適用し、frequencyは元runの最終λを固定する。基準`.sol`は不要。値は再計算である。Postflopのほかのviewでは使わない。Preflopでは入力error（exit 2）になる |
| `--river-iterations N` | `500` | その再解決の反復予算（`--resolve-rivers`が必要） |
| `--river-target X` | 無し | その再解決のNashConv上限（`--resolve-rivers`が必要） |

Preflopの`run.json`の`evaluation.seats[]`は`seat` indexと`position`名を持つ。

PostflopとPreflopの`export summary`は`utility_unit`（`BB`または`prizes`）を持ち、CSVでは最終列に置く。Preflopの`inspect --view summary`も同じkeyを持つ。

Preflopの`--node all`は、action nodeだけを木の順（親が先、子はactionの順）で選ぶ。terminalは、nodeを名指しすれば選べる。
Preflopの`range`の列は`history,seat,class,weight`、`strategy`の列は`history,actor,class,weight,probabilities,status`である。

`history`、`seat`、`actor`、`weight`、`probabilities`などの列名はPostflopと共通である。手の列はPostflopで`combo`、Preflopで`class`である。potの単位は両製品ともBBである。artifactに無い値はJSONのnull、CSVの空欄、
無い配列は空配列であり、ゼロの測定値ではない。actionsの頻度はclassごとの当該seatの
到達weightで加重し、未訪問等で到達量が不明なら頻度もnullとなる。
solveが書くPreflopの解は、判断nodeごとに全classの行を持つ。開始rangeにないclassは、学習していない一様な確率と到達weight 0の行になり、値を持たない。`strategy`と`ev`では、手番の席について、開始rangeにないclassの`status`は`not-in-range`、開始rangeにあり戦略行があるclassは`visited`である。行がなければ、`strategy`では省き、`ev`では開始rangeにあるclassを`unvisited`とする。手番でない席の`ev`行の`status`は`null`（CSVでは空欄）である。
Preflopのseat/actorは埋め込みInputの`table.positions`のseat順に対応するposition名（`BTN`、`SB`、`BB`など）であり、Postflopの`oop` / `ip`ではない。inspectのactor指定はposition名またはseat indexを受け付ける。
Preflopの`range`・`strategy`・`ev`の`class`は169種類の開始handのいずれかである。`weight`はclass内の全comboの平均weight（0..1）である。部分的なcombo指定は平均され、個別weightを復元できない。後続nodeの到達weightは自席の過去actionで条件付けたもので、他席のactionやcard removalを反映した正確な条件付き確率ではない。
Preflopの`export ev`の列は`history`、`seat`、`class`、`weight`、`ev`、`action_ev`、`status`で、行は`range`と同じである（nodeの全席・全class）。手番の席のclassのうち、値が保存されている行だけが値を持つ。`action_ev`はnodeのaction順（`actions`・`tree`と同じ順）の値の配列（CSVでは`|`区切り）、`ev`は保存確率で重みを付けた合計（Σ 確率×`action_ev`）である。`action_ev`は保存する前の平均戦略で計算した値で、`ev`は保存した（f32、既定ではu16に丸めた）確率で計算するので、丸めの分の差がある。他の席の行、値の無いclass、値を保存していない解（`[output] action_ev = false`）では、`ev`はnull（CSVでは空欄）、`action_ev`は空配列（CSVでは空欄）である。
値は、そのclassを持つ手番の席がそのactionを選び、その後は全席が保存された平均戦略に従うときの期待値である。単位と基準はroot summaryの`profile_ev`と同じである（chip EVはBB、ICMは賞金単位で、hand開始時からの増減）。定義は[Preflop第7節](mw-preflop.jp.md)を参照する。Preflop `summary`のJSONは、値を保存しているかを`action_ev`（bool）で示す。
Preflop `tree`の`stored`はそのnodeに保存strategy blockが1つ以上あることを示す。`summary`の`pot`はroot potのBB値、`iterations`は全passの合計iteration数である。
Preflop inspect JSONの`node`は、`pot`と`remaining_stacks`をBBで持つ。chip単位のfieldは持たない。

Postflopのcombo照会・exportは開始rangeの正weight supportだけを対象とする。support外の照会は空結果またはrange外errorである。
`ev`と`decision`のEV行は、自分または互換な相手の到達weightがゼロのhandを省く。
Postflopの`tree`はaction・chance・terminalを履歴またはlabel pathで照会できる。chance labelはiso併合で代表cardに`*`が付き、実cardの無いrunoutでは`dealN`となる（履歴tokenは`[dealN]`）。
`tree`の`children`（子履歴）・`child_kinds`（子kind）・`actions`は木の子順で対応し、子履歴を同じ`--node`へ渡して辿れる。
`kind`は`action` / `chance` / `terminal`、`street`は行動street / 配牌するstreet / 終了streetである。
`actor`・BB単位の`pot`はactionだけが持ち、他のkindではJSONのnull、CSVでは空セルとなる。terminalの3配列は空、配列のCSVセルは`|`結合である。
`--node all`は保存済みaction nodeだけを木順で出す。chance・terminalは`stored = false`である。
Postflopの未保存Riverの戦略・値は既定ではexportできず（exit 1、`--resolve-rivers`を案内する）、`tree`の照会はできる。
`--resolve-rivers`は照会nodeを含むRiver部分木（River配牌直後のnodeから下）を、`inspect --sol`と同じ方法で1回の読込みにつき部分木ごとに1回だけ再解決する。
行の列と単位は保存値と同じで、EVも保存値と同じsubgame開始基準だが再計算値である。保存済みnodeの行は変わらず、`--node all`は従来どおり保存済みnodeだけを選ぶ。
各席に到達weightが`1e-9`を厳密に超えるhandが少なくとも1つ必要であり、一方でも満たさない線、または正の重みを持つ互換handの組がない線は再解決できずexit 1となる。
互換handの組があっても、数値精度上その合計重みを正と判定できなければ同様に失敗する。
Postflopで解決できない`--node`、または`actions` / `strategy` / `ev` / `decision`へのchance・terminal指定は型付き入力error（exit 2）で拒否する。診断にはselectorの問題、またはaction nodeだけが戦略を持つ旨を示す。
Postflopの`summary`は`.sol`のmetadataだけを読む。他のviewは保存済みの木とindexを1回展開し（木は再構築しない）、照会nodeを含むchunkだけを展開する。
列・単位・未保存値は[Postflop第8節](hu-postflop.jp.md)・[Preflop第7節](mw-preflop.jp.md)を参照する。

## `solvers compare`

```sh
solvers compare <LEFT> <RIGHT> [--cross-game]
```

同じ製品のsolutionの平均profileを比較し、JSONを出す。
Postflopは木の接続・手番・chance branch、保存node集合、seat別comboリスト、utility単位の一致を常に要求する。
通常はboard・`bb_chips`・pot・effective stack、各nodeのaction label（sizeを含む）、実効`[economics]`も一致させる。rangeの重みの違いは許す。
`--cross-game`を指定すると、賞金・rake・卓外のstackなどが異なっても比較できる。
`--cross-game`でも木・combo・単位の一致は外せない。Postflopは最初の不一致を入力errorで示す（exit 2）。
両側で自分と互換な相手の到達weightが正のhandだけを比較する。除外したhand-node数は`excluded_strategy_hands`と`excluded_ev_hands`である。
`mean_strategy_l1` / `max_strategy_l1`は戦略差、`mean_max_ev_delta` / `max_ev_delta`はhand別EV差である。比較可能handのないnodeは平均から外し、全nodeで比較不能なら指標はnullである。
`ev_oop` / `ev_ip` / `nash_conv`は両runのroot値である。EV差はcashでBB、ICMで賞金単位である。
Postflopでは両解のどちらかにprofileがある場合、`profile_conditions`に左右の正規化profile TOML
（無い側はnull）を表示し、異なる場合は`profile_changed: true`を付ける。
Postflopは保存index checksumとconfigから復元したseat別comboリスト・root range・開始streetが全て一致する場合だけ木とindexを共有する。異なれば右indexも通常どおり読込・検証する。共有時も右indexのchecksumを検証し、config hashの一致だけでは共有しない。
Preflop compare JSONのkeyは`basis`、`shared_infosets`、`only_left`、`only_right`、`mean_strategy_l1`、`max_strategy_l1`、`iteration_delta`、`left_stop_status`、`right_stop_status`である。共通の戦略行がないとき、平均と最大のL1差は`null`である。比較条件の不一致は入力error（exit 2）である。
Preflopは通常game fingerprintの一致を要求する。`--cross-game`でもseat mappingとutility単位の一致は必要である。
PreflopではFlop・Turn・Riverの値の出し方が異なる解を比較できない。`--cross-game`を指定しても同じである。

## `solvers evaluate`

```sh
solvers evaluate <RUN|CHECKPOINT.mwckpt|SOLUTION.mwsol> [--eval-boards N] [--seed N]
```

run directoryまたは`.mwckpt`では、保存済みのPostflop平均と3人の値の表を復元し、解き直さずにseat別利得とNashConvを再評価する。`--eval-boards`は評価board数（既定はconfigの`eval_boards`、通常1024）、`--seed`は評価seed（既定0）である。run directoryを渡したときは`solution.mwsol`を読まないので、solutionが読み込めない版でも、configが現行でcheckpointがversion 11なら再評価できる。`.mwsol`を直接指定すると保存済みの最終評価を表示する。この場合は`--eval-boards`と`--seed`を指定すると入力error（exit 2）になる。出力の`seats[].seat`は0始まりのseat indexであり、`position`にposition名を持つ。run directoryとcheckpointの出力は`unit`（`BB`または`prizes`）を持つ。
再評価は、checkpointに埋め込んだconfigの`solver.bunching`で行い、使う表のidentityを照合する。一致しないcheckpointは現行configから解き直す。
ICMの評価では、foldした席の賞金の値をterminalごとに一度求め、その席がどのcardを持っていたかで、残った席の結果を変えない。`bunching = true`では、その値の重みに、foldした席のcardを山から抜く補正と、残った席どうしが同じcardを持たないという条件を入れる。賞金単位のEVとNashConvには近似誤差が残る。

## `solvers derive`

```sh
solvers derive RUN --line LINE --board BOARD [--base PATH] [--out PATH]
```

| 引数・flag | 既定 | 意味 |
|---|---|---|
| `RUN` | 必須 | Preflopのrun directory。`solution.mwsol`を読む |
| `--line LINE` | 必須 | Preflopだけのline。表記は[共通Input第7節](nlh-input-v1.jp.md)と同じ |
| `--board BOARD` | 必須 | Flopの3枚 |
| `--base PATH` | なし | Postflop用の設定。`[tree]`・`[solver]`・`[output]`・`[run]`を使う |
| `--out PATH` | stdout | 生成したInputの出力先。警告と要約はstderrへ出す |

Preflopの解から、line・boardで始まるPostflopのInputを生成する。
`solution.mwsol`に埋め込まれたPreflopの実効config、public tree、Preflopの平均戦略を使う。
`solution.mwsol`が無い、破損している、旧入力を埋め込んでいる場合と、manifestが読めない場合はexit 3である。
manifestの状態がcompleted以外でもsolutionがあれば使い、その状態を警告する。

lineはPreflopの卓で再生する。暗黙のfoldを含む全actionがPreflopのpublic treeに無ければならない。
Preflopの`checkdown`がdecision nodeなしで適用したcheck・foldは、lineの同じaction（暗黙のfoldを含む）と一致する。
sizeは整数chipで完全に一致させ、近似しない。木に無いactionはexit 2で、actorと木にあるactionを示す。
Postflopのactionを含むline、Preflopが閉じないline、3人以上が残るlineはexit 2である。
PreflopはPostflop戦略を提供しないため、生成するspotはFlop開始だけである。boardの検査は共通Inputと同じである。

手に残る2人のrangeは、各席のPreflop開始rangeのcombo weightに、line上でその席が取った各actionの
平均確率（169 class）を掛けたweightである。他の席のactionとfoldした席のcard removalは使わない。
一度も訪問されなかったnode×classはweight 0とし、開始rangeにあって除いたclassを席ごとに警告する。
weightが全て0になった席があればexit 2である。

生成するInputは、Preflopの`[table]`・`[economics]`・`[tree]`、指定した`[spot]`、計算した`[ranges]`、
`[meta] derived_from`（run id、`solution.mwsol`のBLAKE3 hex、line、board）を持つ。
`--base`のfileはschemaが`solvers.nlh/v1`のTOMLで、単独で有効なInputである必要は無い。
その`[tree]`・`[solver]`・`[output]`・`[run]`を使い、`[tree]`が無ければPreflopのtreeを引き継ぐ。
`[solver]`・`[output]`・`[run]`はPreflopから持ち込まず、baseに無ければPostflopの既定値である。
baseの`[meta]`のnameとdescriptionは残す。baseの`[table]`・`[economics]`は、正規化した値がPreflopと一致しなければexit 2である。
baseの`[spot]`・`[ranges]`はderiveの値で置き換え、置き換えたことを警告する。
Preflopのtreeを引き継ぎ、Flop以降に`checkdown`があれば、Postflopでも一致した手番がcheckかfoldだけになることを警告する。
生成物はPostflopとして検証し、`validate --write-effective`と同じ正規化した実効configで書く。
Postflopとして検証できなければ書かずにexit 2である。

## 拒否と終了code

schemaが無いconfig、未知schema、削除済みschemaは`NLH001`（exit 2）で拒否する。
旧入力を埋め込んだ`.sol` / `.mwsol` / `.ckpt` / `.mwckpt`・run directoryは、
resume・inspect（`--sol`を含む）・export・evaluate・compareの読込みでexit 3となる。
診断は`removed config family ...`と削除済みfamily名を示し、
`solvers.nlh/v1`から再solveするよう[共通Input規範](nlh-input-v1.jp.md)を案内する。
`--cross-game`でもこの拒否を外せない。旧configの自動変換は無い。
Preflopは`.mwsol` version 10と`.mwckpt` version 11だけを読む。それより古いversionはexit 3である。`.mwsol` version 2〜9と`.mwckpt` version 11未満は
`.mwsol version {found} is no longer supported; re-solve from the current configuration`または
`checkpoint version {found} is no longer supported; re-solve from the current configuration`
と診断する。`.mwsol` version 0・1は`unsupported .mwsol version {found} (expected 10..=10)`と診断する。どれも現行configから再solveする。旧runのstatus・watch・runs lsは引き続き利用できるが、`resumable`は互換性を保証しない。

未知のflagは`unexpected argument`（exit 2）で拒否する。
`resume --stop-target`の値に必要な単位が無ければ
`NLH003: solver.stop.target: expected a positive plain-decimal target: cash N%pot or Nbb, tournament N%prizes or Nprizes`（exit 2）となる。
旧入力の移行は[共通Input第13節](nlh-input-v1.jp.md#13-正規化診断error)を参照する。

| code | 意味 |
|---|---|
| `0` | 成功。予算到達は品質目標達成を意味しない |
| `1` | I/O等のその他の失敗、使用中run directoryへの書込み・in-place resumeの拒否 |
| `2` | 入力・CLI・tree・lineのerror（NLH001〜NLH005）、別の製品や入力形式専用のflag、Postflop exportの不正node selector・非actionへの戦略/値照会 |
| `3` | 成果物の破損・非互換・削除済みconfig family、checkpointと参照表の不一致 |
| `75` | memory・node等の資源上限 |
| `130` | solve/resumeの協調停止 |

型付き入力errorは診断に利用者由来の`resource limit`等を含んでもexit 2であり、資源上限はerror型でexit 75へ分類する。
PostflopのOOP/IP互換comboの重みが計算精度上0以下になる場合も木構築時の入力error（exit 2）である。
profileのselector解決errorと`freeze_upstream`のSHA-256不一致は入力error（exit 2）である。
基準solution自体が破損・非互換なら通常の成果物error（exit 3）である。
Postflop exportのnode selector入力errorは履歴・label pathを解決できない場合と、`actions` / `strategy` / `ev` / `decision`へ非action nodeを指定した場合を含む。selector文字列に資源・成果物errorの語があってもexit 2であり、I/O等のexport失敗（exit 1）や破損・非互換（exit 3）と区別する。

Ctrl-C / SIGINT（WindowsではCtrl-Breakも対応）の1回目では、区切りで学習を止める。
Postflopのautoは25 iteration以下のsub-batch境界、整数は指定間隔の境界で止める。
Preflopは反復の終わり、または3人の値の表を更新する地点の間で止め、最後の評価を行う。
すでに評価中なら、その評価を最後まで行って使う。評価を`run.json`に保存する。`final_checkpoint = true`なら評価前にcheckpointを保存し、評価後にも評価結果を保存する。
最終passなら解も保存する。`output.action_ev = true`なら解にaction別の値も入る。第一passでは解を保存しない。
`cancelled`の終了番号は130である。より優先する停止理由に該当すれば、その理由で終了する。
2回目は即時終了する。Preflopで最初の中断を受けて始めた評価中なら、その評価結果はまだ保存されていない。`final_checkpoint = true`なら評価前のcheckpointが残る。
watchの停止はsolveを停止しない。

## `solversd`

```sh
solversd [--runs DIR] [--bind ADDR] [--tls-cert PEM] [--tls-key PEM]
         [--solver PATH] [--cache-dir DIR] [--max-concurrent N] [--token TOKEN] [--ui DIR] [--open]
```

| flag | 既定 | 意味 |
|---|---|---|
| `--runs DIR` | `runs` | run root。daemonの永続状態 |
| `--bind ADDR` | `127.0.0.1:38127` | 非loopbackはTLS必須 |
| `--tls-cert PEM` / `--tls-key PEM` | 無し | 証明書と秘密鍵。両方を指定 |
| `--solver PATH` | 隣のsolvers、次にPATH | 子プロセスbinary |
| `--cache-dir DIR` | 無し | 各runへ渡すmachine cache |
| `--max-concurrent N` | `1` | 同時job数 |
| `--token TOKEN` | 環境変数、次に生成値 | bearer token。起動時に表示 |
| `--ui DIR` | executableの隣の`ui/`（`index.html`がある場合） | build済みSPAの静的asset directory。明示指定が優先。API以外のGET/HEADは認証不要 |
| `--open` | 無効 | listenと`gui:`行の表示後、token付きURLを既定browserで開く。UIが無ければ起動error（exit 2）。browser起動失敗はstderrの警告のみ |
| `-h` / `--help`、`-V` / `--version` | — | help / version |

`/v1`と`/v1/`配下はbearer tokenを要求する。`--ui`省略時の探索基準はcurrent working directoryではなく
`solversd`自身のdirectoryである。隣に`ui/index.html`が無ければAPI専用となり、全requestにtokenを要求する。
UI directoryは信頼できる配布物を使用し、信頼できない利用者に書き込みを許可しない。
パスの包含検査とfile openは別操作である。JSON本文は最大64 MiBで超過時はHTTP 413
`payload-too-large`、認証前を含む同時処理64件の上限時はHTTP 503 `server-busy`を返す。

run IDは1つのpath要素としてpercent-encodeする。サーバーは一度だけ復号し、`+`を空白には変換しない。パス区切りは使用できない。キュー待ちのrunも検証時の`gameKind`と`configHash`を持つ。投入時の資源見積りは`display.resources`に保存する。

| method | path | 内容 |
|---|---|---|
| `GET` | `/v1` | protocol/CLI versionと同時実行数 |
| `POST` | `/v1/validate` | configTomlをCLIで検証・正規化。`configHash`は自動選択の解決後に実行するconfigのhash |
| `POST` | `/v1/line` | 卓とline prefixをCLIでreplayし、次の合法手を返す |
| `POST` | `/v1/tree` | Postflop configのpublic treeをsolveせず構築し、指定nodeの行を返す |
| `GET` / `POST` | `/v1/runs` | 一覧 / configTomlからjob投入。RunSummaryは最後のraw進捗行`lastProgress`を含む |
| `GET` | `/v1/runs/{id}` | state・進捗summary。`progress`・`elapsedSecs`と製品固有の`lastProgress` |
| `POST` | `/v1/runs/{id}/relock` | 停止済みPostflop solutionのprofileを変更し新runを投入 |
| `GET` | `/v1/runs/{id}/events?from=OFFSET` | event page。nextOffset・terminal付き |
| `GET` | `/v1/runs/{id}/progress?from=OFFSET` | 完全な行の配列`rows`、次のbyte位置`nextOffset`、終端状態`terminal`を返す |
| `GET` | `/v1/runs/{id}/inspect/{view}?node=SELECTOR&actor=SEAT` | Preflopの保存解を照会。viewは`node`・`summary`・`strategy`・`range`・`ev`。summaryはnode指定不可、actorはnodeとstrategyのみ。再評価はしない |
| `GET` | `/v1/runs/{id}/artifacts` | 契約上のartifact一覧 |
| `GET` | `/v1/runs/{id}/artifacts/{name}` | artifact本体 |
| `GET` | `/v1/runs/{id}/solution/{view}?format=csv&node=SELECTOR&restOfStreet=true&resolve=rivers` | Postflopの`.sol` / Preflopの`.mwsol`をCLI exportで照会。`node`は繰り返し可。`decision`は両製品でJSON専用。`restOfStreet`・`resolve=rivers`はPostflop専用。`lock` viewはHTTPでは提供しない |
| `POST` | `/v1/runs/{id}/cancel` | queue中は保存して取り消し、実行中は協調停止（Unix: SIGINT、Windows: Ctrl-Break）。保存・送信に失敗すると`internal` |
| `POST` | `/v1/runs/{id}/resume` | 再開 |
| `GET` / `HEAD` | `/`とAPI以外のpath | UIが明示指定または自動検出されたとき、tokenなしで静的asset / SPA fallback |

`relock`のJSONは`profileToml`（profile配列のTOML fragment、必須）と
`replace`、`clearProfile`、`freezeUpstream`（boolean、省略時false）を受け取り、
`{runId, state}`を返す。元runは完了または停止済みで`solution.sol`が必要。
`freezeUpstream`はその元solutionだけを参照し、任意のhost pathは受け付けない。
新runの一覧・詳細には元IDが`relockedFrom`として現れる。未知runは404、
条件を満たさないrunは409、不正profileは400である。
元runが[1.0.0で外したkey](nlh-input-v1.jp.md#100で外したkey)を既定と違う値で使っていた場合は、新しい入力として扱うため`NLH002`になる。CLIの`solvers relock`ではそのまま解き直せる。

`lastProgress`は最後の`progress.jsonl`行であり、無ければ省略する。Postflopでは
`iteration`・`elapsed_secs`・`expl_p0`・`expl_p1`・`nash_conv`を保持するため、
一覧から追加のartifact取得なしで`nash_conv / 2`（Exploitability）を表示できる。
Preflopの`progress.jsonl`は`iteration`（全passの合計）・`elapsed_secs`・`phase`（pass）・`phase_iteration`（pass内のiteration）と評価値を記録する。
`run.json`は`iterations`と`wallSecs`を使う。旧runの記録値は書き換えない。

`POST /v1/line`のbodyは`{"configToml":"...","moves":["r3","c"]}`。
`configToml`は必須string、`moves`は任意string[]であり、省略/nullならconfigの
`spot.line`を厳密にreplay、`[]`なら空prefixである。daemonは一時fileへ本文を書き、
`solvers line CONFIG --format json`へ委譲する。moves指定時はcommaで連結して
`--moves`へ渡す。成功はHTTP 200で上記cursor JSONをwrapperなしで返す。
CLIの拒否はHTTP 400 `invalid-config`でstderrを`message`に保持する。
認証は他の`/v1`と同じbearer tokenであり、未認証は401、起動/I/O/JSON出力の失敗は
`internal`。runは作らず、卓以外の設定やfile参照は読まない。

`POST /v1/tree`のbodyは`{"configToml":"...","nodes":["root"],"restOfStreet":false}`。
`configToml`は必須string、`nodes`は任意string[]で、省略または`[]`ならrootだけを返す。
`restOfStreet`は任意boolean（既定false）で、trueなら`--rest-of-street`と同じく各選択のstreetの残りのaction nodeを続ける。
daemonは一時fileへ本文を書き、`solvers tree CONFIG --format json`へ委譲する。
`nodes`は指定順で繰り返しの`--node`に渡す。成功はHTTP 200で上記tree行のJSON配列をwrapperなしで返す。
不正config・Preflop・未知nodeはHTTP 400 `invalid-config`でCLIのstderrを`message`に保持する。
認証は他の`/v1`と同じbearer token、未認証は401、起動/I/O/JSON出力の失敗は`internal`である。
外部sourceを使うconfigは、先に`validate --write-effective`でinline化してから送る。

queue中のcancelは`canceled`をmanifestへ保存し、再起動後も再投入しない。新規runの開始前にはcheckpointが無いが、待機中resumeのcancelでは元のcheckpointが残る。実行中のcancelはCLIの1回目のCtrl-C / SIGINTと同じ境界停止であり、checkpointの存在により再開可能かが決まる。
Windowsのdaemonは子を別process groupで起動し、そのgroupへCtrl-Breakを送る。consoleを持たないdaemonでは
送信できないため、成功を装わず`internal`を返す。daemonのconsoleへのCtrl-Cは子のsolveへ届かない。
daemonは要求がなくても待機jobを順番に開始し、待機中のsolveとresumeの順序を再起動後も復元する。以前のdaemonが起動して生存しているprocessも同時実行数に含み、cancelできる。起動前に失敗したrunはfailureを記録して`failed`になる。

daemonは計算せず、CLIへ委譲する。入力は同じ`solvers.nlh/v1`である。
外部tree sourceなどのfile参照は`ConfigNotSelfContained`で拒否するため、
`validate --write-effective`でinline化してからconfigTomlを送る。
solution viewは`solution.sol`を優先し、無ければ`solution.mwsol`を使う。どちらも無ければ
`unavailable`。既定はJSON、`format=csv`でCSV。`node`はpercent decoding（`+`はspace）
して指定順にCLIの`--node`へ渡し、省略時はCLIの既定と同じである。`restOfStreet=true`は`--rest-of-street`を付ける（`false`は省略と同じ）。
Postflopの`actions`、`strategy`、`ev`、`decision`は`resolve=rivers`で未保存Riverを再解決する。
queryの適用範囲は[`export`](#solvers-export)のflagと同じである。Preflopの`strategy`、`range`、`ev`の手の列は`class`である。
再解決は1 requestごとのCLI processで行い、request間でcacheしない。`actions`・`strategy`・`ev`を同じnodeで要るclientは
`decision`の1 requestにまとめ、River部分木の複数nodeが要るなら入口nodeに`restOfStreet=true`を付けると再解決が1回で済む。
Preflopへの`restOfStreet=true`・`resolve`指定、`rivers`以外の`resolve`値、`true` / `false`以外の`restOfStreet`値、
不正なquery encoding、CLIの入力error（exit 2）はHTTP 400
`invalid-request`となり、CLI errorではstderrをmessageに載せる。その他のexport失敗（`resolve=rivers`無しの未保存River照会、
再解決できない線を含む）は`internal`。追加契約のためprotocol versionは`1`のまま。

UI配信時は`/`は`index.html`、存在しない拡張子なしpathは`index.html`へfallback、
存在しない拡張子ありpathは404となる。`index.html`は`Cache-Control: no-cache`。
HTML・JS/MJS・CSS・SVG・PNG・ICO・JSON/MAP・WOFF2・TXTのContent-Typeを設定する。
復号後の`..`・absolute・backslash・drive componentと、canonical pathがDIR外へ出る参照は拒否する。
UI配信時は起動時の`token:`行の後に`gui: {scheme}://{host}:{port}/#token={token}`を表示する。
unspecified bindのhostはIPv4なら`127.0.0.1`、IPv6なら`[::1]`として表示する。
`--open`はこのURLをshellを介さず既定browserへ渡す（Windows: `rundll32 url.dll,FileProtocolHandler`、
macOS: `open`、その他: `xdg-open`）。起動待ちはHTTP request処理を妨げない。
HTTP契約とviewer境界は[app-architecture.md](app-architecture.md)を参照する。

## 同期

flag・既定・値・exit code・endpointを変えるときは、規範・help・本書・利用ガイドを同時に更新する。
`crates/cli/src/config_new.rs`は公開トークンの存在を検査する。意味の一致は契約testで確認する。
