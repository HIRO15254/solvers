# `solvers.nlh/v1` 共通Input形式 規範仕様

本書は`solvers.nlh/v1`の入力規範である。製品の範囲は[製品定義](products.jp.md)、
計算と成果物は[P1](hu-postflop.jp.md)・[P2](mw-preflop.jp.md)、コマンドとflagは
[CLI reference](cli-reference.jp.md)を参照する。利用者の決定は付録A、実装時に定めて利用者が確認した細則は付録Bに置く。

## 1. 原則

- 1つのschemaで、P1（NLH HU Postflop）とP2（NLH Multiway Preflop）の両方の入力を書く。
- ゲームの記述（`[table]` `[economics]` `[spot]` `[ranges]` `[tree]`）は製品によらず同じ意味を持つ。
  計算の設定（`[solver]` `[output]`）は製品ごと、`[run]`は共通の運用設定。
- **製品はspotから決まる**（第3節）。利用者は製品名を書かない。`validate`が決定した製品を表示する。
- **額は単位付きの値で書く。** 1つの量に1つのkeyを使い、数値と接尾辞なしの額はBB、`Nbb`はBB、`Nc`は整数chipである。
  内部の整数1単位は1 chipで、`table.bb_chips`が1 BBあたりのchip数を定める。BBの額は`table.chip_rounding`で整数chipへ丸める（第5節）。
  tree scriptのsize literalも同じ規則で、pot比は`N%`と書く（第9節）。
  P1とP2の木はrootを含む各経路を最大512 nodeとする。超過する設定は入力errorとなる。
- **strict。** 未知key、決定した製品に適用されないkey、旧形式のkeyはerrorとし、黙って無視・近似しない。
  丸めで額が変わった場合はwarningで示す。
- **lineの行動とboardの表記は厳密**（第7節）。lineの額にはBBとchipのどちらも使え、
  実効configではchipで書く。string enum、position名、line、boardは大小文字を区別する。
- **正規化は冪等。** 既定値をすべて明示し、script本文をinline化した実効configを`run.toml`へ保存する。
  実効configを再び正規化すると同じbytesになる。
- **自己完結。** tree scriptは正規化で本文へ置き換える。例外として`profile.freeze_upstream`は
  外部solutionの絶対pathとSHA-256を記録し、利用者configの再読込・solve時にfileとhashの一致を要求する。
  成果物に埋め込まれたconfigの読込時には基準fileを開き直さない。
- config内の相対pathはconfig fileのdirectory基準。環境変数、`~`、include/extendsは展開しない。

## 2. 全体構造

```toml
schema = "solvers.nlh/v1"   # 必須

[meta]       # 任意。名前・説明・出所。計算には影響しない
[table]      # 必須。人数・stack・blind/ante・straddle
[economics]  # 任意。既定はcash・rakeなし
[spot]       # 任意。既定はPreflop root
[ranges]     # P2では任意（既定random）。P1では手に残る2人が必須
[tree]       # 任意。既定はbet/raiseの無い木
[solver]     # 任意。決定した製品のkeyだけを書ける
[run]        # 任意。共通の運用設定
[output]     # 任意。決定した製品のkeyだけを書ける
[profile]    # 任意。P1専用のlock・incentive・頻度目標
```

## `[profile]`（P1のみ）

P2に指定すると製品不一致の`NLH002`となる。省略時は制約も加点もない。

次は`x`の判断nodeに`check`と`bet 3.3`がある木での例である。

```toml
[[profile.lock]]
node = "x"
hands = "AA,KK,AKs"
strategy = { check = 0.5, "bet 3.3" = 0.5 }
confidence = 1.0
```

- `node`は`solvers tree --node`と同じhistoryまたはlabel path。`root`と空文字列はrootを選ぶ。
  historyの`[?]`、label pathの`?`は全runoutに一致するwildcard。
  `action`は空にできず、`solvers tree`に表示されるlabelを使う。
  node・labelの額は表示表記（第5節）のほか、BBとchipのどちらでも書け、第5節の方式で丸めた額で照合する。
  historyは4096 bytes以下、chip接尾辞とcallを区別できない`r...c`は16個以下とする。超過は`NLH003`。
- `hands`は第8節のrange文字列で、明示weightはすべて1でなければならない。
  `category`は[hand category](hu-postflop.jp.md#hand-category)の式で、`hands`と排他。
  両方省略するとそのnodeのactorの全handが対象。
- lockは`strategy`（actionから確率へのmap）または`combos`（2枚の異なるcardから
  action確率mapへのmap）のどちらかを必須とする。`combos`は`hands`・`category`と排他。
  確率は有限の0..1。列挙した確率の和は1以下とし、絶対許容誤差は1e-6とする。
  判定では各確率をf32に変換し、解決後のnodeのaction順にf32で加算する。和の上限はf32の`1.000001`。
  `confidence`は既定1、範囲は(0,1]。1未満なら全actionを指定し、和と1のf32差の絶対値がf32の`1e-6`以下でなければならない。
  `confidence = 1`で全actionを固定する場合、和はf32の`1 - 1e-6`以上でなければならない。
  部分指定の残りは自由に最適化する。和がこの下限未満なら未指定の自由actionが必要。
- incentiveは`action`と、pot比の`pot`またはBB単位の`bb`のどちらか一方を必須とする。
  額は有限で、負の加点も指定できる。frequencyは`action`と0..1の`target`が必須。
  frequencyの対象頻度はrunoutごとに数える。
  lockとfrequencyが同一nodeの同一handに重複するとerror。
  加点はBB額で、pot比と頻度目標の加点はnodeのpotで換算するため、賞金単位を使う`tournament_icm`との併用は`NLH003`（`profile`、exit 2）で拒否する。
  `output.solution_streets = "no-rivers"`でもRiverのprofileと固定祖先は遅延River再solveで適用される。frequencyは元runの最終λを固定して再利用する。
- `freeze_upstream.solution`は基準`.sol`のpath。相対pathはconfig基準。
  正規化は基準fileのSHA-256を小文字の`sha256`として記録し、利用者configの再読込時に照合する。
  指定するhashは大文字も受け付け、小文字に正規化する。成果物に埋め込まれたconfigの読込時には再照合しない。
  木への解決、上流固定、lock・incentive・頻度目標の計算上の意味は[P1規範](hu-postflop.jp.md)に従う。
  頻度目標があっても上流固定の部分木solveを使える。部分木modeは反復stateをcompactに保持し、外側の戦略は基準解から用いる。
  suit非対称のselectorでiso groupingが基準解より細かくなる場合も、対応する基準戦略をsuit置換して利用する。
  基準解のgroupingがprofile側より細かく、代表を対応付けられない場合は拒否する。
- `freeze_upstream.line`（bool、既定false）は線の解き直しを選ぶ（決定NL8）。
  trueのとき、profileの全entryは、対象nodeのboard上で有効な全handに同じ1つのactionを確率1、
  `confidence = 1`で与えるlockでなければならない。そのactionの先はaction nodeでなければならず、
  あるentryの対象nodeが別のentryの対象nodeの下にあってはならない。
  incentive・frequency、handを絞ったlock、複数actionに確率を置くlock、soft lock、entryの無いprofile、
  actionの先がterminalまたはchanceのlockは`NLH003`。
  停止条件、反復する範囲、結果の意味は[P1規範](hu-postflop.jp.md)に従う。
  正規化は`line = true`のときだけこのkeyを出力する。省略と`line = false`は同じ実効configになり、
  このkeyを使わないconfigの実効config・hashは変わらない。

## 3. 製品の決定

| `[spot]` | 製品・扱い |
|---|---|
| `board`なし、`line`なし（空文字列を含む） | **P2**（Preflop rootから解く） |
| `board`あり、`line`でPreflopが閉じて2人が残る | **P1**（`board`の枚数でFlop/Turn/River開始） |
| `board`なし、`line`あり | v1では`NLH005`（Preflop途中からの開始は未対応） |
| `board`あり、3人以上が残る | `NLH005`（Multiway Postflopは対象外） |
| 残る判断がない（terminal、またはP1で行動可能なplayerが2人未満） | `NLH005` |

`line`が空で`board`だけがある場合は、Preflopが閉じていないため枚数の不一致として`NLH004`である。

## 4. `[meta]`

```toml
[meta]
name = "6max NL50 BTN vs BB SRP Ks7h2d"   # 任意
description = "..."                       # 任意
derived_from = { run_id = "...", solution_hash = "...", line = "...", board = "..." }  # deriveが書く
```

計算にも、resume・deriveの互換性判定にも使わない。`run.toml`と成果物の実効configにそのまま残す。

## 5. `[table]`

```toml
[table]
players = 6          # 必須。2..9
bb_chips = 1000      # 既定1000。1 BBあたりのchip数（1..1000000）
stack = 100          # 必須（stacksで全positionを指定する場合は省略可）。正
sb = 0.5             # 既定0.5 BB。0 < sb <= 1 BB
ante = 0             # 既定0。全員が払うante
bb_ante = 0          # 既定0。BBだけが払うdead ante。anteとの同時指定（ともに正）はerror
straddles = []       # 既定[]。live straddleの額（下記「straddle」）
chip_rounding = "nearest"  # 既定。down | nearest | up。BBの額と計算したsizeを整数chipへ丸める

[table.stacks]       # 任意。positionごとの開始stack
CO = 80
BTN = "95000c"
```

額のkeyの値は下記「chip単位」の額の値である。

position名と行動順は人数で決まる（BTNを基準に時計回り）。表のPreflopの行動順はstraddleが無い場合。

| players | position（Preflopの行動順） | Postflopの行動順 |
|---:|---|---|
| 2 | BTN（SBを兼ねる）, BB | BB, BTN |
| 3 | BTN, SB, BB | SB, BB, BTN |
| 4 | CO, BTN, SB, BB | SB, BB, CO, BTN |
| 5 | HJ, CO, BTN, SB, BB | SB, BB, HJ, CO, BTN |
| 6 | UTG, HJ, CO, BTN, SB, BB | SB, BB, UTG, HJ, CO, BTN |
| 7 | UTG, LJ, HJ, CO, BTN, SB, BB | SB, BB, UTG, …, BTN |
| 8 | UTG, UTG1, LJ, HJ, CO, BTN, SB, BB | 同様 |
| 9 | UTG, UTG1, UTG2, LJ, HJ, CO, BTN, SB, BB | 同様 |

- forced betはante、BB ante、blind、straddleの順に払う。ante・blindはstackが足りなければその途中でall-inになる。
- 最小のbetとmin-raiseの基準はBB（=1）。straddleがある場合のPreflopは次項に従う。
- seatごとのblind・anteの上書きはv1に含めない（付録A）。

### straddle

- `straddles`の1番目は、Preflopで最初に行動する席（上表の先頭。3人卓ではBTN）が置くstraddle、
  2番目以降はその次の席から時計回りに続くre-straddle。額は各席の到達額。
- 各額は直前の強制bet（BB、または直前のstraddle）の2倍以上である。置ける数は`players − 2`まで
  （SB・BBの席には置けない）。`players = 2`では書けない。straddlerはanteとstraddleを払った後にstackが
  残らなければならない。いずれも違反は`NLH003`。
- すべてlive straddleとする。Preflopの行動は最後のstraddlerの次の席から始まり、最後のstraddlerが最後に
  行動する（raiseが無ければcheckかraiseを選べる）。それ以外の席の相対順とPostflopの行動順は変わらない。
- Preflopでは最後のstraddleをBBとして扱う。最小raiseの幅、size literal `3x`の基準額、limpの額は最後の
  straddle額。straddleは`aggressions`・`raises`に数えない。Postflopの最小betはtableのBB（=1）のまま。
- 例: 6maxで`straddles = [2, 4]`ならUTGが2 BB、HJが4 BBを置き、Preflopの行動順はCO, BTN, SB, BB, UTG, HJ。
  最小raiseは8 BBへのraise。line `BTN r10, HJ c`はCO・SB・BB・UTGがfoldし、HJがBTNの10 BBにcallした進行で、
  開始potは23.5 BB。
- 6maxのBTN straddleのように、Preflopで最初に行動する席以外から始まるstraddleはv1に含めない（付録A）。

### chip単位

`bb_chips`は1 BBを構成する整数chip数であり、内部の整数1単位は1 chipである。
例えば$1 chipを使う1-3 gameは`bb_chips = 3`、`sb = "1c"`と書く（1 chipは1/3 BB）。
`bb_chips`は1以上1000000以下、既定1000である。

額のkey（`table`の`stack`・`[table.stacks]`の各値・`sb`・`ante`・`bb_ante`・`straddles`の各要素、
`economics`の`outside_field`の各要素、`economics.rake`の`cap`・`rounding_unit`）は、次の額の値を受ける。

| 値 | 意味 |
|---|---|
| TOMLの数値（`100`、`2.5`） | BB |
| 文字列`"N"`、`"Nbb"`（`"2.5"`、`"2.5bb"`） | BB。Nは符号・指数表記無しの10進数 |
| 文字列`"Nc"`（`"250c"`） | 整数N chip。Nは符号・先頭0無しの10進整数 |

配列の要素ごとに書き方を混ぜてもよい。数値でも上記の文字列でもない値は`NLH002`、解析できない文字列は`NLH003`である。
旧版の`stack_bb`・`stack_chips`のような単位付きkey（`*_bb`と`*_chips`の計18 key）は`NLH002`とし、
新しいkey名と、tree scriptのsize literalの接尾辞なしがBBになったこと（pot比は`N%`、第9節）を示す。

BBの額は`bb_chips`を掛け、`chip_rounding`で整数chipへ丸める。
`down`は切捨て、`nearest`は最近接（ちょうど中間なら上）、`up`は切上げである。
丸めで額が変わる場合は、keyの位置、書いたBB値、丸め後のchip数と丸め方式をwarningに示す。
省略した既定SBの0.5 BBも同じく丸め、変わる場合は警告する。例えば`bb_chips = 3`の既定SBは`nearest`なら2 chipとなる。
正確に1 chipにしたい場合は`sb = "1c"`とする。`Nc`は正確に扱い、丸めない。
正値・範囲やlineの合法性などは丸め後の額で検査する。
size literalの計算額も同じ方式で丸め、最小full raiseへの引上げとstack capは丸めの後に適用する。
sizeの百分率は保持された比率へ戻る10進百分率を復元し、他のsize係数とrake率は保持された値を往復できる最短の10進数として、整数演算で積と丸めを求める。例えば5250 chipのpotの`35%`は`nearest`で1838 chip、5500 chipのpotに率`0.07`を掛けたrakeは`up`でも385 chipである。

実効configはkeyとlineの額をすべて`"Nc"`・`Nc`で書く（第13節）。そのため実効configの再読込でkeyとlineの丸めのwarningは出ない。
tree scriptは書いたまま残すため、丸めで変わるscriptのBB sizeのwarningは再読込でも出る。

人が見る出力（`validate`の表示、node historyとaction label、`solvers tree`・export・GUIの表示）は、
次の**表示表記**で額を書く。`bb_chips`の素因数が2と5だけの卓では接尾辞なしの最短のBB10進数（`2.5`）、
それ以外の卓では`Nc`（`8c`）である。どちらの卓でも額は正確に表される。

showdownの各potは勝者へ等分し、余ったchipを決まった順の勝者へ1枚ずつ配る。
fold席の拠出額などで会計上の層が分かれていても、勝者資格のある席が同じ層はrake控除後に合算してから等分する。
P1はOOP、IPの順なので奇数chipはOOPが受け取り、P2はbuttonの次の席から時計回りの勝者順に配る。
potの合計は保存する。rakeは別の丸め方式と整数chipの単位を使う（第6節）。

## 6. `[economics]`

### cash

```toml
[economics]
kind = "cash"              # 既定

[economics.rake]           # 任意。無ければrakeなし
rate = 0.05                # 必須。0..1
cap = 4                    # 任意。既定は上限なし。非負の額
when = "flop_dealt"        # 既定"flop_dealt"（no flop no drop）
allocation = "main-first"  # 既定。main-first | proportional
rounding = "down"          # 既定。down | nearest | up
rounding_unit = "1c"       # 既定1 chip。正の額
```

`cap`と`rounding_unit`は第5節の額の値で、BBなら`table.chip_rounding`で整数chipへ丸める。`rounding_unit`は丸め後に1 chip以上でなければならない。
rakeはuncalled wagerを返却した後の全potの合計に率を掛け、指定の単位へ丸め、capで制限する。
capは単位の倍数でなくてよく、capに達したrakeはcapの額である。丸めた額がpotを超えるときはpotの額とする。
`down`は切捨て、`nearest`は最も近い倍数（ちょうど中間なら上）、`up`は切上げである。
`main-first`はmain potから順にrakeを引く。`proportional`は各potのgrossに比例して配分し、
整数の余りも配って合計rakeを保存する。2人だけの単一potでは配分による差は無い。

#### rakeの`when`

```text
expr = or
or = and *( "||" and )
and = unary *( "&&" unary )
unary = "!" unary | "(" expr ")" | fact
fact = "true" | "false" | bool_fact | count_fact comparison digits
comparison = "<" | "<=" | "==" | "!=" | ">=" | ">"
```

`bool_fact`は次の3つ、`count_fact`は次の2つである。空白は省略できる。
比較の右辺は非負の10進整数（i64内）に限る。変数間比較、文字列、`in`、演算は無い。
優先順位は括弧、`!`、`&&`、`||`の順である。

| fact | 意味 |
|---|---|
| `flop_dealt` | Flopが配られたhand |
| `showdown` | showdownで終わったhand |
| `won_without_showdown` | `!showdown` |
| `players_dealt` | hand開始時の卓の人数 |
| `players_saw_flop` | Flopに入った時点でfoldしていなかった人数。その後のfoldでは減らない。Flop前に終了すれば0 |

P1では`flop_dealt = true`、`players_dealt = table.players`、`players_saw_flop = 2`である。
`showdown`と`won_without_showdown`はterminalごとに判定する。これらはtree条件変数ではない。

### tournament

```toml
[economics]
kind = "tournament"
payouts = [1000, 600, 400]   # 必須。順位順に非増加、非負、有限
outside_field = [18, 26]     # 既定[]。この卓にいない残存playerのstack（第5節の額の値）
```

- 効用は卓の**全員**（そのhandでfoldした人を含む）とoutside fieldの最終stackから計算するICM equity。最大10,000人。
  卓＋fieldが15人以下は部分集合DPによるexact ICMである。
  16人以上はDE-ICM（[arXiv:2610.06028](https://arxiv.org/abs/2610.06028)）を固定outside field向けに適応した
  決定的な二重指数型求積であり、乱数を使わない。stackの総和で正規化した格子を1つ使い、
  1 chipのstackまでを窓に含める。exact ICMとの相対差は試験で1e-12以内である。
  極めて大きな賞金は中間計算のoverflowを避けるため2の冪で縮小し、計算後に元の単位へ戻す。
  そのhandで0になった席は残存者より下位で、開始stackが大きい順に上位とする。同じ開始stackならその順位の賞金を等分する。
- `payouts`の省略順位には0を補う。卓＋fieldの人数を超える項目は`NLH003`である。
  補完後の全順位が同額なら`NLH003`である。賞金のある順位だけが同額のチケット型サテライトは書ける。
- outside fieldのstackは丸め後に正でなければならない。
- 旧版のMonte Carlo指定`samples`・`seed`は廃止した。指定すると未知keyの`NLH002`である。
- `economics.rake`はcash専用である。tournamentに指定すると`NLH002`になる。
- `economics.payouts`と`economics.outside_field`はtournament専用である。cashに指定すると`NLH002`になる。

## 7. `[spot]`

```toml
[spot]
line = "BTN r2.5, BB c"   # 既定""（Preflop root）
board = "Ks 7h 2d"        # P1で必須。P2では書けない
```

### line文法

lineはforced bet（ante・blind・straddle）投入後からspot開始までの行動列で、次の文法を受け付ける。
空文字列はPreflop root。

```text
line   = street *( " / " street )
street = action *( ", " action )
action = position " " move
move   = "x" | "c" | "b" amount | "r" amount | "a"
```

| 動作 | 意味 | 使う場面 |
|---|---|---|
| `x` | check | call額が0のとき |
| `c` | call | call額が正のとき。stackが足りないall-in callも`c` |
| `b<額>` | bet | Postflopで、そのstreetにまだ賭けが無いとき |
| `r<額>` | raise | 賭けに直面しているとき。Preflopの最初のraise（open）も`r` |
| `a` | all-in | stack全額でのbetまたはraise（min-raiseに届かないall-inを含む） |

- 額はそのstreetでのactorの到達額（raise-to）で、接尾辞なしか`bb`付きのBB（`r2.5`、`r2.5bb`）、
  または`c`付きの整数chip（`r2500c`）で書く。BBの額は第5節の方式で丸め、丸めで変わればwarningを出す。`Nc`は正確に扱う。
  数値は最短表記とする（`2.5`、`3`、`10c`。`2.50`、`3.0`、`03`、`03c`、`+3`は不可）。
  `spot.line`と`solvers line --moves`のどちらでも書き方を混在できる。例えば`bb_chips = 1000`では
  `r2.5`・`r2.5bb`・`r2500c`、`bb_chips = 3`では`r1`と`r3c`が同額である。
  実効configの`spot.line`は額をすべて`Nc`で書く（`BTN r2500c, BB c`）。
  不正な表記や丸め後に違法な額は`NLH004`。tree scriptのsize literalは第9節に従う。
- positionは`[table]`の人数で決まる名前（大文字）で、常に書く。positionの無い形式（GTO Wizardの
  `F-F-F-R2.5-F-C`）、単語形（`raise 2.5`）、大文字の動作記号、`;`区切り、余分な空白は受けない。
- 額の単位を除き、1つの行動の書き方は1通り。stack全額になるbet/raiseを`b`/`r`で書く、call額以下のall-inを`a`で書く、
  Preflopで`b`を書く、といった別表記は`NLH004`とし、正しい表記をerrorに示す。
- **foldは書かない。** `f`を書くと`NLH004`。Preflopでは、名指したactorより前に行動すべきplayerはfoldした
  とみなす。Preflopの終わり（最初の` / `、無ければlineの終わり）でまだ行動すべきplayerが残っていれば、
  そのplayerもfoldしたとみなす。Postflopのfoldは手を終わらせるためlineに現れず、暗黙のfoldも無い。
- 暗黙のfoldは賭けに直面している（call額が正の）playerにだけ起こる。call額が0のplayer（limpされたBB、
  raiseの無い最後のstraddler）は行動を書く（`SB c, BB x`）。書かなければ`NLH004`。
- streetの区切り` / `は、streetが閉じた位置に必ず書き、それ以外の位置とlineの終わりには書けない
  （次のstreetはboardの枚数が示す）。Postflopのstreetがlineの終わりで閉じていなければ`NLH004`。
- 行動と額は、tableのforced bet・straddleとNLHの規則（min-raise、stack上限）で合法でなければ`NLH004`。
  lineは`[tree]`のmenuとは照合しない（spot開始前の経緯であり、solveする木ではないため）。
- 例: 6maxの`BTN r2.5, BB c`はUTG・HJ・CO・SBがfoldした進行で、開始potは5.5 BB、残stackは両者97.5 BB。
  `UTG r2.5, BTN c`＋Flop boardではSBとBBがfoldしたとみなし、UTG対BTNのspotになる。
  Turn開始は`BTN r2.5, BB c / BB x, BTN b1.8, BB c`のように書く。
- `validate`は暗黙のfoldを含む全行動を表示し、lineの額は表示表記（第5節）を使う。

### board

- `Ks 7h 2d`の形で書く。rankは大文字（`A K Q J T 9 8 7 6 5 4 3 2`）、suitは小文字（`s h d c`）、
  cardの間は空白1つ。解析できない表記や重複cardは`NLH003`。
- 3〜5枚。lineで閉じたstreetの次の枚数と一致しなければ`NLH004`（Preflopまで→3、Flopまで→4、Turnまで→5）。
- spotはstreetの開始から始まる。street途中からの開始はv1に含めない。

### 導出する開始状態

pot（全員のante・blind・拠出とfoldしたplayerのdead moneyを含む）、各playerの残stack、手に残るplayer、
P1のOOP/IP、直前のaggressor、Preflop由来の条件変数（第9節）。`solvers validate`がこれらを表示する。

P1の木は2人の残stackの小さい方を両者のstackとして組む。`a`はこのeffective stackまでである。
`N%stack`と`N%effective`は同じ値になる。payoffとICMは実際のstackを用いる。
P1のEVはspot開始時点を基準にし、cashはBB、ICMは賞金単位で報告する。
chip EVの和は開始pot − 期待rakeである。ICMの基準はpotを除いた残stackのICM値であり、
foldした卓のplayerの最終stackとoutside fieldも含む。[P1のEV規範](hu-postflop.jp.md#3-evの基準と単位)を参照する。

## 8. `[ranges]`

```toml
[ranges]
BTN = "22+,A2s+,K9s+,QTs+,JTs,ATo+,KQo"
BB = "random"
```

- keyはposition名、値は次のrange文字列である。
- entryをカンマで区切る。entry前後の空白と空entryは無視する。後のentryが同じcomboのweightを上書きする。
- 169 classはpair（`AA`、6 combo）、suited（`AKs`、4 combo）、offsuit（`AKo`、12 combo）である。
  suffix無しの非pair（`AK`）はsuitedとoffsuitの両方である。rank順は入れ替えられる。
  rankと`s`/`o`は大小文字を受ける。pairに`s`/`o`は付けられない。
- `22+`は22〜AA。`A2s+`は高いrankを固定し、kickerを2〜Kへ上げる。両端を含む。
- `TT-77`はpair区間、`ATs-A5s`は同じ高いrankのkicker区間、`T9s-54s`・`J9s-64s`は
  同じrank差を保つ区間である。両端の順序はどちらでもよい。suitednessは両端で一致させる。
- `AhKh`は具体的な2枚のcomboである。同じcardを2回使えない。comboのcard順は問わない。
- `AA:0.5`・`A2s+:0.25`はそのentryのweightを指定する。省略時1。有限の`f32`、0..1である。
- `random`は文字列全体がこの綴りのときだけ有効である。全1,326 comboをweight 1にする。
  entryとして混ぜられない。空range、全weight 0は`NLH003`である。
- 意味は**spot開始時点のrange**。P2ではPreflop root時点、P1ではboardが配られる直前の時点。
- P2: 書かなかったpositionは`"random"`。`AhKh`などの指定で同じclass内のcombo weightが異なる場合は、
  errorにせず警告し、そのclassの全comboの平均weightを使う。
- P1: 手に残る2人は必須。それ以外のpositionを書くと`NLH003`。boardと衝突するcomboは除き、
  両者に互いに重ならないcomboの組が無ければ`NLH003`。foldしたplayerのcard removalは扱わない。
  木構築時に互換comboの重みが計算精度上0以下になる場合も`NLH003`となる。

## 9. `[tree]`

```toml
[tree]
script = '''
preflop when unopened { replace raise [2.5bb, a] }
preflop when aggressions >= 1 { jam raise > 33.333%stack }
flop { replace bet [33%, 75%] }
'''
# source = "trees/6max.tree"   # scriptと排他。正規化でscriptへinline化

[tree.params]                   # scriptのparam既定値を上書き
```

`tree.allin_threshold`と`[tree.max_aggressive_actions]`は利用者決定（2026-10-16）で削除された。
どちらも指定すると未知keyの`NLH002`であり、これらを埋込みconfigに含むartifact・checkpointも読み込めない。
正規化・実効configにも出力しない。攻撃回数の制限とall-inへの切替はscriptの条件ruleで書く。
`tree.preflop_reraise_jam_above_stack`も削除済みであり、指定は未知keyの`NLH002`となる。
正規化・実効configには出力せず、これを埋込みconfigに含む`.sol`・`.mwsol`・checkpointも読み込めない。
移行時は他のPreflop ruleの後へ`preflop when aggressions >= 1 { jam raise > 33.333%stack }`を置く。
旧keyのhand開始stackに対し、新しい閾値の分母Mはhand開始stackからanteを引いた額なので、anteがある場合だけ異なる。
また、旧keyの正確な比率比較ではなく閾値をchip単位（第5節）へ丸め、各literalの解決時ではなくruleのソース位置で作用する。
`tree.include_allin`も利用者決定（2026-10-27）で削除された。指定は未知keyの`NLH002`であり、
正規化・実効configには出力せず、これを埋込みconfigに含む`.sol`・`.mwsol`・checkpointも読み込めない。
移行時は旧keyが`true`のconfigのscriptの先頭へ、spotにあるstreetを並べた
`preflop, flop, turn, river { add bet [a] add raise [a] }`（P1は開始street以降だけ）を置く。
旧keyと同じく他のruleより先に全nodeのmenuへall-inを足すので、同じ木になる。

### scriptの構造

scriptは宣言とstreet blockの列である。引用textの外では`#`から行末までがコメントである。
streetは`preflop` / `flop` / `turn` / `river`、actionは`fold` / `check` / `call` / `bet` / `raise`である。

```text
param cb = 33%
define wet = flush_possible || straight_possible
flop when cbet {
  replace bet [cb]
  when wet { replace bet [cb, 75%] }
}
turn, river {
  if spr <= 2 { replace bet [a] replace raise [a] }
  else if unopened { replace bet [66%] }
  else { remove raise }
}
```

- street listはカンマで並べる。同じlist内のstreet重複は`NLH003`である。別blockの同じstreetは許す。
  全streetや`postflop`を表す擬似streetは無い。
- `<street list> when C { ... }`は`<street list> { when C { ... } }`と同じである。
- `when C { ... }`は囲む条件とANDする。blockの入れ子の上限は下記の通りである。
- `if A { ... } else if B { ... } else { ... }`の枝は、`A`、`!A && B`、`!A && !B`と
  排他になる。外側の条件もANDする。`else`は直前の`if`列にだけ付けられる。
- blockの本文は空にできない。空scriptは許す。文は改行・空白で並べ、`;`は使わない。
- 文ごとにstreet listを展開し、本文のソース順にruleを平坦化する。`priority`は無い。
  後の一致ruleも順に作用する。ループ、再帰、function、include、外部file/network/environment/time/RNGアクセスは無い。
- 旧typed rule配列と`allow_limp`は無い。limp禁止は`preflop when unopened { remove call }`である。

### effectと合法性

各nodeで、call額が0なら`check`、正なら`fold`と`call`を土台にする。
不足stackのcallも`call`である。bet/raiseはscriptが足す。

| 文 | menuへの作用 |
|---|---|
| `add ACTION [sizes]` | その種別の合法候補を追加する |
| `remove ACTION` | その種別を全て削除する。size listは書けない |
| `replace ACTION [sizes]` | その種別を削除して合法候補を追加する |
| `force ACTION [sizes]` | menu全体をその種別の合法候補だけに置き換える |
| `jam ACTION OP SIZE` | 現在のmenuのACTION候補のうち、解決済みraise-to target Tが`T OP 閾値`を満たすものをall-in target Mへ置き換える。適用後は他のeffectと同じく整列・dedupする |
| `merge ACTION within DIFF` | 現在のmenuのACTION候補を大きいtarget順に見て、直前に残した候補との差がDIFF以下の候補を削除する。新しい額は作らない |
| `checkdown` | menu全体をx/fの1つに置き換える。call額が0なら`check`、正なら`fold`である。actionとsize listは書けない |

`add` / `replace` / `force`は`[]`を必ず書く。空listも許す。
fold/check/callの候補はNLHの合法性から作り、size listの数値は候補に影響しない。
例えば`force call []`は合法なcallだけにする。`remove call`で消したcallも`add call []`で戻せる。
`remove`へのsize list、`checkdown`へのaction/list、未知actionは`NLH003`である。

`jam`のACTIONは`bet` / `raise`だけ、OPは`>=` / `>`だけである。SIZEはsize listと同じ文法のliteralを
1つだけ書き、`param`置換も使える。`[ ]`のlist、fold/check/call、他の比較演算子は`NLH003`である。
閾値はsize literal解決順序の手順1（現streetの到達額への変換）だけで求め、最小full raiseへの引上げもMでのcapも行わない。
例えば`85%stack`はround(M × 0.85)、`150%`はpotの150%によるtarget、`a`はMである。
一致nodeで、それまでに作られたmenuへソース順に作用する。該当候補が無ければ変化せず、
対象種別が違法またはmenuに無い場合も変化しない。`jam`単独ではall-inを追加しない。
sizeを足すruleの後、慣例として最後の攻撃回数capの前か近くへ置く。後続ruleが足した候補には遡って作用しない。

`merge`のACTIONも`bet` / `raise`だけで、`within`の後へ幅DIFFを1つだけ書く。DIFFはsize literalと同じ綴りで、`param`置換も使える。
targetではなく額の差として読み、`10%`はround(P × 0.10)、`0.5`と`0.5bb`は0.5 BB、`5%stack`はround(M × 0.05)、
`5%effective`は`%effective`と同じ基準の5%である。Pはsize literalと同じ現在pot＋Cである。
`Nx`、`min`、`a`、`e`、`Ne`は幅を持たないため`NLH003`である。`within`の欠落、`[ ]`のlist、fold/check/callも`NLH003`である。
対象候補をtargetの降順に並べ、最大のものを残す。以降の候補は、直前に**残した**候補との差がDIFF以下なら削除し、超えれば残す。
比較相手は直前に見た候補ではないため、近い候補が連鎖しても全体が1つに潰れることはない。all-inは通常最大の候補なので、
all-inに近い候補はall-inへまとまる。`jam`と同じく一致nodeでソース順に作用し、後続ruleが足した候補には遡って作用しない。
対象種別が違法またはmenuに無い場合は変化しない。

```text
flop {
  replace bet [25%, 33%, 50%, 66%, 75%, 100%, 150%]
  merge bet within 10%   # 150%, 100%, 75%, 50%, 33%が残り、66%と25%は削除される
}
```

betはそのstreetに賭けが無い場合、raiseは賭けがある場合の候補である。Preflopのopenはraiseである。
対象種別がそのnodeで合法でなければ候補は空である。`add`と`remove`は変化無し、
`replace`もその種別以外を残す。`force`は他種別を全て消すため空menuになりうる。
後続ruleが候補を戻せばよいが、全rule適用後も空なら木構築で`NLH003`である。
非攻撃actionへの自動復帰は無い。menu編集自体の意味はP1/P2で共通である。
P1では、下位APIのerror `TreeBuildError::EmptyMenu`を入力adapterが`NLH003`へ写す。P2では、木を作る処理が`NLH003`を返す。P2のmessageは`tree rules leave an empty action menu on Preflop for BTN`のように、streetとpositionを示す。P2も、通常の`validate`でPreflopの木を作って検査する。

`checkdown`は一致した手番のactorだけに効く。他の席への強制や後続streetへの持越しは無い。
後続のruleはx/fの後のmenuをさらに編集できる。全ruleの適用後も一致した`checkdown`のx/fだけが残る手番では、
P2はdecision nodeを作らずその行動を自動で適用する。結果は同じで、木を小さくするための省略である。
P1はこの手番も1つの行動を持つdecision nodeとして保存する。
`flop, turn, river { checkdown }`のようにstreet全体へ書けば、そのstreetの全員がcheckし、賭けは起きない。

### `param`と`define`、診断

`param NAME = VALUE`は単一tokenの置換である。条件・sizeで使える。
`[tree.params]`の同名keyが上書きする。値はstring、integer、有限float、boolに限る。
stringの中身も単一tokenでなければならず、構造を表す`{` / `}`は値に使えない。未宣言keyや不正な値は`NLH003`である。
`define NAME = CONDITION`は条件だけの別名であり、括弧で囲んで展開する。paramsから上書きできない。
宣言はトップレベルだけである。宣言同士の参照は先行宣言だけに限り、自己参照・前方参照・重複名はerrorである。
street blockは宣言を解決した後に展開する。正規化はscript本文とparamsを残し、展開済みruleに置き換えない。

`define`の条件は、対応しない開き`(`があるか、行末が二項演算子（`&&`、`||`、`in`、比較演算子）
である間、次の行へ続く。コメントや空行は無視し、初めて条件が完結した行の末尾で宣言が終わる。
未完結の条件の後で別のトップレベル宣言やstreet blockが始まる場合は`NLH003`である。
完結した条件と同じ行に別のtokenを書くと`NLH003`である。例えば次の2つは有効である。

```text
define wet = (flush_possible ||
              straight_possible)
define shallow = spr <=
                 2
flop when wet { checkdown }
```

資源保護のため、street block自身を含むblockの入れ子は最大64、条件式の各経路の深さは括弧・`!`・
`&&`・`||`を含め最大64、1つの`if`列の条件付き分岐は最初の`if`を含め最大64、
宣言とblockの置換で生成するtokenの合計は最大1,000,000とする。
上限超過は該当行の`NLH003`である。

予約名は全条件変数、全street、`param`、`define`、`when`、`if`、`else`、`in`、
`add`、`remove`、`replace`、`force`、`jam`、`merge`、`within`、`checkdown`、`fold`、`check`、`call`、`bet`、`raise`、
`true`、`false`、`a`、`e`、`min`である。param/defineに使うと`NLH003`である。

param schemaは名前、実効値、型、説明を持つ。説明は宣言直前の連続するコメント専用行である。
型は解決後の実効tokenから数値なら`number`、true/falseなら`bool`、他は`token`とする。
範囲や選択肢は宣言せず、使用箇所で検証する。
`validate`の`tree.params`は`name` / `kind` / `value`（string）/ `description`（無ければnull）の配列である。
`tree.rules`は実適用順の平坦化ruleをソース風stringで返す。
無条件ruleは`when`を省き、常にfalseのruleは`when unopened && !unopened`と書く。
`jam`も`turn { jam raise >= 85%stack }`、`merge`も`flop { merge bet within 10% }`のように表示する。
診断は実効configのkeyではない。scriptが無いときも空配列を持つ。

### 条件文法

```text
condition = or
or = and *( "||" and )
and = unary *( "&&" unary )
unary = "!" unary | "(" condition ")" | predicate
predicate = bool_variable | variable comparison literal | variable "in" "[" literals "]"
comparison = "<" | "<=" | "==" | "!=" | ">=" | ">"
```

優先順位は括弧、比較・`in`・bool変数、`!`、`&&`、`||`の順である。
右辺はliteralだけであり、変数間比較、算術、関数は無い。
裸tokenは`[A-Za-z0-9_.%-]`の列である。数値literalはそのtokenをf64として解析する。
符号・指数形（`-1`、`1e3`）を受理するが、解析後の値は有限でなければならない。
`1e999`・`inf`・`NaN`等の非有限値は、param/define・overrideを経由する場合もscriptの行を示す`NLH003`で拒否する。
比較はIEEEの規則に従う。引用textにescape構文は無い。
text literalは`"BTN"`などの引用形または裸tokenである。bool比較はtrue/falseを使う。
右辺や`in`の要素に裸の条件変数名は使えず、文字列として比較する場合は引用する。
`high_card` / `low_card`では裸の`2`〜`9`もrankのtext literalとして扱う（`in`内も同様）。
数値変数は全比較と`in`、text変数は`==` / `!=` / `in`、bool変数は単独または`==` / `!=`だけである。
`in`の要素は変数と同じ型に限る。boolの`in`は不可。未知識別子と型不一致は`NLH003`である。
条件の`true` / `false`単独は定数predicateではない。無条件文は`when`を省く。

### 条件変数

数値のchip量はBBである。actorはそのnodeの行動者である。

| 変数 | 型 | 定義 |
|---|---|---|
| `aggressions`、`raises` | 数値 | 現streetのbet＋raiseの行動回数。short all-inも数える。forced betは数えない |
| `unopened` | bool | `aggressions == 0` |
| `players` | 数値 | foldしていない人数。all-inを含む。P1では2 |
| `flop_players` | 数値 | flopが配られたときにfoldしていなかった人数。all-inを含む。Preflopでは0。P1では2 |
| `position` | text | 第5節のactorの固定position名 |
| `in_position` | bool | PreflopではBTN。Postflopではfoldしていない席のうち固定Postflop順が最後の席 |
| `spr` | 数値 | actorの残stackとfoldしていない相手の最大残stackの小さい方 ÷ 現在pot。potが0なら無限大 |
| `pot` | 数値 | 現在pot。dead moneyと現在streetのwagerを含む |
| `to_call` | 数値 | 現streetの最大wager − actorのwager。stack不足でも差額を示す |
| `facing_pct` | 数値 | `to_call / pot * 100`。potが0なら0 |
| `cbet` | bool | Postflopでunopened、かつ直前streetの最後のaggressorがactor |
| `donk` | bool | Postflopでunopened、かつ直前streetの最後のaggressorが存在しactor以外 |
| `limpers` | 数値 | Preflopで最初のraiseより前に行われたcall回数。straddleがあれば最後のstraddle額へのcall |
| `flats` | 数値 | 最後のPreflop raise後のcall回数。次のPreflop raiseで0に戻る |
| `squeeze` | bool | Preflopで`aggressions > 0 && flats > 0`。Postflopではfalse |
| `open_cold_calls` | 数値 | Preflopのaggressionsが1のとき、初のvoluntary actionでcallした非BB席の数。limperの再callとBB defenseは含めない |
| `preflop_participant` | bool | actorがPreflopでcallかbet/raiseを既に行った。forced post、check、foldは含めない |
| `in_position_to_last_aggressor` | bool | Preflopで最後のraiserよりactorの固定Postflop順が後。raiser無し・同一席・Postflopではfalse |
| `last_preflop_aggressor_position` | text | 最後のPreflop raiserの固定position名。raise無しなら空文字。Postflopでも保持する |

`cbet` / `donk`はPreflopでfalse、直前streetがcheckで閉じた場合もfalseである。
P1の開始streetではlineの最後に閉じたstreetのaggressorを用いる。
P1のPreflop変数は暗黙foldを含むlineをNLH stateで再生して導出する。
`limpers` / `flats` / `open_cold_calls`は閉じたPreflopの最終counter、`preflop_participant`はactor別の記録、
`last_preflop_aggressor_position`は最後のPreflop raiseのpositionである。以降のP1のnodeで保持する。
`squeeze`と`in_position_to_last_aggressor`は全P1 nodeでfalseである。

#### board述語

nodeで配られているboardを読む。全てP1専用である。P2では到達しない枝や未使用defineに書いても`NLH003`である。

| 変数 | 型 | 定義 |
|---|---|---|
| `board_cards` | 数値 | boardの枚数（3 / 4 / 5） |
| `board_suits` | 数値 | 異なるsuit数 |
| `board_ranks` | 数値 | 異なるrank数 |
| `straight_ranks` | 数値 | 5 rank幅のstraight窓に含まれる異なるboard rankの最大数。Aは高低双方で扱う |
| `paired` | bool | `board_ranks < board_cards` |
| `monotone` | bool | `board_suits == 1` |
| `two_tone` | bool | `board_suits == 2` |
| `rainbow` | bool | `board_suits == board_cards` |
| `flush_possible` | bool | 同じsuitが3枚以上 |
| `straight_possible` | bool | `straight_ranks >= 3` |
| `high_card` | text | boardの最高rank（`A`〜`2`） |
| `low_card` | text | boardの最低rank（Aは高いrankとして扱う） |

`straight_possible`はhole card2枚でstraightが完成しうることを表す。`A K 2`はfalse、`9 7 5`はtrueである。
全述語はsuit置換で不変でなければならない。iso併合のmemberで値が変わる述語は採用しない。
hole cardと任意historyは条件変数に含めない。

### size literalと解決順序

sizeは引用符無しのtokenである。数値部は符号・指数表記無しの10進数、有限かつ正である。
接尾辞なしの数値と`Nbb`はBB、`Nc`は先頭に0を付けない正の整数N chip、`N%`はpot比である（第5節の額の値と同じ単位規則）。
BBのsizeは第5節の方式で整数chipへ丸め、書いた額が丸めで変わればwarningにscriptの位置と丸め後のchip数を示す。
`N%`のNは1以上、`Nx`はN > 1、`Ne`は整数1..255である。
`%stack`と`%effective`のNに100の上限は無く、候補sizeの解決時にstack capを適用する（`jam`の閾値と`merge`の幅には適用しない）。
旧綴り`allin` / `50%pot` / `geometric(...)`は`NLH003`である。
v0.1.0では接尾辞なしの数値がpot比だった。旧scriptの`bet [50]`は50 BBのbetになるため、pot比は`50%`へ書き換える。
`param`の値と`[tree.params]`の数値overrideも同じ規則で読む（`cb = 33`は33 BB、pot比は`cb = "33%"`）。

以下でWはactorの現street wager、Cは`min(to_call, 残stack)`、Pは現在pot＋C、TはW＋C、
Mはactorの現street最大到達額（W＋残stack）で、同じstreet内では一定である。Preflopではhand開始stackからanteを引いた額になる。
EはMと、foldしていない相手の最大street到達可能額の小さい方で、相手が合わせられる到達額である。

| literal | raise-to target |
|---|---|
| `50%` | T＋round(P × 0.50) |
| `2.5`、`2.5bb` | そのstreetの到達額2.5 BB。straddleがあってもtableのBB単位 |
| `20c` | そのstreetの到達額20 chip |
| `3x` | round(現streetの最大wager × 3)。straddleありPreflopのopenでは最後のstraddle額を基準にする |
| `a` | M |
| `min` | 最小full bet/raise targetとMの小さい方。`jam`の閾値でも同じ |
| `60%stack` | round(M × 0.60) |
| `80%effective` | round(E × 0.80) |
| `e`、`3e` | T＋round(P × ((1＋2(E−T)/P)^(1/n)−1)/2)。E以上ならM |

`e`のnは現streetを含む残street数（Preflop 4、Flop 3、Turn 2、River 1）、`3e`のnは3である。
`e`と`Ne`は、相手が合わせられる額Eまで各streetで同じpot比になるsizeである。
Pが0またはE−Tが0の場合と、計算した額がE以上になる場合はMを返す。
このためRiverの`e`と`1e`は`a`と同じtargetになる。roundは`table.chip_rounding`による整数chipへの丸めである
（第5節。既定は最近接丸めで、半端0.5 chipは上）。
P1のMはeffective stackで作った木の到達額であり、EはMと同じで、`%stack`と`%effective`は同じである。
`Nbb`、lineの額、`pot`等のBB単位はstraddleの有無によらずtableのBBである。

menu構築は次の順である。

1. 合法なfold/check/callを作る。
2. 現streetの一致ruleをソース順に適用する。
3. 各effectの後でactionをfold、check、call、bet、raise、額の昇順へ整列し、同一actionをdedupする。
4. 最終menuが空ならerrorにする。

候補を追加する各literalは次の順で解決する（`jam`の閾値は手順1だけである）。

1. 現streetの到達額へ変換する。
2. 最小full bet/raise targetとMの小さい方を下限として、そこまで引き上げる。
3. stack上限Mで切る。full raiseに届かないstackでもMへのshort all-inは許す。
   stackが最小full bet/raiseに届かないnodeでは、手順2の下限がMになるので、それより小さいsizeはall-inになる。P1・P2とも同じである。
4. 同額targetをdedupし、現在最大wager以下のtargetを捨てる。

P1ではPreflop ruleを受け付けて保持するが効果を持たない。
Preflop ruleがあれば、P1の`validate`と`solve`はwarningで効果が無いことを示す。

残stackがcall額以下、またはP2でshort all-in後にraise権が再開していない時は、
どのeffectでも攻撃候補を作れない。scriptはNLHの合法性を破れない。
まだfull betが成立していないstreetでshort all-inにcallした席は、賭け額が最小bet額まで達するとraise権が再開する。
full betが成立していれば、callした額から直前のfull raiseの幅以上だけ賭け額が増えると再開する。
構造上の攻撃回数上限は無い。例えば大きい候補をall-inへ置き換え、低SPRでもraiseをall-inにし、streetの攻撃を3回までに制限するには次のように書く。

```text
turn, river {
  jam bet >= 85%stack
  jam raise >= 85%stack
}
turn, river when spr <= 1.5 { replace raise [a] }
flop, turn, river when aggressions >= 3 { remove raise }
```

ruleの順序は意味を持つ。cap ruleはそのstreetの他のruleより後（最後）へ置けば、
先行ruleがraiseを追加しても最後に削除され、先行ruleによって制限が取り消されることはない。
N >= 1の上限は`when aggressions >= N { remove raise }`、上限0は`{ remove bet remove raise }`で表す。
cap ruleを書かないscriptのraise chainはstackとNLHの合法性だけで制限され、木が大きくなりうる。

### 未使用ruleの警告

P1は木のdecision nodeで条件が一度でも真になったかを実測する。候補を変更したかではなく条件一致を数える。
一度も一致しないruleはwarningでありerrorではない。固定boardで取られない`if`枝も対象になる。
spot開始streetより前のruleは木に含めず、warning対象からも除く。開始street以降は通常どおりである。
`report`はboard集合全体でhitをORし、全boardで未使用のruleだけを報告する。
P1の警告のrule番号はstreetごとに1から数える展開後ruleの番号であり、他streetのruleを含めない。
P2はrule hitを測定しない。`validate`は`--resources`の有無にかかわらず、
`rule hits: not-checked`と`warning: unused tree rules are not checked for preflop configs`を表示する。
JSONでは`ruleHitStatus`が`"not-checked"`となり、未検査の診断は`warnings`に入る。
`solve` / `resume`は個々の未使用ruleを警告しない。

## 10. `[solver]`

決定した製品のkeyだけを書ける。他製品のkeyは`NLH002`で「この spot は P1/P2 が解く」と案内する。

### 共通の停止目標

`[solver.stop] target`は任意の単位付き文字列である。数値部分は正で有限な10進数で書く。
整数は数字だけで書く。小数は小数点の左右に数字を置く。符号と指数表記は使えない。

| 効用 | P1・P2で使える単位 |
|---|---|
| cash（`chip_ev`） | `N%pot`は木の開始potの百分率。`Nbb`はBB額 |
| tournament（`tournament_icm`） | `N%prizes`は賞金総額の百分率。`Nprizes`は賞金と同じ単位での額 |

P2の開始potは、すでに置かれたblind、ante、straddleの合計である。
P1は`NashConv / 2`、P2は`NashConv / 席数`が目標以下になった評価で止まる。P2の2席ではP1と同じである。
一般和でも同じ式で判定するが、零和の収束保証は付けない。
文字列でなければ`NLH002`である。数値の書き方、値、効用に合わない単位は`NLH003`である。
`target`を書かなければ、`validate`と`solve` / `resume`で停止目標が無いと警告する。目標なしでも反復・時間の上限で止まる。
両製品の`resume`では`solver.stop.target`と`solver.stop.max_iterations`を変更できる。
`run.toml`の指定はcheckpointより優先され、`--stop-target`と`--max-iterations`はさらに優先される。
P1の`hs-dcfr`、頻度目標、`freeze_upstream`を使うrunには[再開時の制限](cli-reference.jp.md#solvers-resume)がある。

### P1（HU Postflop）

```toml
[solver]
iso_merging = true        # 既定true。Turn/Riverのsuit同型を厳密に併合
storage = "auto"          # 既定auto。auto | f32 | i16 | i16-f32avg
cfr_precision = "f32"     # 既定f32。f32 | f64（旧版とbit一致）

[solver.algorithm]
schedule = "dcfr"         # 既定。vanilla | cfr-plus | dcfr | linear-cfr | hs-dcfr

[solver.stop]
target = "0.3%pot"        # 任意。既定なし
max_iterations = 1000000  # 既定。安全予算であり収束を意味しない
check_every = "auto"      # 既定。target有りは適応間隔、無しは固定25 iteration

[solver.parallel]         # 任意。性能調整
chance_depth = 2
min_children = 12
```

Exploitabilityは評価境界ごとに計算して報告する。

`check_every`は`"auto"`（既定）または正のu64である。整数を明示すると従来どおり固定間隔で評価する。
他の文字列や型は`NLH002`、0・負整数は`NLH003`で拒否する。
`"auto"`でtargetが無い場合も固定25 iterationである。targetがある場合は次の決定的な適応間隔を使う。
初回はiteration 25、評価履歴が2点未満なら次は25 iteration後とし、いずれもmax_iterationsで切る。
直前2回の評価を`(t0, v0)`、`(t1, v1)`（vはNashConv / 2）として、
`s = ln(v0 / v1) / ln(t1 / t0)`を計算する。有限の`s > 0.05`なら
`t* = t1 × (v1 / target)^(1 / s)`、`step = ceil(0.8 × (t* − t1))`とし、
非有限の値がある場合や`s <= 0.05`ならstepは25とする。stepを3〜50 iterationに収め、
max_iterationsまでの残りで切る。間隔は評価iterationと値だけで決まり、時間やthread数には依存しない。
停止条件は従来どおり`NashConv / 2 <= target`であるが、target有りの停止iterationは旧版と変わり得る。
旧版と同じ停止を得るには`check_every = 25`を明示する。

利用者決定PF10（2026-10-08）により、131本の収束曲線を使った模擬で0.1% pot到達時間が
平均約4.3%短縮した方式を既定にした（[模擬script](../experiments/p1-perf-2026-10/adaptive-check-20261008/scripts/simulate.py)、
[結果](../experiments/p1-perf-2026-10/adaptive-check-20261008/result.json)）。
実効configには`"auto"`または整数を必ず明示し、再読込みしても同じ値になる。
旧run.tomlの`check_every = 25`は固定25のまま再開する。互換性hashの対象は変更しない。

#### P1の設定値

| key / schedule | 既定・範囲・意味 |
|---|---|
| `cfr_precision` | `"f32"`（既定）または`"f64"`。CFR passの終端kernelとcurrent strategyのregret matchingだけを選択。評価・平均戦略・保存EVはf64 |
| `vanilla` | discount無しのCFR。追加param無し |
| `cfr-plus` | 負regretを0に切るCFR+。追加param無し |
| `linear-cfr` | iterationに比例した平均重み。追加param無し |
| `dcfr` | `alpha = 1.25`、`beta = 0.5`、`gamma = 4`。`pow4_reset`は`storage = "i16"`ならtrue、それ以外はfalse |
| `hs-dcfr` | `gamma0 = 30` |
| `dcfr.alpha` / `beta` / `gamma`、`hs-dcfr.gamma0` | 有限f64。負値もparserは受理する。regret正側・負側・平均重みのdiscountを指定する |
| `dcfr.pow4_reset` | bool。未指定時は指定した`solver.storage`が`"i16"`ならtrue、`"auto"`・`"f32"`・`"i16-f32avg"`ならfalse。明示したtrue・falseはstorageによらず優先する。trueなら4の累乗iteration（4, 16, 64, …）で平均戦略をresetする |
| `stop.max_iterations` | 正のu64。既定1,000,000。上限iteration |
| `stop.check_every` | `"auto"`（既定）または正のu64。autoはtarget有りで3〜50 iterationの適応評価、target無しで固定25。整数は固定評価間隔 |
| `parallel.chance_depth` | 非負u32。既定2。chance分岐を並列化する深さ |
| `parallel.min_children` | 正のusize。既定12。並列化する最小child数 |

f32・i16-f32avgで測定した全ての木でreset無しの0.1% pot到達が同じか早かったため、利用者決定PF4（2026-10-07）でDCFRの既定をfalseへ変更した。この測定には旧i16を含んでいなかった。

GCP掃引で0.1% pot到達iterationが旧係数比でf32の10木では0.65〜1.05倍、i16-f32avgの3木では0.60〜0.74倍だったため、利用者決定PF7（2026-10-07）でDCFRの既定係数を1.25・0.5・4へ変更した（[測定証拠](../experiments/p1-perf-2026-10/dcfr-pdcfr-20261007/README.md)）。

旧i16はreset無しだとTurn・Riverで0.1% potに届かず、reset有りなら到達したため、利用者決定PF8（2026-10-07）で旧i16の未指定時だけ`pow4_reset`の既定をtrueへ変更した（同測定証拠の「旧i16の精度床」）。f32・i16-f32avgはfalseを維持する。実効configは値を明示保存するため、既存run・checkpoint・`.sol`は保存値で再開・照会する。

scheduleに属さないparamは`NLH002`である。targetの数値部は符号・指数無しの10進数、有限で正である。
停止条件は厳密に`NashConv / 2 <= target`であり、等号で停止する。
`storage`は`auto`（既定、自動選択）、`f32`（両arena f32、8L bytes）、`i16`（両arena i16＋各node scale、4L＋8N bytes）、`i16-f32avg`（regret i16＋node scale、戦略累積f32、6L＋4N bytes）の4値。Lはstorage要素数、Nはaction node数。旧i16はmemory最小で、reset有り・CFR計算f32なら測定したTurn・Riverでも0.1% potに届く。ただし全ての木での到達を保証せず、以前の旧係数・reset有りの計測ではGTO Wizard風の大きい木gtow_bで最良0.292% potに留まった。新方式は戦略累積の量子化を避けるがregretの量子化誤差は残る。

利用者決定PF5・PF6（2026-10-07）でf32を既定とした後、利用者決定PF11（2026-10-09）でstorageの既定を`auto`へ変更した。CFR計算精度の既定はf32を維持する。

`auto`は木の見積りと解決済みmemory上限（`[run] memory`、CLIの`--memory`、未指定なら物理RAMの80%）が揃った時点で解決する。`MemoryEstimate::required_bytes(f32) <= limit`ならf32、そうでなく`required_bytes(i16-f32avg) <= limit`ならi16-f32avgを選ぶ。i16は選ばない。どちらも収まらなければstorageがautoであること、両方式の必要bytes、上限を示すresource error（exit 75）となる。明示した3方式の動作は変えない。
正規化・validateの実効configは指定を維持し、未指定を`storage = "auto"`として保存する。一方run.toml、checkpointと`.sol`の埋込みconfig、storage metadataは解決済みの具体値を保存する。既存の実効configはstorageを明示保存しており、その値と互換性hashを維持する。
`solver.cfr_precision`はgame定義にもstate形式にも影響しないため、resume・deriveの互換性hashから除外する。

scheduleの更新式は[計算規範](hu-postflop.jp.md#4-計算停止storage)を参照する。

### P2（Multiway Preflop）

`check_every`の規則はP1と同じで、他の文字列や整数以外は`NLH002`（`expected a positive integer or the string "auto"`）、0・負整数は`NLH003`（`must be positive`）となる。`auto`は100である。
`max_iterations`の型違いと0以下の診断もP1と同じで、既定は6000である。targetが無い場合は`no stop target: runs until max_iterations or max_time`を`validate`のwarningsと`solve` / `resume`のstderrへ出す。

`solver.kind`は`"trunk"`だけを受け付ける。省略時も`"trunk"`である。

```toml
[solver]
kind = "trunk"                 # 省略時もtrunk
bunching = true                # foldした席のcard。省略時はtrue

[solver.stop]
# target = "0.05bb"            # 任意。単位は共通の停止目標を参照
max_iterations = 6000
check_every = "auto"           # または正の整数。autoは100

[solver.leaves]
buckets = 16
levels = 4
low_spr_levels = "2.5:2"
prior = 10.0
reach = "current"
flop_groups = "recommended"
hand = "draws,pairs"
opponent_levels = "flop,turn,river"
boards = 32
eval_boards = 1024
leaf_groups = "own"
first_pass_iterations = 1000

[solver.values]
two_way = "joint"
three_way = "solve"
four_plus = "checkdown"

[solver.values.solve]
flops = 128
training_deals = 2000000
value_deals = 4000
refresh_every = 100
refresh_until = 1000
seed = 0
```

| `[solver.values]`のkey | 既定 | 受け付ける値 |
|---|---|---|
| `two_way` | `"joint"` | `"joint"`のみ。続きの戦略をPreflopと一緒に学習する |
| `three_way` | `"solve"` | `"solve"`は最終passで3人のPostflopの木を解く。`"checkdown"`は誰もそれ以上賭けないときの値を使う |
| `four_plus` | `"checkdown"` | `"checkdown"`のみ |

| `[solver.values.solve]`のkey | 既定 | 意味 |
|---|---:|---|
| `flops` | 128 | 3人の計算で共有するFlopの数 |
| `training_deals` | 2000000 | 各地点で学習に使う配りの数 |
| `value_deals` | 4000 | 各席・各手の値を求める配りの数 |
| `refresh_every` | 100 | 最終passで表を更新する間隔 |
| `refresh_until` | 1000 | 表を更新できる最後のiteration |
| `seed` | 0 | 乱数seed |

`seed`は0以上の整数、他の数は正の整数を受ける。3人の手の組の数は`solver.leaves.buckets`を使い、この表には別のkeyを持たない。未知key・型違いは`NLH002`、受け付けない方式名や範囲外の数は`NLH003`となり、該当するkeyを示す。`--show-effective`、`--write-effective`、`run.toml`では、`checkdown`指定時も両方の表を出し、すべての既定値を明示する。

第一passでは3人の表を作らない。最終passのiteration 1と、`refresh_until`以下で`refresh_every`の倍数のiterationで表を更新し、その後は固定する。`solve`の3人の木は`[tree] script`のうち、`flop_players == 3`の地点に一致するruleで決まる。scriptを省略するとruleは追加されず、betもraiseもない。`config new --product p2`のひな形は、potの50%のbetを1種類、raiseなしとするruleを明示する。1手番8 actionまたは1地点200,000 nodeを超えると、`validate`と`solve`は計算前に`NLH003`で拒否する。ほかのPostflop ruleがあるときは、その後に `flop, turn, river when flop_players == 3 { replace bet [50%] remove raise }` を置くと3人の木を小さくできる。2人のTurnとRiverの境界は`joint`で固定し、入力keyは持たない。

一緒に学習するPostflopの判断があり、`leaf_groups = "own"`のときは、2つのpassで解く。`first_pass_iterations`（既定1000）が第一passの予算、`max_iterations`（既定6000）が最終passだけの予算で、報告されるiterationは両passの合計（既定7000）である。第一passでは`target`を判定しない。`leaf_groups = "none"`のときと、一緒に学習するPostflopの判断がない木（2人でFlopに進む地点がない、またはそこで賭けられない木）では、第一passを行わず、`max_iterations`が唯一の反復予算となる。`[run] max_time`は両passと再開を通した累積時間予算である。第一pass中に時間上限またはキャンセルで停止するとcheckpointは保存されるが、`solution.mwsol`は生成されない。

| `[solver.leaves]`のkey | 既定 | 受け付ける値 | 意味 |
|---|---|---|---|
| `buckets` | 16 | 正の整数 | 各streetで、手を自分のrangeの中の順位で分ける数。3人の解き直しの手の組の数にも使う |
| `levels` | 4 | 正の整数 | 順位の組ごとに、手の強さで分ける段の数 |
| `opponent_levels` | `"flop,turn,river"` | `none`、または`flop`・`turn`・`river`の並び | 段を、相手のrangeに対するequityで決めるstreet。入っていないstreetでは、手そのものの強さで決める。`none`は単独でだけ書ける。`low_spr_levels`が`none`でないときは3つのstreetすべてが要り、足りなければ`NLH003`となる。streetを減らすには`low_spr_levels = "none"`にする |
| `low_spr_levels` | `"2.5:2"` | `none`、または`MAX:[BUCKETSx]LEVELS` | FlopのSPRが`MAX`以下の地点で使う段の数（と順位の数）。`LEVELS`は`levels`を割り切る数 |
| `prior` | 10.0 | 0以上の数 | 順位を数えるときに、rangeへ一様に足すcomboの量 |
| `reach` | `"current"` | `current` / `average` | 順位を数えるrangeを、その時点の戦略から取るか、平均戦略から取るか |
| `flop_groups` | `"recommended"` | `none` / `recommended` / `recommended:flop` | 同梱の49群で、群ごとに戦略を持つ。`:flop`はFlopの手番だけを分ける。`none`は全Flopを1つにまとめる。この設定は地点ごとの群を使わない部分に適用する |
| `hand` | `"draws,pairs"` | `none`、または`draws`・`pairs`を重複なくカンマで並べた文字列 | FlopとTurnで、`draws`はflush drawと両面のstraight drawの有無それぞれで手を分け、`pairs`はpocket pairとそれ以外の手を分ける |
| `boards` | 32 | 正の整数 | 学習の1 iterationで配るboardの数 |
| `eval_boards` | 1024 | 正の偶数 | 評価で配るboardの数。奇数は`NLH003`となる |
| `leaf_groups` | `"own"` | `own` / `none` | `own`は、一緒に学習するPostflopの判断があるとき、第一passのprofileでその地点に届く2人のrangeから地点ごとに49群を作り、最終passを最初から解く。地点ごとの群を使う所では`flop_groups`の群を置き換える |
| `first_pass_iterations` | 1000 | 正の整数 | 第一passのiterationの数 |

4人以上が残るshowdownで抜き取る配りの数（学習256回・最小16回、評価2048回）は固定で、設定keyを持たない。
学習と評価のぶれを減らす補正（control variateと、その回帰係数）は設定keyを持たない。`"ordered"`でfold情報によりboardの分布を変える地点では、補正前提の分布と一致しないため使わない。
FlopとTurnの手の組を、そこまでに配られたcardと重ならないcomboの中で数える決まりも固定で、設定keyを持たない（[P2規範第2節](mw-preflop.jp.md#2-計算の決まり)）。
`bunching`は`true`、`false`、文字列`"ordered"`のいずれかで、foldした席のcardの扱いを決める（内容は[P2規範](mw-preflop.jp.md#4-foldした席のcardbunching)）。
省略時はchip EVでもICMでも`true`であり、実効configには決まった値を書く。
`false`ではfoldした席のcardをmodelに入れない。`"ordered"`は全席の開始rangeが全combo・重み1のcash専用で、計算量とメモリ使用量が増える。

## 11. `[run]`

```toml
[run]
threads = "auto"              # 既定auto。または正の整数
memory = "auto"               # 既定auto。正のbytes整数、または整数+KiB|MiB|GiB
max_time = "12h"              # 任意。validation・cache構築を除く累積solve時間。s|m|h
checkpoint_interval = "15m"   # 既定15m。wall-clockでの保存間隔
final_checkpoint = true      # P1のみ。既定true。falseは終了時の再開state保存を省く
```

- `threads = "auto"`: P1とP2は利用可能な論理CPU数を使う。
- `final_checkpoint`: P1のみのbool、既定true。falseではtarget到達・max_iterations・time-limit・cancelの全停止理由で最後のcheckpointを省く。定期checkpointは従来どおり保存し、`.sol`も生成する。省いたrunは最終状態から再開できず、定期checkpointがあればその保存iterationから再開する。checkpointが一つも無ければ再solveが必要。P2で明示すると`NLH002`。利用者決定PF9（2026-10-08）のA＋Bに従う。
- `memory`: P1は選択したstorageのbytes（`f32_bytes` / `i16_bytes` / `i16_f32avg_bytes`）をS、解放するregret arenaをR、保存作業領域をW、`.sol`の圧縮予算をC、checkpointのencoderをE、常駐量をMとして、`max(S + E, S − R + W + C) + M`でsolve開始前に見積もる。Rはf32で4L、i16・i16-f32avgで2L＋4N bytes（L=storage要素数、N=action node数）。Eはrun threads数に比例するzstdの並列encoder、Mはprocess領域、compiled game（公開木・終端評価器・viewer索引）とその構築残り、`[profile]`のnode slot、run threads数分のengine作業領域の合計で、式は[P1規範第7節](hu-postflop.jp.md#7-solとcheckpoint)に従う。最後のcheckpointを新たに書く場合、並行peak `S + W + C + E + M`が上限以下ならregretを解放せずcheckpointと`.sol`を並行生成する。余裕が無ければ最後のcheckpoint（指定時）→ regretとそのscaleの解放 → `.sol`生成の順とする。solve開始の見積り式と可否判定は変えない。保存作業領域（full出力のpacked値block・sref slot・保存対象/street配列・上限付き1 batch分のf32平均戦略・u16量子化bytes・postcard bytes・Vec管理領域）と圧縮予算を含み、`auto`は物理メモリの80%。戦略blockは合計8,388,608要素以下のsref連続区間ごとにrun threadsで並列生成し、sref順に出力する。上限を超えるnodeは単独batchとし、同時に保持するbatchは1個。全node分は保持しない。見積りが上限を
  超えればsolveを始めずにerrorとする。明示した値はそのまま上限になる。P2は木、state、tables、EHS²、第一passと、workerが同時に持つ学習buffer（run threads数と`boards`が大きいほど増える）の必要量を見積もり、`auto`は物理メモリの80%。いずれもprocess RSSの上限ではない。P1のMとEは測定から較正した見積りである。
- durationは正の有限10進数＋小文字`s` / `m` / `h`である。`0.5s`も許す。符号・指数・空白は不可。
- memoryの単位は1024進である。整数＋`KiB` / `MiB` / `GiB`だけを受け、空白、小数、`GB`は不可。
  bytesは1..i64::MAX、threadsは正のTOML整数である。
- P1 checkpointは木全体ではversion 5、頻度目標付きではversion 6、部分木modeではversion 8。metadataはbackend種別（`f32` / `i16` / `i16-f32avg`）と配列長を保持する。version 1〜4と旧部分木形式のversion 7は拒否し、現行configから再solveする。[P1第7節](hu-postflop.jp.md#7-solとcheckpoint)を参照。
- P2 checkpointはversion 11。3人のFlopの表と更新設定を保存する。それより古いversionは拒否するため、現行configから再solveする。
- 中断・`max_time`・checkpointの判定は計算の境界で行う。P1の`check_every = "auto"`は評価間を25 iteration以下のsub-batchに分け、その完了境界で判定する。P2はiteration単位で、3人の表の更新中は地点ごとの計算の間にも中断・`max_time`を判定する。I/Oや最終出力を中断するhard deadlineではない。
- P1のauto再開はrun directoryの`progress.jsonl`からcheckpointのiteration以下の評価履歴を復元し、同じiterationの重複は最後の行を採用する。次の評価iterationは同じ方式で再計算する。progressが無い・読めない場合は履歴無しとし、checkpointのiteration＋25（max_iterationsで切る）を最初の評価とする。この場合は一度に解いたrunとの評価iteration一致を保証しない。checkpoint形式は変えない。

## 12. `[output]`

| 製品 | key | 値 |
|---|---|---|
| P1 | `solution_streets` | 既定`"full"`。`"no-rivers"`は木と索引を保持し、riverの戦略・値blockを保存しない（旧`--sol-streets`）。River開始のspotでは`"full"`に切り替える |
| P2 | `probability_encoding` | 既定`"u16"`。`"f32"`は研究・確認用 |
| P2 | `action_ev` | boolで、既定`true`。Preflopの各判断nodeで、手番の席のclass別・action別の値を最終passの評価のときに計算し、最後のiterationの評価の分を`.mwsol`に保存する。`false`では計算も保存もしない。そのとき値の照会は、`export ev`では`ev`が`null`で`action_ev`が空配列（CSVではどちらも空欄）、`inspect`ではどちらも`null`になる。同じiterationまで学習したときの学習の中身、戦略、評価指標と、再開できるかを決める識別情報は、どちらでも同じである。実効config、そのhash、checkpointに埋め込むconfigは変わる。値の定義は[P2規範](mw-preflop.jp.md)の第7節 |

## 13. 正規化・診断・error

`solvers validate CONFIG`は製品を決定し、開始状態（pot、各playerのstack、手に残るplayer、OOP/IP、
effective stack）、treeの診断（paramの一覧、平坦化したrule）、警告を表示する。
`--show-effective` / `--write-effective PATH`は実効configを出力し、`--format json`は同じ内容を機械可読で返す。

実効configは第2節の順に節を並べ、既定値を持つkeyはすべて書く。`bb_chips`と`chip_rounding`も常に出力する。
既定値の無い任意key（`cap`、`max_time`等）は指定したときだけ書く。
額のkeyは、どの卓でも`"Nc"`の文字列で書く（`stack = "100000c"`、`sb = "500c"`、`ante = "0c"`）。
`spot.line`の額も`Nc`で書く。tree scriptは書いたまま残し、size literalを書き換えない。
`source`は`script`へinline化し、scriptは複数行literal文字列（`'''`）で書く。
P2の`[ranges]`は全positionを書く（書かなかったpositionは`"random"`）。`[solver]`・`[output]`は
決定した製品が解釈し、その既定値を明示して書く。

| code | 意味 |
|---|---|
| `NLH001` | schemaが無い・未知。旧family schemaには移行先（本形式）を案内する |
| `NLH002` | TOMLの構文・型error、未知key（第9節の削除済みtree keyを含む）、決定した製品や経済条件の種類に適用されないkey |
| `NLH003` | 値が範囲外・grid外、range/board/script/size literalの解析error、P2でのboard述語 |
| `NLH004` | lineの解析error（別表記、`f`の記述を含む）、違法な行動、未知position、street境界やboard枚数との不一致 |
| `NLH005` | 対象外のspot（第3節） |

CLIの型付き入力errorはexit 2であり、利用者由来のdiagnostic text（`resource limit`等）で終了codeを変更しない。実際のmemory/node資源上限は別のerror型でexit 75へ分類する。

実効configの節内keyは本書の順、positionは第5節の順である。等しいstackは単一の`stack`、
異なるstackは`[table.stacks]`へ全positionを書く。時間とmemoryは割り切れる最大単位で書く。
空tableは書かない。scriptはCRLFをLFへ揃えるが、paramsを展開した本文には置き換えない。

| code | 代表例 |
|---|---|
| `NLH001` | schema省略、未知schema、旧familyを共通parserへ渡す |
| `NLH002` | playersがstring、未知`table.foo`、旧単位付きkey`table.stack_bb`、額のkeyにboolean、削除済みtree key（第9節）、P1へP2の`solver.kind`、source/script同時指定、tournamentに`economics.rake`、cashに`economics.payouts`や`economics.outside_field` |
| `NLH003` | `stack = "2.5c"`、`stack = "100BB"`、丸めると0 chipになる`stack`、重複board、全0 range、未知条件変数、`force raise []`で最終menuが空、P2のboard述語 |
| `NLH004` | `BTN R2.5`、`BTN f`、`r2.50`、call額0で`c`、違法min-raise、lineが空でboard指定 |
| `NLH005` | lineありboard無し、3人以上のPostflop、行動可能なP1 playerが2人未満 |

P2の入力の移行では、次の診断に従う。いずれもexit 2である。

| 指定 | 診断 | 対処 |
|---|---|---|
| `solver.kind = "range-vector"` / `"single-hand"` | `NLH003: solver.kind: range-vector and single-hand were removed; omit solver.kind or set it to trunk, and re-solve` | `kind`を省くか`"trunk"`とする |
| `[solver]`の`seed`・`opponent_exploration`・`batch_sweeps`、`[solver.abstraction]`・`[solver.discount]`・`[solver.pruning]` | `NLH002: solver.<key>: unknown key` | 該当するkey・tableを省く |
| `[solver.stop]`の`max_sweeps`・`check_every_sweeps`・`confirmations`・`evaluation_samples`・`deviator_traversals` | `NLH002: solver.stop.<key>: unknown key` | 該当するkeyを省く。反復予算と評価間隔は`max_iterations`と`check_every`で指定する |
| `[solver.stop]`の数値`target` | `NLH002: solver.stop.target: wrong TOML type` | `target`を省くか、単位付き文字列にする |
| `[solver.stop]`の`target = "default"`や単位の無い数値文字列 | `NLH003: solver.stop.target: expected a positive plain-decimal target: cash N%pot or Nbb, tournament N%prizes or Nprizes` | `target`を省くか、効用に合う単位を付ける |

memory超過等は木構築・solve前の資源検査で検出する。終了codeはCLI referenceに従う。

## 14. 例

### P1: 6max NL50 BTN対BB SRP、Flop開始

```toml
schema = "solvers.nlh/v1"

[meta]
name = "6max NL50 BTN vs BB SRP Ks7h2d"

[table]
players = 6
stack = 100

[economics]
kind = "cash"

[economics.rake]
rate = 0.05
cap = 4

[spot]
line = "BTN r2.5, BB c"
board = "Ks 7h 2d"

[ranges]
BTN = "22+,A2s+,K2s+,Q5s+,J7s+,T7s+,97s+,86s+,75s+,65s,54s,A5o+,K9o+,Q9o+,J9o+,T9o"
BB = "99-22,AJs-A2s,KJs-K2s,Q4s+,J6s+,T6s+,96s+,85s+,74s+,64s+,53s+,43s,AJo-A2o,K8o+,Q9o+,J9o+,T8o+,98o"

[tree]
script = '''
flop {
  when donk { remove bet }
  replace bet [33%]
  replace raise [50%]
  when aggressions >= 2 { replace raise [a] }
}
turn {
  when donk { remove bet }
  replace bet [50%]
  when cbet { replace bet [75%] }
  replace raise [a]
  when spr > 3 { replace raise [50%] }
}
river {
  replace bet [50%, a]
  when in_position { replace bet [75%, a] }
  replace raise [a]
}
flop, turn when aggressions >= 3 { remove raise }
'''

[solver.stop]
target = "0.1%pot"

[run]
max_time = "1h"
```

### P2: 6max 100bb cash

```toml
schema = "solvers.nlh/v1"

[table]
players = 6
stack = 100

[tree]
script = '''
preflop {
  when unopened { replace raise [2.5bb, a]  remove call }
  when aggressions >= 1 { replace raise [3x, a] }
}
flop, turn, river { checkdown }
flop, turn, river when flop_players == 3 { replace bet [50%] remove raise }
preflop when aggressions >= 4 { remove raise }
'''

[run]
memory = "6GiB"
max_time = "12h"
```

### 旧形式からの移行

| 旧 | 新 |
|---|---|
| postflop `[game] board` | `[spot] board` |
| postflop `oop_range` / `ip_range` | `[ranges]`のposition名 |
| postflop `pot` / `effective_stack` | `[table]`と`[spot] line`から導出 |
| postflop `min_bet` | 廃止（最小betはBB） |
| postflop `preflop_aggressor` | lineから導出 |
| postflop `iso_merging` | `[solver] iso_merging` |
| `[rake]`、`[utility]`（postflop） / `[economics]`（multiway） | `[economics]` |
| `[algorithm]` | `[solver.algorithm]` |
| `[run] iterations` / `check_every` / `target_nash_conv` / `storage` | `[solver.stop]` / `[solver]` |
| multiway `[game] seat_count` / `button` / `standard_blinds` / `common_ante_bb` | `[table]` |
| multiway `[game.defaults]`、`[[game.players]]` | `[table]`、`[table.stacks]`、`[ranges]` |
| multiway `[game.tree] kind = "standard"`・`rules`・`allow_limp` | `[tree] script` |
| multiway `[game.abstraction]`、`[game.information]` | 対応するtableは無い。省く |
| multiway `[run.stop]`、`[run.resources]`、`[run.checkpoint]` | 第10節の`[solver.stop]`と第11節の`[run]`で書き直す |
| `stack_bb`・`sb_bb`・`ante_bb`・`bb_ante_bb`・`straddles_bb`・`[table.stacks_bb]`・`outside_field_bb`・`cap_bb`・`rounding_unit_bb`（v0.1.0） | `_bb`を除いたkey（`stack = 100`）。値はBBの数値のまま |
| tree scriptの接尾辞なしsize（v0.1.0ではpot比、`bet [33, 75]`） | `%`を付ける（`bet [33%, 75%]`）。接尾辞なしはBBになった |
| `[tree.params]`のpot比の数値override（v0.1.0、`cb = 33`） | `cb = "33%"` |

旧schemaは共通parserで`NLH001`として拒否し、移行先`docs/nlh-input-v1.jp.md`を案内する。旧configの自動変換コマンドは持たない（付録A）。


## 付録A 利用者の決定

| # | 事項 | 決定 |
|---|---|---|
| Q1 | P1の既定停止目標 | 既定なし。`target`を書かなければ`max_iterations`か`max_time`まで回す（第10節） |
| Q2 | 構造上の攻撃回数上限 | 利用者決定（2026-10-16）で削除。capはscript ruleで書く（第9節） |
| Q3 | lineの表記 | `BTN r2.5, BB c`形式の1通りだけを受ける。foldは書かず、書けばerror。単語形、`;`区切り、大文字の動作記号、positionの無い形式は受けない（第7節） |
| Q4 | v1に含める卓・spotの機能 | straddleを含める。Preflopで最初に行動する席から始まるlive straddleと、その後のre-straddleの連続を扱う（第5節）。それ以外の位置から始まるstraddle（BTN straddle等）、seatごとのblind・ante上書き、P2のPreflop途中からの開始はv1に含めない |
| Q5 | 旧configの自動変換コマンド | 持たない。同梱の例と試験用configは移行時に書き換える |
| Q6 | P1の`memory = "auto"` | 物理メモリの80%を上限とし、solve開始前の見積りが超えればerror。明示した値で上限を変えられる（第11節） |
| Q7 | `checkdown`の意味 | 一致した手番のactorだけをx/f（call額0ならcheck、正ならfold）にする。両製品で共通（第9節） |
| Q8 | P1でのPreflop rule | 受け付けて保持し、効果が無いことをwarningで示す（第9節）。削除済みtree keyは保持しない |
| Q9 | rakeの丸め単位 | 正の整数chipを表す単位を受ける（第6節） |
| Q10 | 付録Bのその他の事項 | 記載の定めで確定する |
| Q11 | 丸めたrakeがpotを超える場合 | potの額とする（第6節） |
| Q12 | deriveのtreeと計算設定 | 既定でP2のtreeを引き継ぎ、Flop以降の`checkdown`を警告する。`--base`のfileから`[tree]`・`[solver]`・`[output]`・`[run]`を差し替えられ、baseの`[table]`・`[economics]`がP2と違えばerror（CLI reference） |
| Q13 | deriveで未訪問のnode×class | weight 0として除き、席ごとに警告する（CLI reference） |
| Q14 | deriveの実装時の細則（付録B） | 記載の定めで確定する |
| Q15 | 卓のchip単位と丸め（2026-10-30） | 1 BBあたりのchip数を`table.bb_chips`で指定する。1-3で$1 chipを使うと1 chipは1/3 BBなので、0.001 BBの倍数を要求する`chip_unit_bb`方式ではなく、この方式を選んだ。BBの額とsizeは`table.chip_rounding`で整数chipへ丸め、書いた額が変わればwarningを出す。省略した既定SBも丸める（第5節） |
| Q16 | 額の単位の書き方（2026-10-30） | 1つの量に1つのkeyとし、単位は値に書く。数値・接尾辞なし・`Nbb`はBB、`Nc`はchip。tree scriptのsize literalも接尾辞なしはBBで、pot比は`N%`。実効configの額は`Nc`、人が見る出力は表示表記（第5・9・13節） |

P2の計算と品質の境界は[P2規範](mw-preflop.jp.md)に従う。

## 付録B 実装時に定めた事項

次の事項は実装時に定め、利用者が確認した（2026-10-05のS1完了報告で付録AのQ7〜Q11、2026-10-06のM8完了報告でQ14）。

| 事項 | 定め | 規定先 |
|---|---|---|
| 暗黙のfold（第7節） | 賭けに直面しているplayerだけに起こる。call額が0のplayerの行動は書く | 第7節 |
| `spr`（第9節） | effective stack（actorと、手に残る相手の最大残stackの小さい方）÷ pot | 第9節・条件変数 |
| `cbet`・`donk`（第9節） | 直前のstreetの最後のaggressorで判定し、直前のstreetがcheckで回ればfalse | 第9節・条件変数 |
| P1のstack（第7・9節） | P1の木はeffective stack（2人の残stackの小さい方）を両者のstackとして組む。`a`はeffective stackまでのall-in、`N%stack`は`N%effective`と同じ値になる。payoffとICMは実際のstackで計算する | 第7・9節 |
| P1のEVの基準 | 旧P1と同じくspot開始時点を基準にし、chip EVでは2人のEVの和がpot − 期待rakeになる。BB単位で報告する。ICMの基準は、2人が残stackだけを持ちpotを除いた状態（foldしたplayerの最終stackとfieldを含む）のICM値 | 第7節、P1第3節 |
| P1のrake条件（第6節） | `flop_dealt`はtrue、`players_dealt`は卓の人数、`players_saw_flop`は2、`showdown`と`won_without_showdown`はterminalごとに判定する | 第6節 |
| 停止目標（第10節） | P1は`NashConv / 2`、P2は`NashConv / 席数`が目標以下のときに止める | 第10節 |
| `squeeze`・`in_position_to_last_aggressor`（第9節） | Postflopでは常にfalse。P1でlineから導出する値も同じ | 第9節・条件変数 |
| P1でのPreflop rule（第9節） | Preflopのruleを受け付け、効果を持たない。正規化でも残す。Preflop ruleがあればwarningを出す（Q8） | 第9節・size literal |
| `line`が空で`board`だけがある（第3節） | Preflopが閉じていないため、board枚数の不一致として`NLH004` | 第3節 |
| 全順位が同額の`payouts`（第6節） | `NLH003` | 第6節 |
| 実効configの書き方（第13節） | 節内のkeyは本書の記載順、positionは第5節の表の順。全員のstackが等しければ単一stack、異なれば全positionを書く。時間とmemoryは割り切れる最大の単位（`12h`、`15m`、`6GiB`）。空の表は書かない | 第13節 |
| treeのscriptの意味（第9節） | menu編集の各effectは両製品で同じである。P1でもfold・check・callを対象にできる。最終menuが空のnodeは`NLH003`（旧P1の非攻撃actionへの自動復帰は無い） | 第9節・effectと合法性 |
| `checkdown`（第9節） | 一致した手番のmenuをx/fの1つにする。P2はx/fだけが残った手番を木から省略して自動で適用する（Q7） | 第9節・effectと合法性 |
| rakeの丸め単位（第6節） | 正の整数chipを表す単位へ丸めてからcapで制限する。既定は1 chip、capは単位の倍数でなくてよい | 第6節 |
| chip額面と正規化 | `bb_chips`・`chip_rounding`を常に出力し、額のkeyとlineの額は`Nc`で書く（Q16） | 第5・13節 |
| split potの端数 | 勝者資格の同じ拠出層は合算してから、P1はOOP、P2はbuttonの次の席から時計回りの勝者順に余りを配る | 第5節 |
| 単位がpotより粗い場合（第6節） | 丸めた額がpotを超えればpotの額とする（Q11） | 第6節 |
| `[meta]`（第4節） | 計算にもresume互換性にも使わない | 第4節 |
| P2の未使用rule計測（第9節） | `validate`は`--resources`の有無にかかわらず未検査を表示する。`solve` / `resume`もrule hitを測定しない | 第9節・未使用ruleの警告 |
| `config new`のflag | `--product p2\|p1`（既定`p2`）、`--template minimal\|full`（既定`minimal`）、`--out`を受ける。全templateは共通Input。`full`は同じ製品の`minimal`を正規化した実効configと同じsection・keyを持ち、節ごとの短いcommentを付ける。額とlineの額は実効configの`Nc`ではなく表示表記（第5節。既定`bb_chips = 1000`では`stack = 10`、`sb = 0.5`のBB数値）で書き、読み直すと同じchip額になる。P1は木のlabelに合うprofile例をcommentで付ける。既定の無い任意keyは省略する | 第13節・CLI規範 |
| deriveの強制x/f | P2の`checkdown`がdecision nodeなしで適用したcheck・foldは、lineの同じaction（暗黙のfoldを含む）と一致する（Q14） | CLI reference |
| deriveの未訪問警告 | 開始rangeにweightのあるclassだけを対象にする（Q14） | CLI reference |
| deriveでbaseに無い設定 | `[solver]`・`[output]`・`[run]`はP1の既定値とし、P2の値を持ち込まない（Q14） | CLI reference |
| deriveでmanifestが読めない | exit 3とし、run idを推測しない（Q14） | CLI reference |
