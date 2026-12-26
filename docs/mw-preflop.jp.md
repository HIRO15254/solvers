# NLH Multiway Preflop Solver（P2）計算・成果物 規範仕様

入力は[共通Input規範](nlh-input-v1.jp.md)、コマンドとflagは[CLI reference](cli-reference.jp.md)を参照する。
方式の決定は[P2方式の再設計計画](plans/p2-method-redesign.jp.md)、設定と部品の一覧は[棚卸し](research/2026-12-17-p2-surface-inventory.jp.md)にある。

## 1. 契約の境界

2〜9人のNLH Preflop rootを解き、Preflopの平均戦略を169 hand classで保存する。cash chip EVとtournament ICMに対応する。Postflopを独立したmultiway開始spotとして解いたり、3人以上のPostflop戦略を出力したりするものではない。

木は`[tree]`の`script`で決める。raise回数に構造上の上限はない。上限を設けるときは、raise候補を作るruleの後に`preflop when aggressions >= 4 { remove raise }`などを書く。それ以外にもstackとNLHの合法性で制限され、short all-inでraise権が再開していなければscriptでもraiseを作れない。

`jam raise > 33.333%stack`は、その時点のmenuのraise候補のうち到達額が閾値を超えるものだけをall-inに置き換える。閾値はactorのそのstreetでのwager＋残stack（Preflopではhand開始stack − ante）の33.333%を、`table.chip_rounding`で整数chipへ丸めた額である。閾値を最小raiseへ引き上げたり、stackで打ち切ったりはしない。候補を足さず、その時点のmenuにある候補だけを置き換えるので、sizeを足すruleの後に置く。

`preflop { merge raise within 0.5bb }`のように、近いraiseの到達額をまとめる。大きい候補から順に、直前に残した候補との差が幅以下のものを削除する。幅は`N%`（現在pot＋実際に払えるcall額に対する比率）、`N`または`Nbb`、`Nc`、`N%stack`、`N%effective`で指定できる。計算した幅は`table.chip_rounding`で整数chipへ丸める。

`checkdown`は一致した手番のmenuを、call額がなければcheck、あればfoldの1つにする。全ruleの適用後もその行動だけが残る手番では、decision nodeを作らず自動で適用する。ruleの詳細は[共通Input第9節](nlh-input-v1.jp.md#effectと合法性)に従う。

`solver.kind = "range-vector"` / `"single-hand"`は`NLH003: solver.kind: range-vector and single-hand were removed; omit solver.kind or set it to trunk, and re-solve`で拒否する。これらに固有のkey（一覧は[共通Input第13節](nlh-input-v1.jp.md#13-正規化診断error)の移行の表）と、`tree.allin_threshold`・`[tree.max_aggressive_actions]`・`tree.preflop_reraise_jam_above_stack`は未知keyの`NLH002`となる。`solver.kind`を省略するか`"trunk"`にし、該当keyを削除して解き直す。treeの制限は必要なstreetの`remove raise`や`jam raise`で書き、例えば再raiseだけに適用するなら他のPreflop ruleの後に`preflop when aggressions >= 1 { jam raise > 33.333%stack }`を置く。

## 2. 計算の決まり

開始rangeは169 class単位で扱う。`AhKh`などの指定で同じclass内のcombo weightが異なる場合は、未指定のcomboも含めた平均weightを使う。`validate`と`solve` / `resume`は該当する席とclassを標準エラーに警告する。

次は製品の決まりで、利用者は変えられない。`[solver.values]`の`two_way`と`four_plus`はkeyとして書けるが、表の値だけを受け付ける。ほかの項目には設定keyがない。

| 項目 | 決まり |
|---|---|
| Preflopの木 | 木の全nodeをたどるDCFR（古いregretと古い平均戦略の重みを割り引くCFR）で解く。正のregretの割引の指数alphaは1.5、正でないregretの指数betaは1.0、平均戦略の重みの指数gammaは2.0である。一緒に学習するPostflopの戦略では、betaだけ0にする |
| 2人でFlopに進んだ地点 | 続きの戦略をPreflopと一緒に学習する（`two_way = "joint"`）。賭けられない場合はそのままshowdownとする |
| 4人以上でFlopに進んだ地点 | 誰もそれ以上賭けないときの値を使う（`four_plus = "checkdown"`） |
| TurnとRiverの境界 | 続きをたどる（設定keyなし） |
| 一緒に学習する地点の手の組 | FlopとTurnの判断では、自分のrangeの中での順位（`buckets`）と、相手のrangeに対するequity（`levels`）を、そこまでに配られたcardと重ならないcomboの中で数える。まだ配られていないcardは、手の組に影響しない。手そのものの強さの表（EHS²。残りのcardを配ったときの、無作為な相手の手に対する勝率の2乗の平均）は、streetごとに128のbucketである |
| 内部の標本 | 4人以上が残るshowdownは、terminal・席・classごとに配りを抜き取って数える。学習では256回（相手がそのterminalへ来る重みが小さいほど減らし、最小16回）、評価では2048回である。3人のshowdownの表（T3）は、classの3つ組ごとに4096回の配りで作る。2人のshowdownの表（T2）は全boardを数える。一緒に学習する地点のboardは、学習では全boardを並べた上で等間隔に、評価では無作為に取る |

以下、2人でFlopに進んだ地点を「一緒に学習する地点」と呼ぶ。手の組の決め方は、checkpointの識別情報に入る。決め方の違うcheckpointは、再開も再評価もできない（[第6節](#6-checkpointとmwsol)）。

### 設定

設定key、製品の既定値、受け付ける値は[入力規範](nlh-input-v1.jp.md#p2multiway-preflop)に従う。計算に関わる設定は次の4組である。

| 組 | 決めること |
|---|---|
| `solver.bunching` | foldした席のcardをmodelに入れるか（[第4節](#4-foldした席のcardbunching)） |
| `solver.stop` | iterationの予算、評価の間隔、停止目標 |
| `solver.leaves` | 一緒に学習する地点の手のまとめ方、board数、passの数 |
| `solver.values` | Flopに進んだ地点の値の出し方（人数別） |

3人でFlopに進んだ地点は、既定の`three_way = "solve"`では、最終passで3人のPostflopの木を解き、手ごとの値の表を更新する。第一pass、`"checkdown"`を指定した場合、表に値がない手では、誰もそれ以上賭けないときの値を使う。3人の木は`[tree] script`のうち、`flop_players == 3`の地点に一致するruleで決まる。scriptを省略するとbetもraiseもなく、ひな形の50% potのbetは書かれたruleによる。1手番8 action、または1地点200,000 nodeを超えると、計算の前に`NLH003`で拒否するので、scriptで木を小さくする（[入力規範](nlh-input-v1.jp.md#p2multiway-preflop)）。表は最終passのiteration 1と、`refresh_until`以下で`refresh_every`の倍数のiterationで更新し、それ以降は固定する。

一緒に学習するPostflopの判断があり、`leaf_groups = "own"`（既定）のときは、2つのpassで解く。第一passは`leaf_groups = "none"`と同じ手の組で解き、Preflopの平均戦略（class profile）を`pass1.profile.json`としてrun directoryに保存する。最終passは、そのprofileから地点ごとにFlopの組を作り直し、最初から解く。それ以外のときはpassは1つで、それを最終passと呼ぶ。checkpointはpassを識別し、resumeは保存されたpassから続ける。showdownの表（T2・T3）と強さの表（EHS²）はcacheから読み、無ければ作る。cache pathはconfigに書かない。

## 3. 評価と品質の意味

主指標は、Flopから先の値を固定したうえで、各席がPreflopの戦略だけを最善に変えたときに増える利得`g_i`と、その全席の和`NashConv = Σ g_i`である。一緒に学習する地点ではPostflop平均戦略を、解き直す地点では保存した値の表を固定する。補助指標は2つある。`held`は、評価のboardを半分に分け、片方で選んだ最善の打ち方をもう片方で採点した利得である。`auxiliary`は、一緒に学習する地点のPostflopでも、その席が最後までのboardを知って最善に打つとしたときの利得で、実際に取れる利得より大きく出る。値の出し方が異なる解は比較できない。

停止目標を指定した場合は、`NashConv / 席数`が目標以下になった評価で止まる。2席ではP1と同じ式になる。
cashは`Nbb`または`N%pot`、tournamentは`Nprizes`または`N%prizes`で指定する。
`%pot`の基準は、すでに置かれたblind、ante、straddleの合計である。

- `NashConv`は、同じ入力と設定の中で、解がどこまで収束したかの目安である。精度の証拠ではない。
- 3人以上の卓、rakeのあるcash、ICMは、2人の零和gameではない。そのため、この値をexploitabilityとは呼ばず、賞金単位の値をchip potの%にも換算しない。
- 抽象化・有限tree・samplingの誤差はこの測定に含まれず、Nash/GTO保証ではない。
- 3人の表の値には、標本による揺れと、更新時点からのrangeのずれが残る。製品の既定設定での精度と所要時間は未測定である。
- pairの過小プレイは既知の品質上の注意点である。`[solver.leaves] hand`でpairを分けても（既定）、これが解消したことにはならない。
- 品質の根拠は、[方式の比べ](../experiments/p2-method-2026-10/trunk-solver/README.md)（Postflopに判断の無い木で、入力のゲームのNashConvが旧方式の約1/3〜1/5）と、[改善策の検証](../experiments/p2-verify-2026-11/README.md)の測定である。外部の解との比べは近さの目安であり、正しさの保証ではない。9人の卓の所要時間とmemoryは記録していない。

## 4. foldした席のcard（bunching）

`solver.bunching`（既定`true`）は、foldした席のcardによるbunchingを、chip EVでもICMでもモデルに入れる。

- 各foldで、その席がその線を取ったときに持っていそうなcardを見積もり、山から抜く。これにより、各terminalに至る確率、手に残った席のrangeとreach、2人のPreflop showdown（all-in）で来るboardのrankの出やすさを、その分だけ動かす。
- 3人以上が残る終わりでは、残った席の手を互いにcardを共有しない配りで数える。
- 1枚ずつの近似で、実際の配りとの一致を保証しない。一緒に学習する地点のPostflopで配るboardは、foldした席のcardで動かさない。
- ICMでは、foldした席も賞金の値を持つ。その席の値の重みは、その席自身のcardと、ほかのfoldした席が持っていそうなcardを山から抜いたうえで、ほかの全席がそのterminalに至る確率として数える。賞金そのものは、残った席の結果からterminalごとに一度求める（一緒に学習する地点では、配ったboardの上での、残った2席の手の平均）。foldした席がどのcardを持っていたかで、残った席の結果は変えない。2人のPreflop showdownのboardのrankの動きは、foldした席の賞金にも同じく入る。
- `bunching = false`では、foldした席のcardを山から抜かない。foldした席の値の重みでも、残った席どうしが同じcardを持たないという条件を入れない。
- `bunching = "ordered"`は全席の開始rangeが`random`（全combo・重み1）のcash専用。残った席の手と既知のboardを先に山から抜き、foldした席のうち実効combo数が少ない席から順に、各cardの残りの重みを更新する。最後のfoldで終わるときは、最後の2人の手をまとめて数える。複数人のfoldは近似で、全配札の列挙ではない。
- `"ordered"`では、2人のall-inのboardはrankごとの一次近似。2人で一緒に学習する地点では両者の手とboardを組にして重みを付ける。3人の解き直しでもfoldを考慮する。foldから手の情報が得られるとき、3人のcheckdownとall-inは4人以上と同じく配札を抜き取って評価する。計算時間・メモリ使用量が増え、少ない配札数では評価のぶれも大きくなる。通常設定のcheckpointからは切り替えず、別runで解く。
- どの設定でも`evaluate`・NashConvには近似誤差が残る。
- 2席のときはsolve・resume・evaluateでT3を作成・読込みしない。`bunching = true`は、3席以上なら残った席の手が重ならない配りで作ったT3を使い、席数によらずT2をboardのrankで分けた表を使う。設定は識別情報に入る。再開と再評価には、checkpointに保存した`bunching`の設定を使う。

## 5. 資源

`memory = "auto"`は物理RAMの80%を上限とする。見積りは、Preflopの木、action別の値（`output.action_ev = true`のとき）、一緒に学習するPostflopの学習state（第一passと最終passの大きい方）、評価用の`eval_boards`枚のboardと評価buffer、showdownの表（2席ではT2、3席以上ではT2・T3）と、一緒に学習するPostflopの判断があるときの強さの表（EHS²）、workerが同時に持つ学習bufferの合計である。これが上限を超えると、solveの前にexit 75で終わる。3人の解き直しが使う分は、この見積りに入っていない。約15.6 GiB、83分40秒（c7a.8xlarge、2000 iteration）は、以前の`r16g49q`（P2D11）の[研究測定](plans/p2-method-redesign.jp.md#34-l1のカード抽象化)であり、現行の既定設定の測定や性能保証ではない。

木は、rootを含む1本の経路を最大512 nodeとする。3人のFlopの木も対象である。基準値のcheckdownは、betを強制した木でも実際の合法手とは独立に求める。これを超える設定は`NLH003`（key `tree`）で断る。`validate`は、`--resources`が無くてもPreflopの木を作り、actionの無い手番（空のaction menu）と深さを検査する。

中断は、各passの最初のiterationに入る前、iterationの完了時、評価の後に確認する。3人の値の表の更新中も確認する。`run.max_time`は、iterationの完了時と評価の後に、累積時間と比べる。passの最初のiterationに入る前に比べるのは、そのpassを始めるまでの累積時間で、passの最初の評価（iteration 0）にかかった時間は入らない。初回評価だけで時間を超えた場合も通常は1回進むが、3人の値の表の初回更新中に上限に達すると0 iterationのまま停止することがある。`run.max_time`には学習中の評価時間を含むが、run全体をその時刻で強制終了する期限ではない。checkpointの書込み間隔はiteration境界で確認し、各passの停止時にも書く。

## 6. checkpointと`.mwsol`

| run directoryのfile | 内容 |
|---|---|
| `run.toml`、`manifest.json` | 実効configとrunの識別・状態 |
| `events.jsonl`、`progress.jsonl` | runのイベントと評価境界の進捗 |
| `checkpoint.mwckpt`、`run.json`、`solution.mwsol` | 再開用state、結果、閲覧用の解。solutionは最終passの出力である |
| `pass1.profile.json` | 一緒に学習する地点があり、`leaf_groups = "own"`で第一passから最終passへ進むときに保存するclass profile |
| `run.lock` | solve / resumeが更新前に取得し、process終了まで保持するOSの排他lock。fileが残っているだけでは再開を妨げない |

使用中のdirectoryへのin-place `resume`は`run directory <directory> is already locked (manifest pid <pid>)`を出し、runの内容を変更せずexit 1となる。`resume --out`は新しい空の出力先だけをlockし、使用中のsourceからもcheckpointを読み、sourceを書き換えず別runを作る。

eventsとprogressのreaderは改行のない最後の行を読み飛ばす。eventsの読取り位置は完了した行まで進む。再開時のwriterは改行のない末尾だけを切り捨て、完了した行とeventsのsequenceを保持して追記する。

`run.json`は既存fieldに加え、`kind = "mw-preflop"`、`gameKind = "mw-preflop"`、`configSchema = "solvers.nlh/v1"`を記録する。完了行のseat別指標は`ev_BTN`、`gain_BTN`のようにposition名で表示する。

`run.toml`と両成果物のmetadataに実効configを保存する。額のkeyとline中の額は整数chipの`Nc`、tree script本文はそのままである。`.mwsol`の木でもpot、stack、actionの額を整数chipで持ち、`bb_chips`を併記する。

**`.mwckpt` v11:** Preflopの学習state（現在戦略・regret・平均の累積など）、一緒に学習するPostflop地点のregretと平均の累積、3人の値の表、埋込みconfig、passとiteration、識別情報を保存する。最終passの再構成に必要な第一passのclass profileも埋め込む。game、学習設定・手のまとめ方・stateの配置、参照table、pass、第一pass profileが一致しない場合は再開できない。保存済みiterationより低い上限も指定できない。再開時は保存済みiterationと一致する評価だけを目標到達の判定に使う。

run directoryを渡した`resume`は、そのdirectoryの`run.toml`を読む。`run.toml`で変えてよいのは、`[run]`、`[meta]`、`solver.stop.max_iterations`、`solver.stop.target`だけである。この4つは`run.toml`の内容を使う。ほかのkeyがcheckpoint内のconfigと違うときは、違うkeyを示してexit 3で断り、directoryには何も書かない。比べる前に、両方のconfigを今のbinaryで正規化する。`.mwckpt`を直接渡したとき、またはdirectoryに`run.toml`が無いときは、checkpoint内のconfigを使う。`--out`を付けたときも元のdirectoryの`run.toml`を読み、元の`progress.jsonl`を新しいdirectoryへ写す。

flagでは、`--threads`、`--memory`、`--max-time`（累積時間の上限）、`--checkpoint-interval`、`--max-iterations`（最終passの上限）、`--stop-target`（第3節の単位付き）を上書きできる。flagは`run.toml`の値より優先する。上限が保存済みiterationより低いときは、`--max-iterations`または`solver.stop.max_iterations`の名前を示して`NLH003`で断る。同じiterationまで学習するならthread数やmemory上限を変えても学習結果は変わらない。

複数の停止理由が同時に当てはまるときは、`target-reached`、`max-iterations`、`cancelled`、`time-limit`の順に優先する。
キャンセルを時間上限より先にするのは、キャンセルで始めた評価の間に時間上限を過ぎても、キャンセルで止まったことが分かるようにするためである。
最初のキャンセルでは、反復か値の表の更新の区切りでcheckpointを保存してから、最後の評価を行う。
すでに評価中なら、その評価を最後まで行って使う。評価結果をcheckpointと`run.json`に保存する。
最終passなら、評価結果と、設定が有効な場合は`action_ev`を入れた解も保存する。
第一passでは解を保存しない。キャンセルで止まった評価は、再開時に繰り返さない。

checkpointは、一時fileに書いてから置き換える。置き換えに失敗したときは、約10秒のあいだ繰り返す。それでも、定期の保存または第一passの終わりの保存に失敗したときは、`warning: checkpoint save failed; will retry at the next interval: …`を表示して解き続ける。前のcheckpointは残り、次の間隔でもう一度保存する。最終passの終わりの保存に失敗したときは、`solution.mwsol`と`run.json`を書いたうえで、checkpointのpathを示してrunを失敗にする。

**`.mwsol` v10:** 実効configと識別情報、Preflopの木、手番の席のnode・class別の平均戦略、手番の席のclass別・action別の値（`output.action_ev = true`のとき。既定）、最終評価（計算できた場合）、各境界の値の出し方を保存する。Postflopの戦略、regret、再開用stateは持たない。solveが書く解は、判断nodeごとに169 classすべての行を持つ。開始rangeにないclassと、平均の累積が0のclassの行は、学習していない一様な確率である。開始rangeにないclassの行は、到達weightが0で、action別の値を持たない。形式としては行のないnode・classも許す。行がないことは、確率0や一様戦略を意味しない。照会での表し方は[第7節](#7-照会と単位)に従う。

action別の値（定義は[第7節](#7-照会と単位)）は、最終passの評価のたびに計算し、最後の評価の分だけを残す。保存するのは、その評価が最後のiterationのものであるときだけで、strategy blockごとにaction順のf32で持つ。`probability_encoding`には依らない。値を持つのは、全actionの値を定義できたblockだけである。最終評価がない解と、`output.action_ev = false`の解は、値を持たない。値を保存したかどうかはmetadataに記録し、`export summary`のJSONの`action_ev`で分かる。writerとreaderは、この記録と行の値の有無が食い違う解と、値があるのに最終評価がない解を拒否する。

`action_ev`の設定は、同じiterationまで学習したときの学習の中身、戦略、評価指標と、再開できるかを決めるgame・学習設定の識別情報を変えない。実効config、そのhash、checkpointに埋め込むconfigは変わる。値の計算の分だけ評価の時間が変わるので、`run.max_time`で止まるrunでは、完了するiterationの数が変わりうる。

`output.probability_encoding`は`u16`（既定）または`f32`である。`u16`は確率を正規化して65535倍し、切り捨てた残りを小数部の大きいactionから順に（同率ならaction順に）1ずつ配る。分子の合計を65535に揃える。これはsolutionの保存形式であり、学習時の精度とは別である。

`.mwsol`のindexは2 GiB以下、非圧縮metadataは4 GiB以下、非圧縮strategy blockは1件16 MiB以下、metadataとstrategy blockの非圧縮合計は64 GiB以下である。両成果物は一時fileに書いてatomicに置換する。`.mwsol` readerはmetadataを保持し、strategyを最大4096件ずつpageで読める。indexには各行にaction別の値があるかを記録する。単一nodeの照会では対象とその祖先の戦略だけを展開する。

| 読込対象外の版 | 診断（exit 3） |
|---|---|
| `.mwsol` v2〜v9 | `.mwsol version {found} is no longer supported; re-solve from the current configuration` |
| `.mwsol` v0・v1 | `unsupported .mwsol version {found} (expected 10..=10)` |
| `.mwckpt` v11未満 | `checkpoint version {found} is no longer supported; re-solve from the current configuration` |

読める版は`.mwsol` v10と`.mwckpt` v11のみである。ゲームの識別情報が変わったため、旧checkpointの続きからは再開できない。現行configから解き直す。

run directoryまたは`.mwckpt`を`evaluate`に渡すと、checkpointからPostflop平均と保存済みの表を復元して評価し、3人の木を解き直さない。このとき、run directoryの`solution.mwsol`は読まない。solutionが読み込めない版でも、configが現行でcheckpointがv11なら再評価できる。`--eval-boards`を上書きした場合は、変更後の枚数でメモリ上限を検査する。`.mwsol`を直接指定すると保存済みの最終評価だけを表示する。その指定で`--eval-boards`や`--seed`を使うと、run directoryまたはcheckpointを案内してエラーとなる。

## 7. 照会と単位

`export strategy`、`export ev`、`inspect`の戦略表では、開始rangeのweightが0のclassは`status = "not-in-range"`である。開始rangeにあり、戦略行があれば`visited`、行がなければ`unvisited`である。`visited`は戦略行の有無を示し、そのnodeでの到達weightが正とは限らない。`export ev`の手番でない席の`status`は`null`（CSVでは空欄）である。`browse`では、開始rangeにないclassを`combos`で`not-in-range`、戦略とEVのgridで`NIR`と表示する。

| 照会 | 報告内容・単位 |
|---|---|
| `export summary` | root pot（BB）、iteration、時間、node数など。JSONでは保存評価（cashはBB、ICMは賞金単位）も出す。`effective_stack`は`null` |
| `export tree` | public nodeのhistory、actor、legal actionと子node、pot（BB）、`stored`。手番がないnodeのactorは`null` |
| `export strategy` | 手番の席について、保存classの平均確率と到達weight（0..1）。そのclassの戦略がなければ行を出さず、到達weightが不明なら`null`。solveが書く解では全classの行が出て、開始rangeにないclassは一様な確率と到達weight 0の行になる（[第6節](#6-checkpointとmwsol)） |
| `export range` | 各席のclass別到達weight（0..1）。不明なweightは`null` |
| `export actions` | 手番の席のlegal actionと、classの到達量で加重した頻度（0..1）。正の到達量がない、または計算に必要な量や戦略が不明なら頻度は`null` |
| `export ev` | 各席のclass別到達weight（0..1）と、手番の席のnodeの値`ev`（class別）・action別の値`action_ev`（BBまたは賞金単位。定義は下）。不明なweightは`null`。手番でない席、値のないclass、値を保存していない解では、`ev`は`null`、`action_ev`は空配列 |
| `inspect --view node` / `summary` | `node`はsummary・node・戦略とrangeの13×13表、`summary`は保存評価と成果物の要約。potとstackはBB、評価はBBまたは賞金単位。手番がなければ戦略表は`null`（actor指定なしの場合） |
| `inspect --view strategy` / `range` | `strategy`は指定席（既定は手番）のclass別確率と到達weight。`range`は全席について、classの到達weight（`reach_weight`。class内の1 comboあたりの平均、0..1）と、既知の到達量の合計に占めるそのclassの割合（`normalized_weight`）。到達量は、到達weightにclassのcombo数を掛けた量である。未保存戦略は`unvisited` / `null`、到達量が不明な所と、合計が0で割合を出せない所は`null`。`strategy`のcellは、手番の席の`ev`と`action_ev`も持つ（値がなければ`null`） |
| `inspect --view ev` / `evaluate` | 保存済みの最終評価、またはcheckpointからの再評価（第6節）。席ごとの値と逸脱利得、NashConvと補助指標をBBまたは賞金単位で報告する。再評価はrootのみである。`inspect --view ev`は、入力とnodeで返すものが変わる。run directoryのrootでは、checkpointから再評価した結果だけを返す。`.mwsol`を直接指定したrootでは、保存済みの最終評価（`stored_evaluation`）と、手番の席のnodeの値`ev`・action別の値`action_ev`の表を返す。root以外のnodeでは、どちらを指定しても表だけを返し、`stored_evaluation`のkeyは無い。`.mwsol`に最終評価がなければ、`evaluate`はエラーとなり、`inspect --view ev`のrootは`stored_evaluation`と各classの値を`null`で返す |
| `browse` | 保存Preflopの対話閲覧。potとstackはBB、rangeは自席のactionで条件付けたclass内のcombo weightの合計。頻度は戦略と到達量が分かるclassに絞って到達量で加重する。未保存戦略は`unvisited`である。`ev`は保存済みroot評価（BBまたは賞金単位）と、手番の席のnodeの値（class別。保存されていれば）を表示する。実験用class-profile v1 JSONも読める。操作と対応する`--config`は[CLI reference](cli-reference.jp.md#solvers-browse)を参照 |
| `compare` | 保存classの共通・片側の件数、共通戦略の確率のL1差（共通行がなければ平均・最大とも`null`）、iteration差、両方の停止理由。JSONのkeyは`basis`、`shared_infosets`、`only_left`、`only_right`、`mean_strategy_l1`、`max_strategy_l1`、`iteration_delta`、`left_stop_status`、`right_stop_status` |
| `derive` | run directoryのsolution、Preflop line、Flop boardからP1用Inputを生成する。両席の開始combo weightに、その席がlineで取ったactionのclass別平均確率を掛ける。必要な戦略が未保存なら出力weightは0で、`null`にはしない。手順は[CLI reference](cli-reference.jp.md#solvers-derive)を参照 |

`export summary`と`inspect --view summary`は`utility_unit`（`BB`または`prizes`）を持ち、exportのCSVでは最後の列である。`export range`の列は`history,seat,class,weight`である。`export strategy`と`export ev`も、手の列を`class`とする。`inspect`の戦略とrangeの表は、各cellに`class`を持つ。
`--node all`は、action nodeだけを木の順（親が先、子はactionの順）で選ぶ。terminalは、nodeを名指しすれば選べる。`export summary`は`--node`を使わない。`run.json`の`evaluation.seats[]`も、seat indexに加えて`position`を持つ。checkpointから再評価した出力（run directoryの`inspect --view ev`と、run directoryまたは`.mwckpt`の`evaluate`）は`unit`を持つ。

nodeは`root`（空文字列も可）、履歴token（`r2.5c`など）、`/`区切りのaction labelまたは0始まりのindex、32桁の16進history keyで指定する。`export --node`は繰り返し指定でき、指定順に出力する。額は表示表記、接尾辞なしのBB、`Nbb`、`Nc`を受け付け、卓の丸め方式でchipにして照合する。木にないsizeへ近似しない。historyとaction labelは、`bb_chips`の素因数が2と5だけなら最短の接尾辞なしBB 10進数、そうでなければ`Nc`で額を表示する。

seat名はInputのseat順のposition名（`BTN`、`SB`、`BB`など）である。`inspect`の`node`と`strategy`では、`--actor`にposition名または0始まりのseat indexを指定できる。`ev`は手番の席の値を返す。`evaluate`の出力と`stored_evaluation`の`seats[].seat`は、0始まりのseat indexであり、`position`にposition名を持つ。
`class`は169種類の開始handのいずれかである。`weight`はclass内の全comboで割った平均であり、個別comboのweightは復元できない。後続nodeへの到達量はその席自身の過去actionだけで条件付けた量で、他席のactionやcard removalを反映した条件付き確率ではない。あるnodeで戦略がないこと自体は、そのnodeへの到達量が不明という意味ではない。

`summary`の`iterations`は両passの完了iteration合計、`wall_secs`は成果物に保存した累積の学習・評価時間（秒）、`pot`はroot potのBB値である。`nodes`はterminalを含むpublic state数、`stored_nodes`は保存strategy blockが1件以上あるaction node数である。`tree`の`stored`もそのnodeに保存blockが1件以上あることだけを示す。JSONの`null`はCSVでは空欄となり、計算値の0とは区別する。`decision`、`lock`、`--rest-of-street`、`--resolve-rivers`はP2では拒否する。

cash utilityはhand開始stackからの増減を卓のBBで割った値である。uncalled分をpotから除いて返し、残りのpotにrakeを適用する。tournament ICMはhand開始時のICM価値からの増減を賞金単位で表す。計算にはfoldした席とoutside fieldも含める。

action別の値`action_ev`は、Preflopの判断nodeで、あるclassを持つ手番の席がそのactionを選び、その後は自分を含む全席が保存された平均戦略に従うときの、その席の期待値である。単位と基準は最終評価の席ごとの値（`profile_ev`）と同じである。最終評価と同じ材料（評価用のboard、一緒に学習した地点のPostflop平均戦略、3人の値の表、`checkdown`の決まり）を使い、相手の手は最終評価と同じ重み（そのclassと両立する相手の手の重み。`bunching`ではfoldした席のcardの見積りも入る）で平均する。値は、actionごとに求める。そのactionの先にある各terminalの値に、そこへ至る重み（その席自身のその後の平均戦略の確率と、相手がそこへ来る重みの積）を掛けて足し、同じ重みの合計で割る。chip EVでは、foldの値は、その席がそれまでに出したchip（blindとanteを含む）の負数に一致する。nodeの値`ev`は、保存した確率で`action_ev`を平均した値（Σ 確率×`action_ev`）である。`action_ev`は、保存する前の平均戦略（f64）で計算する。保存する確率はf32で、既定ではさらにu16へ丸める。`ev`は、照会のたびに、この丸めた確率で計算する。そのため`ev`は、丸める前の確率での値と、丸めの分だけ違う。到達の重みが正でないaction、開始rangeにないclassでは値を定義せず、定義できないactionが1つでもあるnode・classには値を保存しない。

この値は、平均戦略どうしを当てた評価であり、その後を最善に打つときの値（best response）ではない。手のまとめ方と、3人以上のflopの扱いによる誤差は、最終評価と同じく含む。評価用のboardのsampleによるぶれも含む。classごとの値は、席全体の値より少ない組み合わせの平均なので、このぶれは席全体の値のぶれ以上になる。flopへ進む先を含むactionどうしの値の細かい差は、このぶれと区別できないことがある。`bunching`では、terminalごとの到達の重みが近似で、actionごとに重みの合計が少し違う。そのため、actionごとに割る上の決め方と、nodeごとに1つの重みで割る決め方は、わずかに違う値になる。`bunching = false`では両者は一致する（保存のときの丸めの分を除く）。同じ理由で、`bunching`では、rootの`ev`を開始rangeの重みで平均した値は、その席の`profile_ev`とわずかに違う。

`run.json`はpass、停止理由、完了iteration（合計と第一pass）、累積時間`wallSecs`、評価、utility単位、config hash、境界の値の出し方を記録する。`progress.jsonl`は評価境界ごとにpass、`iteration`（合計）、`phase_iteration`（pass内）、`elapsed_secs`、NashConvと補助指標、席ごとの値を記録する。累積時間はtableの読込みなどの学習前準備や最終solutionの出力時間を含まない。

## 8. 既定の根拠と品質境界

2人でFlopに進む地点の手の組は、P2D11の順位bucket 16・同梱49群・`draws,pairs`を引き継ぐ。P2D12に従い、最終passでは第一passのprofileから作った地点ごとの49群を使う。P2D14に従い、強さは相手のrangeに対するequityで各streetを4等分し、FlopのSPRが2.5以下の地点では2等分する。P2D15は、FlopとTurnでまだ配られていないcardを手の組の決定から除いた。学習用board数の既定は32のままである（[配布計画](plans/release-preflop.jp.md)のRP9）。これらの既定値は、資源の水準ごとの推奨設定や、戦略品質の保証ではない。

- [P2方式の再設計計画: Preflop trunkとleaf model](plans/p2-method-redesign.jp.md)
- [P2：3人以上のflopの直しの案（2026-12-10）](research/2026-12-10-p2-multiway-flop-fix.jp.md)
- [P2：Postflopの値を境界で切り、中身を差し替えられる形にする計画（2026-12-16）](research/2026-12-16-p2-value-boundaries.jp.md)
- [Preflop solverの改善策の検証（2026-11）](../experiments/p2-verify-2026-11/README.md)
