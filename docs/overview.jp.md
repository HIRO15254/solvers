# 全体の案内：何を入れ、何を計算し、何が出るか

更新: 2026-12-17。この文書は、全体を短く知るための案内である。正本ではない。細かい決まりは、各節の終わりに挙げた仕様書にあり、食い違うときは仕様書が正しい。急ぐときは、第1節と第7節だけで、全体の形が分かる。

ほかの文書は、2つの製品を短い名前で呼ぶ。この文書では、次の名前で書く。

| この文書での名前 | ほかの文書での名前 | 解くもの |
|---|---|---|
| Postflop solver | P1、HU Postflop | 2人が残ったFlop・Turn・Riverの局面 |
| Preflop solver | P2、Multiway Preflop | 2〜9人の卓のPreflop |

## 1. 全体の流れ

- No-Limit Hold'emの局面を1つ、fileに書いて渡すと、その局面の戦略と値を計算して保存する。
- 製品は2つあり、入力の形式は同じである。どちらが動くかは、書いた局面で決まる。
- Postflop solverは、近似なしで解く。Preflop solverは、Flopから先を近似で扱う。このため、結果がどこまで確かと言えるかが、2つで違う（第7節）。
- 計算の結果は、1つのdirectory（run directory）にまとまる。戦略と値は、照会のcommandか、browserの画面で読む。
- Preflop solverの解から、Postflop solverの入力を作れる（`derive`）。

```mermaid
flowchart LR
    I["入力のfile<br/>solvers.nlh/v1"] --> R{"書いた局面で<br/>製品が決まる"}
    R -->|"boardもlineも無い"| PRE["Preflop solver<br/>2〜9人のPreflop<br/>Flopから先は近似"]
    R -->|"boardがあり、2人が残る"| POST["Postflop solver<br/>2人のFlop・Turn・River<br/>近似なし"]
    PRE --> D["run directory<br/>設定、進み具合、解のfile"]
    POST --> D
    D --> Q["読む<br/>照会のcommand、browserの画面"]
    D -.->|"derive：Preflop solverの解から<br/>Postflop solverの入力を作る"| I
```

配布している版（0.2.1）に入っているのは、Postflop solverだけである。Preflop solverは、sourceからbuildすると使える。Preflop solverを入れた配布は、[計画](plans/release-preflop.jp.md)の途中である。

## 2. 入力

入力は、TOMLのfile 1つである。初めに`schema = "solvers.nlh/v1"`と書き、その下に節を並べる。

| 節 | 書くこと | 省いたとき |
|---|---|---|
| `[table]` | 人数（2〜9）、stack、small blind、ante、straddle | 省けない |
| `[economics]` | cashか、tournamentか。cashではrake、tournamentでは賞金と、ほかの卓に残っている人のstack | cashで、rakeなし |
| `[spot]` | どこから解くか。そこまでの行動（`line`）と、場のcard（`board`） | Preflopの初めから |
| `[ranges]` | 解き始める時点の、各席のrange | Preflop solverでは、全部のhand。Postflop solverでは、残る2人の分を省けない |
| `[tree]` | 各判断で選べるbetとraiseの大きさを決めるscript | betもraiseも無い木 |
| `[solver]` | 計算の設定（止める条件、近似の細かさなど）。書けるkeyは製品ごとに違う | 製品の既定 |
| `[run]` | thread数、memoryの上限、時間の上限、途中の状態を保存する間隔 | thread数は自動、memoryの上限は機械のmemoryの80%、時間の上限は無し、保存は15分ごと |
| `[output]` | 解のfileに何を入れるか | 製品の既定 |
| `[profile]` | Postflop solverだけ。戦略の一部の固定、行動への加点、頻度の目標 | 何も固定しない |
| `[meta]` | 名前と説明。計算に影響しない | なし |

どちらの製品が動くかは、`[spot]`で決まる。製品の名前は書かない。

| `[spot]`の書き方 | 動くもの |
|---|---|
| `board`も`line`も無い | Preflop solver |
| `board`があり、`line`でPreflopが終わって2人が残る | Postflop solver。`board`の枚数（3・4・5）で、Flop・Turn・Riverのどこから始めるかが決まる |
| それ以外（Preflopの途中から、3人以上が残るFlop以降など） | 解けない。errorになる |

入力の決まりは、次のとおりである。

- **額の単位。** 数値は、big blind（以下、BB）の数である。`"250c"`のように`c`を付けると、chipの枚数になる。scriptの中のpotに対する比は、`75%`と書く。1 BBが何chipかは、`table.bb_chips`（既定1000）で決める。
- **`line`。** `BTN r2.5, BB c`のように、席の名前と行動を並べる。foldは書かない。Preflopで、払う額があるのに書かれなかった席は、foldしたとみなす。
- **`[tree]`のscript。** 何も書かなければ、各判断の選択肢は、checkだけ（払う額があるときは、foldとcallだけ）である。betとraiseは、scriptの文で足す。`flop { replace bet [33%, 75%] }`は、Flopのbetを、potの33%と75%の2つにする。street、betとraiseの回数、potに対するstackの比などの条件で、場合を分けられる。
- **知らないkeyは、errorになる。** もう一方の製品のkeyと、廃止したkeyも、errorになる。黙って無視したり、近い値に直したりはしない。BBで書いた額がchipへの丸めで変わるときは、警告を出す。
- **実効config。** 既定値を全部書き出した形に直して、run directoryの`run.toml`に保存する。どの条件で解いたかを、あとから、このfileだけで確かめられる。
- **errorの番号。** `NLH001`（schema）、`NLH002`（keyと型）、`NLH003`（値）、`NLH004`（`line`）、`NLH005`（対象外の局面）。

詳しくは、[入力の仕様](nlh-input-v1.jp.md)にある（全体は第2節、製品の決まり方は第3節、scriptは第9節、errorの番号は第13節）。書く手順は、[手引き](user-guide.jp.md)の第2節にある。

## 3. Postflop solver

**解くもの。** Preflopが終わって2人が残った局面を、Flop・Turn・Riverのどれかの初めから解く。卓は2〜9人でよい。foldした席が出したchipは、potに残る。

**計算のしかた。**

- handは、2枚の組（最大1,326通り）のまま、1つずつ計算する。handをまとめる近似も、betの大きさをまとめる近似も、しない。TurnとRiverで、suitを入れ替えただけの配り方は、結果を変えずに1つにまとめる（既定）。
- 戦略を少しずつ直す反復（CFRと呼ぶ方法。既定は、その一種のDCFR）で、平均の戦略を作る。
- 木は、2人の残りのstackの小さいほうで作る。値には、実際のstackを使う。
- 開始rangeで重みが0のhandは、計算にも、保存にも、出力にも入らない。
- foldした席が持っていたcardの影響は、計算しない。

**良さの数字。**

- 席ごとに、「相手の戦略はそのままで、自分だけが最善の戦略に変えたら、値がいくら増えるか」を、同じ木の上で、近似なしに計算する。`explP0`が先に行動する席、`explP1`が後の席の分で、2つの和が`nashConv`である。
- rakeなしのcashでは、`nashConv / 2`をexploitabilityと呼ぶ。0に近いほど、均衡に近い。
- rakeあり、tournament、行動への加点がある設定では、2人の値の和が一定でない。同じ数字は出すが、exploitabilityとは呼ばず、0へ向かう保証も無い。
- 止める目標は、`solver.stop.target`に書く。`"0.3%pot"`は、開始potの0.3%である。既定の目標は無い。書かなければ、反復の上限（既定は100万回）か、時間の上限まで回る。上限で止まったことは、収束したことを意味しない。
- 開発では、開始potの0.1%以下に届くことを目安にしている（[製品定義](products.jp.md)の第6節）。
- この数字は、書いた木とrangeの中での話である。木に無い大きさで賭けられたときのことは、何も言わない。

**値の基準。** 値（期待値。以下、EV）は、局面の初めを基準にする。

- cashでは、「開始potから持ち帰る額 − 始まってから自分が入れた額」の期待値で、単位はBBである。2人の値の和は、「開始pot − rakeの期待値」になる。
- tournamentでは、stackを賞金の期待値に直して数える（ICMと呼ぶ計算。卓の全員と、ほかの卓に残っている人のstackを使う）。値は、「終わったときの賞金の期待値 − potを除いた今のstackでの賞金の期待値」で、単位は賞金である。

**打ち方の一部を決めて解く設定（`[profile]`）。**

| 設定 | すること |
|---|---|
| lock | ある判断の、あるhandの戦略を、全部または一部、決まった確率に固定する |
| incentive | ある行動の値に、加点する（cashだけ） |
| frequency | ある行動の頻度に、目標を置く（cashだけ。目標に届く保証は無い） |
| `freeze_upstream` | 解いてある解を基準にし、対象より前の判断をその解の戦略に固定して、対象から下だけを解き直す |

**保存するもの。** すべての判断の平均の戦略と、hand別の値を、`solution.sol`に保存する。`[output] solution_streets = "no-rivers"`にすると、Riverの戦略と値を保存しない。その部分は、読むときに解き直せる。解き直した値は、新しい計算であり、保存した値ではない。

**資源。** 解く前に、memoryの見積りを上限（既定は、機械のmemoryの80%）と比べ、超えると解かずに終わる。反復の途中の数を持つ精度（`solver.storage`）は、上限に収まるものを自動で選ぶ。

**出来ないこと。** 3人以上が残るFlop以降と、streetの途中からの開始は、解けない。

詳しくは、[Postflop solverの仕様](hu-postflop.jp.md)にある（値の基準は第3節、計算と止め方と`[profile]`は第4節、fileは第6・7節、品質と制限は第9節）。

## 4. Preflop solver

**解くもの。** 2〜9人の卓のPreflopを、初めから解く。cashとtournamentを扱う。Preflopの平均の戦略を、169種類のhand（`AA`、`AKs`、`AKo`のように、suitを区別しない分け方。以下、class）ごとに保存する。Flop以降の戦略は、出さない。

**計算のしかた。** Preflopの木は、Postflop solverと同じ種類の反復（DCFR）で解く。Flopへ進んだ先は、残った人数で扱いが違う。Flop以降でどう賭けられるかも、`[tree]`のscriptで決まる。

| Flopへ進んだ人数 | 扱い |
|---|---|
| 2人 | Flop以降の戦略を、handを組にまとめた近似の上で、Preflopと一緒に学習する |
| 3人 | 既定では、3人のFlop以降の木を解いて、handごとの値の表を作る。表は、学習の途中の決まった時点で作り直し、そのあとは固定する。`three_way = "checkdown"`にすると、4人以上と同じ扱いになる |
| 4人以上 | 誰もそれ以上賭けないとしたときの値を使う |

近似は、次の所にある。細かさは、`[solver.leaves]`と`[solver.values.solve]`で変えられる。

- **handの組。** 2人のFlop以降では、handを、自分のrangeの中での順位（既定16）と、相手のrangeに対する勝ちやすさ（既定4段）で組に分け、組ごとに戦略を持つ。drawの有無と、pairかどうかでも分ける。Flopの3枚も、49の組に分け、組ごとに戦略を持つ。
- **抜き取り。** boardは全部を数えず、抜き取って配る（既定は、学習の1反復に32、評価に1,024）。4人以上のshowdownと、3人の表も、抜き取りで数える。
- **foldした席のcard。** 既定（`bunching = true`）では、foldした席が持っていそうなcardを見積もって、山から抜く。1枚ずつの近似で、実際の配りと一致する保証は無い。

既定では、2回解く。1回目（既定1,000反復）の戦略から、地点ごとにFlopの組を作り直し、2回目（既定6,000反復）を初めから解く。保存する解は、2回目のものである。2人でFlopへ進んで賭けられる地点が無い木では、1回だけ解く。

**良さの数字。**

- 主な数字は、Flopから先を固定したうえで、各席がPreflopの戦略だけを最善に変えたら増える値である。全席の和を`NashConv`と呼ぶ。目標を指定した場合は、`NashConv / 席数`が目標以下になった評価で止まる。
- `NashConv`は、同じ入力と設定の中で、どこまで収束したかの目安である。精度の証拠ではない。handの組、有限の木、抜き取りによる誤差は、この数字に入らない。
- 補助の数字が2つある。`held`は、評価のboardを半分に分け、片方で選んだ最善の打ち方を、もう片方で採点した値である。`auxiliary`は、2人のFlop以降でも、その席が最後までのboardを知って最善に打つとしたときの値で、実際に取れる値より大きく出る。
- 3人以上の結果に、均衡である保証は無い。2人でも、handを組にまとめているので、元のgameの厳密な解ではない。
- 3人の表の値には、抜き取りによる揺れと、作り直した時点からのrangeのずれが残る。既定の設定での精度と時間は、まだ測っていない。
- 仕様書は、「pairの過小プレイ」を、知られている注意点に挙げている。

**値の基準。** Postflop solverとは、基準が違う。

- cashでは、handの初めのstack（blindとanteを出す前）からの増減で、単位はBBである。全席の値の和は、定義の上では「−rakeの期待値」になる。foldした席のcardの近似を入れると、和はこの値からわずかにずれる。
- tournamentでは、handの初めの賞金の期待値からの増減で、単位は賞金である。foldした席と、ほかの卓に残っている人も、計算に入る。

**保存するもの（`solution.mwsol`）。**

- Preflopの木と、各判断での、手番の席のclass別の平均の戦略。
- 行動ごとの値（`action_ev`。既定で入り、`[output] action_ev = false`で省ける）。あるclassを持つ手番の席がその行動を選び、そのあとは全員が保存した平均の戦略どおりに打つときの、その席のEVである。そのあとを最善に打つときの値ではない。判断の値（`ev`）は、これを戦略の確率で平均したものである。
- 最後の評価（席ごとの値、`NashConv`、補助の数字）。

**資源。**

- 解く前に、memoryの見積りを上限（既定は、機械のmemoryの80%）と比べ、超えると解かずに終わる。3人の解き直しが使う分は、見積りに入っていない。
- 木はrootを含む各経路が512 nodeを超えると`NLH003`で拒否する。必要に応じてscriptでraiseの回数を制限する。
- 初めて解くときは、showdownの表などを作ってcacheに置く。その分の時間と、diskの空きが要る。
- 仕様書にある参考の測定は、3人を`checkdown`にした推奨の設定で、2,000反復に、memoryが約15.6 GiB、時間が83分40秒である（c7a.8xlargeという機械）。木と機械で変わり、性能の保証ではない。

**出来ないこと。** Preflopの途中から解くことと、Flop以降の戦略を出すことは、出来ない。Flop以降の戦略が要るときは、`derive`でPostflop solverの入力を作り、そちらで解く（2人が残る局面だけ）。

詳しくは、[Preflop solverの仕様](mw-preflop.jp.md)にある（計算の決まりは第2節、良さの数字は第3節、foldした席のcardは第4節、資源は第5節、fileは第6節、照会と値の定義は第7節）。設定のkeyは、[入力の仕様](nlh-input-v1.jp.md)の第10節にある。

## 5. 出てくるものと、読み方

解いた結果は、`solve`の`--out`に書いたdirectory（run directory）に入る。

| file | 中身 |
|---|---|
| `run.toml` | 実効config |
| `manifest.json` | runの識別と状態 |
| `progress.jsonl` | 評価のたびの、反復の数、時間、良さの数字 |
| `events.jsonl` | 状態の変化、途中の保存、停止の記録 |
| `run.json` | 終わったときのまとめ（反復の数、時間、値、良さの数字） |
| `checkpoint.ckpt`、`checkpoint.mwckpt` | 再開するための状態。前がPostflop solver、後がPreflop solverのもの |
| `solution.sol`、`solution.mwsol` | 読むための解。同上 |

解は、次のcommandで読む。

| command | 使える製品 | すること |
|---|---|---|
| `export` | 両方 | 解のfileから、表をJSONかCSVで出す。表は、`summary`（まとめ）、`tree`（木）、`actions`（行動の頻度）、`strategy`（handごとの戦略）、`range`（各席のrange）、`ev`（値） |
| `inspect` | 両方 | Postflop solverでは、解を開いて、対話で木をたどる。Preflop solverでは、`--node`と`--view`で選んだ判断の表を出す |
| `browse` | Preflop solver | 解を開いて、対話で木をたどる |
| `report` | Postflop solver | boardを並べて、それぞれを解き、初めの判断のまとめをCSVにする |
| `compare` | 両方 | 同じ製品の2つの解の、戦略の違いを出す |
| `evaluate` | Preflop solver | 解のfileを渡すと、保存した評価を表示する。run directoryを渡すと、再開するための状態から評価し直す |
| `derive` | Preflop solver | 解と、`line`と、Flopの3枚から、Postflop solverの入力を作る。`line`の行動と額は、解の木にあるものと同じでなければならない |

読むときに、間違えやすい点がある。

- **判断は、そこまでの行動で指す。** `--node root`は初めの判断である。Preflop solverの解で、`--node r2.5c`は「2.5 BBへのraiseに、次の席がcallしたあと」の判断である。
- **値の基準は、製品で違う。** Postflop solverは局面の初め、Preflop solverはhandの初めが基準である（第3節と第4節）。2つの製品の値を、そのまま比べてはいけない。
- **無い値は、0ではない。** 保存していない値は、JSONでは`null`、CSVでは空欄になる。
- **Postflop solverは、開始rangeで重みが0のhandを出さない。**
- **手の列は、製品で違う。** `export`でPostflop solverは個別の2枚を`combo`に出し、Preflop solverは開始handの種類を`class`に出す。`history`や`weight`などの列名は共通である。Preflop solverの`inspect`の表も`class`を使う。
- **Preflop solverの重みは、classの中の平均である。** 個別の2枚の組の重みは、分からない。ある判断へ来る重みは、その席自身のそれまでの行動だけで決めた量で、ほかの席の行動と、cardの重なりは入っていない。
- **Preflop solverの解は、開始rangeに無いclassにも行を持つ。** その行は、均等な確率で、来る重みが0で、値を持たない。学習した戦略ではない。

## 6. 動かし方

commandは`solvers`の1つで、次の順に使う。flagの全部は、[commandの一覧](cli-reference.jp.md)にある。

| 順 | command | すること |
|---|---|---|
| 1 | `solvers config new` | 入力のひな形を出す |
| 2 | `solvers validate FILE` | 入力を検査し、どちらの製品が動くか、開始のpotとstack、警告を表示する。`--resources`を付けると、木の大きさとmemoryの見積りも出す |
| 3 | `solvers solve FILE --out DIR` | 解く。`DIR`は、毎回新しい場所にする |
| 4 | `solvers status DIR`、`solvers watch DIR` | 進み具合を見る |
| 5 | `solvers resume DIR` | 止まったrunを、続きから解く |
| 6 | 第5節のcommand | 読む |

- **そのほかのcommand。** `solvers line`は、`line`を1手ずつ再生して、次に書ける行動を示す。`solvers tree`は、解く前に木を見る（Postflop solverだけ）。`solvers relock`は、Postflop solverの解を元に、`[profile]`を変えて解き直す。
- **止め方。** Ctrl-Cの1回目は、区切りのよい所で止まり、再開するための状態を保存する。2回目は、すぐに終わる。
- **止まる理由。** 目標に届いた（`target-reached`）、反復の上限（`max-iterations`）、時間の上限（`time-limit`）、取り消し（`cancelled`）の4つである。上限で止まったことは、目標に届いたことを意味しない。
- **終わりの番号。** 0は成功（上限で止まった場合も0）、2は入力のerror、3は壊れたfileか版の合わないfile、75はmemoryなどの資源の上限、130はCtrl-Cでの停止、1はそのほかの失敗である。
- **版の合わないfile。** 対応していない古い版の解と、再開するための状態は、読めない。自動の変換は無い。今の入力から解き直す。
- **browserの画面。** `solversd`というもう1つのprogramが、`solvers`を子のprocessとして動かし、順番待ちと、HTTPの窓口を受け持つ。画面は、その窓口を使い、入力の編集（Setup）、runの一覧と進み具合（Runs）、結果（Results）を持つ。Setupが編集するのは、Postflop solverの入力である。Preflop solverを画面で扱えるようにする作業は、[配布の計画](plans/release-preflop.jp.md)の手順9にある。

使う手順は、[手引き](user-guide.jp.md)にある（解くのは第4節、止めると再開は第5節、読むのは第6節、`solversd`と画面は第7節、errorへの対処は第8節）。

## 7. 保証することと、しないこと

| | Postflop solver | Preflop solver |
|---|---|---|
| 近似 | 無い（書いた木とrangeの中で） | ある（handの組、抜き取り、3人以上のFlop以降、foldした席のcard） |
| 良さの数字が測るもの | 木の全体で、各席が自分だけ最善の戦略に変えたら増える値 | Flopから先を固定して、各席がPreflopの戦略だけを最善に変えたら増える値。近似の誤差は入らない |
| 均衡について言えること | rakeなしのcashでは、数字が0に近いほど均衡に近い。理論の上では、反復を重ねると0へ向かう。rakeあり、tournament、加点ありでは、0へ向かう保証が無い | 3人以上では、均衡である保証が無い。2人でも、handを組にまとめているので、元のgameの厳密な解ではない |
| 木に無い賭け方 | 何も言わない | 何も言わない |
| 確かめ方 | 独立に書いた参照用の実装との突き合わせ、保存の前後の値の一致、外の解との同じ条件での比較（Flopから始まる6つの局面） | 全体の戦略の品質は、まだ認定していない。小さいgameや外の解との比較を、全部の局面への保証とみなさない |

確かめ方の元は、[製品定義](products.jp.md)の第4節と第5節の「品質」である。Preflop solverの検証の記録は、[検証のまとめ](../experiments/p2-verify-2026-11/README.md)にある。

## 8. どの文書に何があるか

| 知りたいこと | 文書 |
|---|---|
| 製品の目的、範囲、決めたことの一覧 | [製品定義](products.jp.md) |
| 入力のkeyの意味と既定 | [入力の仕様](nlh-input-v1.jp.md) |
| 計算の決まり、fileの中身、値の定義 | [Postflop solverの仕様](hu-postflop.jp.md)、[Preflop solverの仕様](mw-preflop.jp.md) |
| commandとflag、終わりの番号、`solversd`の窓口 | [commandの一覧](cli-reference.jp.md) |
| 使う手順と、errorへの対処 | [手引き](user-guide.jp.md) |
| codeの構造 | [solverの構造](architecture.md)、[commandと`solversd`と画面の構造](app-architecture.md) |
| 既定の値の根拠と、実験の記録 | [実験の索引](../experiments/README.md) |
| 配布までの手順 | [Preflop solverを入れた配布の計画](plans/release-preflop.jp.md) |
| 今の作業の状態 | Linear（入口は[管理先の案内](status.jp.md)）。文書には書かない |

ほかの文書を読むときは、次の言葉が出てくる。

| 言葉 | 意味 |
|---|---|
| P1、P2 | Postflop solver、Preflop solver |
| trunk | Preflop solverが解く、Preflopの木 |
| leaf、leaf model | Flopへ進んだ先の値の出し方（第4節の表） |
| checkdown | 誰もそれ以上賭けないとすること |
| class、combo | 169種類のhand、2枚の組（1,326通り） |
| bunching | foldした席のcardの偏りを、計算に入れること |
| pass | Preflop solverが解く1回分。1回目が第一pass、最後が最終pass |
| OOP、IP | Flop以降で、先に行動する席、後に行動する席 |
| SPR | potに対する、残りのstackの比 |
| ICM | tournamentで、stackを賞金の期待値に直す計算 |
| NashConv | 各席が自分だけ最善の戦略に変えたら増える値を、全席で足したもの |
| exploitability | 2人で、値の和が一定のgameでの、NashConvの半分 |
| run directory | 1回の計算の入力、進み具合、結果が入るdirectory |
| 実効config | 既定値を全部書き出した入力。`run.toml`に保存される |
