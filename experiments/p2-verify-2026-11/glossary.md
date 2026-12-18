# 用語の説明

この検証の文書で使う言葉を、短く説明する。

木、卓、製品、決め方、方策、判断などの名前と、略語のまま使う言葉は、台帳（[`terms.json`](terms.json)）にまとめてある。下の[名前](#名前)から後ろは、台帳から作った表で、手で直さない。

- 名前を変えるときは、台帳と全部の文書を一度に直す：`python tools/doc_terms.py experiments/p2-verify-2026-11/terms.json rename 今の名前 新しい名前`。文書の文、見出しと、その見出しへのlink、この表が変わる。code span、link先、file名、`results/*.md`の表は変えない。
- 古い名前、使わない記号、台帳に無い略語が残っていないかは、`python tools/doc_terms.py experiments/p2-verify-2026-11/terms.json check`で調べる。
- 自分で作った略語（英字と数字の記号、1文字の記号）は使わない。一般的な略語は使ってよい。Stepのような順番の呼び名は、計画の文書の中だけで、目的を書いて一時的に使う。

段、leaf、line、帯、sizeの差、条件の木などの言葉は、前の作業の[用語](../p2-abstraction-2026-11/glossary.md)にある。

## 検証の名前

| 言葉 | 意味 |
|---|---|
| 精度の見直し | 2026-11-27に行った、Preflop solverの精度の評価と方策の洗い出し。独立な2つの評価を1つにまとめた |
| 本線 | 2026-11-28からの進め方。精度の見直しで挙げた6つの方策を順に進める（判断「検証の進め方」） |
| 監査 | 採用済みの手法の見直し（2026-11-17）。組の決め方の比べ直しの根拠 |

## seedの入れ替えの検証

| 言葉 | 意味 |
|---|---|
| seedの対 | 設定が同じで、乱数のseedだけが違う2つの解 |
| クロスプレイ | ある席の戦略だけを別の解のものに入れ替えて、各席の値を測ること |
| 入れ替えの深さ | 戦略の距離だけを見る、Preflopだけを入れ替える、leafを解き直す、Postflopの戦略も入れ替える、の4つ |
| dev、ext | devは、自分だけ入れ替えたときの自分の値の変化。extは、ほかの席の値への影響 |
| 判断に届く誤差 | Preflopの判断で、最善と次善が入れ替わる大きさの誤差 |
| gap | ある判断での、最善と次善のEVの差 |
| `s_seed`、`s_seed_bin` | seedによるEVのゆれの大きさ。`s_seed`はgroupごとのRMSで、実測に合わなかった。`s_seed_bin`はgapの区分ごとの頑健な推定で、この検証で足した |

## 6人の決勝卓での外部の解との比べとleaf

| 言葉 | 意味 |
|---|---|
| node | Preflopの1つの判断点。6-max Tournament ICM Preflop Asymmetric Generalの外部の解が示すnodeは188ある |
| group | nodeの分け方。open、vs open、vs 3-bet+、vs all-in、cold callの後、limpの後の6つ |
| 戦略の距離 | nodeごとに、classごとのtotal variation（TV）を外部の解のrangeで平均した量 |
| 自分の動き | 2回目のpassの1000 iterationの解と最後の解の間の、同じ定義の距離。外部の解との距離を読む物差しにする |
| cold call | raiseに対して、まだ賭けていない席がcallすること |
| checkdown | flop以降は誰も賭けないとして、showdownの値で終えること |
| 対照 | 原因の読みを確かめるために、同じ計算をする別の判断 |
| bunching | foldした席のcardが残りの山に与える偏り。外部の解は配って扱う。Preflopの部分は、2026-12-01（判断「補正の続き（既定の向き、狭いrange、boardの分、S3に残ったもの）」）から、chip EVでは近似して扱う（`[solver] bunching`、既定on。中身は下の`fold_cards`、`disjoint_hands`、`board_cards`）。ICMと、それより前の解は扱わない |
| 実際の配り方での採点（real、loose、model） | 解を、入力のgameの配り方（全員の手とboardが重ならない）で配って採点すること。realはその値、modelはsolverが見ている値である。looseは、hole cardだけを実際の配り方にして、boardにはfoldした席の札が出てよいとした値で、差を2つに分けるために使う |
| foldした席の札の補正 | bunchingを近似して入れる計算。ある席から見て他の席を1席ずつ順に見て、札ごとに「まだ山にある確率」を持ち、前の席が持っていそうな札の分を引いてから次の席の手を配る。初めは保存した解の上で測り（札の配り方を補正する方策の試し）、その後、solverに実験用のmode `fold_cards`として入れた。solverの中では、今のmodelの確率に掛ける係数として持ち、iterationの初めに作り直す。全部の手で始まらない席があるときは、線の確率を2つの山での配りの数の比として数える（判断「補正の続き（既定の向き、狭いrange、boardの分、S3に残ったもの）」の狭いrangeの形） |
| 相手同士の札の重なり（`disjoint_hands`） | 最後まで残った相手同士が、同じ札を持てないこと。今のmodelは、相手をheroの札だけを避けて1席ずつ別々に配るので、重なった配りも数える。これを直すmodeが`disjoint_hands`（`fold_cards`と一緒に使う）である。3人で残る所は、重ならない手の組だけを正確に数える。4人以上で残る所は、重なった標本を捨てる |
| boardの分（`board_cards`） | foldした席の札は、boardに出ない。今のmodelは、2人の手の勝ち負けを、2人の手以外の48枚からboardを引いた表で出すので、これを見ていない。その分の値の差。`fold_cards`と`disjoint_hands`は、hole cardの配り方だけを直すので、この分は残る。これを直すmodeが`board_cards`で、foldの後のrankごとの出やすさで、Preflopで2人が残るshowdownの値を1次の近似で動かす。flopの近似のboardと3人以上のshowdownには入れていない |
| fitted、gated | 実際の配り方に合わせて決めた、Preflopのclass単位の応じ方。別の配りで採点した得は、実際のgameで付け込める量の下限になる。`gated-zN`は、差が、SEに名前の数を掛けた値を超えた所だけ変える版 |
| held、auxiliary | 評価が出す補助の値。NashConvとは別の診断である。auxiliaryは、Postflopのleafでも最善応答の値を使ったときのgainの和 |
| 読み替え（転送） | 3人以上のflopのleafの値に、相手になる2人のleafでの「flopの近似の値 − checkdownの値」の平均を足すこと。実験用のmode `--l1-leaf3-transfer`（既定はoff） |
| g | 読み替えで足す量。2人のleafと席ごとに1つの数 |
| τ、τ_L | τは今の読み替えの量。τ_Lは、classごとの差を、3人以上のleafに届くrangeで平均し直した量 |
| 引きすぎ | 読み替えの後、callの値が外部の解より低くなり、3人以上でflopに進むlineが外部の解より少なくなったこと |
| `B.state`、`L.state` | S3に残した学習の状態。`B.state`は6人の決勝卓での外部の解との比べの最後の解、`L.state`はleafの解き直しの最後 |

## sizeを挟む方法の検証

| 言葉 | 意味 |
|---|---|
| （1,1）、（m,1）、（1,m）、（m,m） | flop以降の木。左が位置の悪い席（OOP）、右が位置の良い席（IP）のbetのmenu。1は1 size、mは1を含む複数size |
| 入れ子 | 片方のmenuが、もう片方のmenuを含むこと。挟む不等式の前提である |
| 挟む幅 | （m,1）と（1,m）の値から出る、\|v(m,m) − v(1,1)\|の上限 |
| 本当の差 | v(m,m) − v(1,1) |
| 区間 | 解の誤差を含めた値の幅。2人の最善応答のgainから作る |
| classごとの差 | 2つの木の値を、手のclassごとに比べた差。range全体の値の差より大きく出る |
| 記録の正解 | 前の作業でHU Postflop solverが解いた答え。目標は0.3% potで、時間の上限は3分だった |

## 組の決め方の比べ直し

| 言葉 | 意味 |
|---|---|
| 比べ直し | 固定の組に自分用の設定を選び直してから、製品の組の決め方と比べること |
| 中の順番 | 固定の組の選び直しと比べの中は、正解の解き直し、固定の組の選び直し、128 boardの比べ、16倍の段の順だった |
| 再現の段 | 固定の組の選び直しの最初に、今の設定を今のbuildで学習し、記録の診断と同じかを確かめる段 |
| prior | 組を決めるときのrangeに足す重み（`--l1-relative-prior`、単位はcombo）。今の設定は10 |

## 3人のflopを学習の中で解く方策

| 言葉 | 意味 |
|---|---|
| 3人の道具 | 3人のflop以降を粗く解く実験用の道具。betは1 size、raiseなし、streetごとに手を16の組に分ける。学習の中で3人のflopを解く形（`--l1-leaf3-transfer d`、既定はoff）が学習の中で使う |
| 共有の戦略 | 3人の道具が学ぶ戦略。同じ組に入った手は、どのclassの手でも同じ打ち方をする |
| 範囲の中・外 | ある席が、あるclassの手でそのleafまで来る確率（解の中の頻度）が、50%以上なら中、1%未満なら外、その間は境 |
| 自分だけの応じ方 | ある席だけが、相手2人の共有の戦略に対して、打ち方を得なほうへ変えたもの。classごと（そのclassの手を持つときだけ）と、席ごと（組の単位）がある |
| 得 | 自分だけの応じ方の値 − 共有の戦略の値。作るのに使わなかった配りで測る。確かな所だけ打ち方を変えるので、取れる量の下限である |
| check・foldの値 | flop以降は全部checkし、betにはfoldしたときの値。誰でも取れるので、classの値の下の目安になる |
| 2つを混ぜた値 | classの値を、「共有の戦略の値 ×（そのclassの重み ÷ その席のrangeで最も重いclassの重み）＋ 自分だけの応じ方の値 × 残り」にしたもの。範囲の外の手は自分だけの応じ方の値、範囲の中の重い手は共有の戦略の値になる。`--l1-leaf3-d-own N`（既定は0でoff）が表に入れる |
| flopの配り直し | 3人の道具の学習で、flopを無作為に選び、手とぶつかったらflopごと配り直すこと（`--l1-leaf3-d-dealt-flops true`、既定はfalse）。rangeが当たりやすいflopが、実際と同じだけ出にくくなる |
| どのflopにも共通の部分 | classの値の誤差のうち、flopで平均しても残る部分。表はclassの値を128枚のflopで平均するので、表に残る誤差はこの部分である |

## 費用と機械

| 言葉 | 意味 |
|---|---|
| Spot | AWSの、余った機械を安く借りる市場。途中で取り上げられることがある |
| 回収 | Spotの機械が途中で取り上げられること |
| 取りやすさの点数 | AWSが出すSpot placement score。低いzoneは回収されやすい |
| 手 | 上限を承認してもらう単位。額は手ごとに別で、互いに回せない |

<!-- doc-terms:begin: generated by tools/doc_terms.py from the registry; do not edit -->

## 名前

### 木

| 名前 | 意味 | 前の呼び名 |
|---|---|---|
| 8-max Tournament ICM Preflop Asymmetric 11bb General | 8人の決勝卓。利用者のノートの卓で、stackが不揃い、実効stackは約11bb。選択肢はGTO Wizardの決勝卓の解と同じ。ICMの主な物差しの候補（ICMの卓の選び方） |  |
| 8-max Tournament ICM Preflop Asymmetric 13bb General | 同じく、実効stackは約13bb。ICMの主な物差しの候補 |  |
| 8-max Tournament ICM Preflop Asymmetric 16bb General | 同じく、実効stackは約16bb。ICMの主な物差しの候補 |  |
| 8-max Tournament ICM Preflop Asymmetric 24bb General | 同じく、実効stackは約24bb。ICMの主な物差しの候補 |  |
| 8-max Tournament ICM Preflop Asymmetric 31bb General | 同じく、実効stackは約31bb。ICMの主な物差しの候補 |  |
| 8-max Tournament ICM Preflop Symmetric 15bb General | 8人の決勝卓で、全員15bb。確かめ用 |  |
| 8-max Tournament ICM Preflop Symmetric 25bb General | 8人の決勝卓で、全員25bb。確かめ用 |  |
| 8-max Tournament ChipEV Preflop Asymmetric 11bb General | ICMの同じ卓をchip EVで解く木。確かめ用 |  |
| 8-max Tournament ChipEV Preflop Asymmetric 13bb General | ICMの同じ卓をchip EVで解く木。確かめ用 |  |
| 8-max Tournament ChipEV Preflop Asymmetric 16bb General | ICMの同じ卓をchip EVで解く木。確かめ用 |  |
| 8-max Tournament ChipEV Preflop Asymmetric 24bb General | ICMの同じ卓をchip EVで解く木。確かめ用 |  |
| 8-max Tournament ChipEV Preflop Asymmetric 31bb General | ICMの同じ卓をchip EVで解く木。確かめ用 |  |
| 8-max Tournament ChipEV Preflop Symmetric 15bb General | 全員15bbの卓をchip EVで解く木。確かめ用 |  |
| 8-max Tournament ChipEV Preflop Symmetric 25bb General | 全員25bbの卓をchip EVで解く木。確かめ用 |  |
| 6-max Cash Preflop Symmetric 100bb Simple | 100bb cashの卓で、GTO Wizardの「Simple」と同じ選択肢の木。cold callもlimpも無い。外部の解は135 node。100bb cashの主な物差し | Simpleの木 |
| 6-max Cash Preflop Symmetric 100bb General | 100bb cashの卓で、GTO Wizardの「General」と同じ選択肢の木。BB以外の席もcold callできる。外部の解は144 node。3人以上のflopの扱いを変えたときの物差し | Generalの木、cashの参照の木、Gの木 |
| 6-max Tournament ICM Preflop Asymmetric General | 6人の決勝卓で、GTO WizardのICMの解と同じ条件・同じ選択肢の木。外部の解は188 node、賞金表は推定。確かめ用（新しくは解かない） | Wの木 |
| 6-max Tournament ICM Preflop Asymmetric Product | 6人の決勝卓（自前の条件）を、製品の選択肢の規則で作った木。外部の解は無い。全体は解かず、lineの元としてだけ使う | K6の木 |
| 6-max Cash Preflop Asymmetric Product | stackが不揃いのcashの卓を、製品の選択肢の規則で作った木。外部の解は無い。全体は解かず、lineの元としてだけ使う | K3の木 |
| 6-max Cash Preflop Symmetric 100bb Product | 100bb cashの卓で、製品が既定で作る木。cold callはBBだけ。大半のnodeで外部の解と選択肢が合わない。製品の既定の選択肢を変えるときだけ解く | 製品の既定の木、K1の木 |
| 6-max Cash Preflop Symmetric 20bb Checkdown | 6人、全員20bbのcashで、flop以降は誰も賭けない値で終える木（`examples/bench/6max_20bb_checkdown.toml`）。Postflopの近似が無いので、札の配り方の誤差だけが見える。foldした席の札の補正を変えるときだけ使う | 小さい木 |
| 6-max Cash Preflop Symmetric 20bb Bench | 6人、全員20bbのcashで、Postflopあり（`examples/bench/6max_20bb.toml`）。もう使わない | 20bb・6人の木 |
| HU Cash Preflop Symmetric 20bb Bench | 2人、20bbのcashで、Postflopあり（`examples/bench/hu_20bb_postflop.toml`）。測る道具の確かめに使った。もう使わない | 20bb・2人の木 |
| HU Postflop 12 lines | 製品の大きさの木から選んだ、2人でflopに行く12本のline（100bb cashの卓から7本、stackが不揃いのcashの卓から2本、6人の決勝卓（自前の条件）から3本）。HU Postflop solverで解いた正解と比べ、flopの近似の誤差を測る。1本ずつは「木の名前 の 行動の並び」で呼ぶ | Postflopの正解12本 |

### 卓

| 名前 | 意味 | 前の呼び名 |
|---|---|---|
| 100bb cashの卓 | 6人、全員100bb、cash、rake 5%・上限4bb。製品の既定の卓 |  |
| stackが不揃いのcashの卓 | 6人のcashで、stackが席ごとに違う（UTG 100、HJ 60、CO 200、BTN 40、SB 150、BB 100） |  |
| 6人の決勝卓（自前の条件） | 6人のICMの決勝卓。stackはUTG 25、HJ 60、CO 15、BTN 40、SB 10、BB 20、賞金は上から40/25/15/10/6/4%。前の作業で決めた |  |

### 製品

| 名前 | 意味 | 前の呼び名 |
|---|---|---|
| HU Postflop solver | 2人のPostflopを解く製品 |  |
| Preflop solver | 3人以上のPreflopを解く製品。この検証の対象 |  |
| Preflopの部分 | Preflop solverのうち、Preflopを解く部分 |  |
| flopの近似 | Preflop solverが、2人でflopに行く所の値を出す近似。flopを数十枚選び、手を組に分けて、flop以降を学習の中で解く |  |
| 3人以上のflopをcheckdownで終える決まり | 3人以上でflopに進んだら、flop以降は誰も賭けない値で終える製品の決まり |  |
| 見えている札だけで組を決める決まり | flopとturnで手を組に分けるとき、まだ配られていない札を使わない製品の決まり |  |
| 行動ごとの値 | Preflopの判断で、あるclassの手を持つ手番の席がその行動を選び、その後は全員が解の平均戦略どおりに打つときの、その席の値。解のfileに入る（`action_ev`） |  |
| nodeの値 | 行動ごとの値を、解がその行動を選ぶ確率で平均した値（`ev`） |  |

### 決め方

| 名前 | 意味 | 前の呼び名 |
|---|---|---|
| 製品の組の決め方 | flopの近似で手を組に分ける、製品の決め方。学習中の戦略に合わせて、組を決め直す |  |
| 固定の組 | 前もって決めた戦略から2人のrangeを出し、それで組を決める決め方。学習中は組が動かない。製品の組の決め方と比べる相手 |  |
| 手札だけの組 | 手札だけで組を決める決め方。崩れないが粗いので、下の目安に使った |  |
| 学習の中で3人のflopを解く形 | 3人以上のflopを、学習の中で粗い3人のPostflopとして解く実験用の形（`--l1-leaf3-transfer d`、既定はoff） |  |
| 基準の段 | 前の作業の資源の段のうち、使う記憶と時間が今の製品と同じ程度のもの |  |
| 2人のshowdownの表 | 2人で勝ち負けを決めるときの値の表 |  |
| 3人のshowdownの表 | 3人で勝ち負けを決めるときの値の表 |  |

### 物差し

| 名前 | 意味 | 前の呼び名 |
|---|---|---|
| 手のまとめ方の誤差 | flopの近似が出す各手の値と、1 sizeの正解との差の平均。flopのpotに対する%で表す。bet sizeを絞った影響は含まず、手を組にまとめた誤差だけを測る（前の作業の言葉） | 誤差A |
| 崩れない基準 | 前の作業の基準。学習の標本を4倍にしても、どのlineでも誤差が「SEの2倍（最小0.1）」より悪くならないこと |  |
| callの値の基準 | 学習の中で3人のflopを解く形を確かめる基準。callの値が外部の解に合うか |  |
| 正解 | HU Postflop solverで細かく解いた、2人のflopの答え。外部の解は正解と呼ばない |  |
| 外部の解 | GTO Wizardの解。条件、木、値はGitに入れない |  |
| GTO Wizard | 外部のsolverの解を見られるサービス |  |

### 改善策と方策

| 名前 | 意味 | 前の呼び名 |
|---|---|---|
| seedの入れ替え | seedだけが違う2つの解で、ある席の戦略だけを入れ替えて各席の値を測る方法（改善策の調査の案） |  |
| sizeを挟む方法 | 片側だけsizeを増やした2本の木で、複数sizeの木の値を挟む方法（改善策の調査の案） |  |
| sizeの傾き | 解から、bet sizeを動かしたときの値の傾きを出す方法（改善策の調査の案） |  |
| 値の誤差の分解 | 値の誤差を原因ごとに分ける方法（改善策の調査の案） |  |
| actionの下限 | actionの値の下限を出す方法（改善策の調査の案） |  |
| 見えている札だけで組を決める方策 | 精度の見直し（11-27）で挙げた方策の1つ目 |  |
| 測る道具をそろえる方策 | 方策の2つ目 |  |
| 3人のflopを学習の中で解く方策 | 方策の3つ目 |  |
| 2人のflopをHU Postflop solverの解で置き換える方策 | 方策の4つ目 |  |
| flop以降のbet sizeを見直す方策 | 方策の5つ目 |  |
| 札の配り方を補正する方策 | 方策の6つ目 |  |

## 略語のまま使う言葉

| 言葉 | 意味 |
|---|---|
| UTG | 席の名前。BBの3つ前（6人の卓） |
| LJ | 席の名前（8人の卓） |
| HJ | 席の名前。COの1つ前 |
| CO | 席の名前。BTNの1つ前 |
| BTN | 席の名前。dealerの席 |
| SB | 席の名前。small blind |
| BB | 席の名前。big blind |
| EV | 期待値 |
| ICM | 賞金の分け方から、chipの値を出す方法 |
| SPR | flopでのstackとpotの比 |
| SRP | raiseが1回だけのpot |
| NashConv | 各席が最善の応じ方に変えたときの得の和。解の粗さの目安 |
| SE | 標準誤差 |
| GB | 記憶と置き場所の量の単位 |
| AWS | Amazonのcloud |
| S3 | AWSのfileの置き場所 |
| PC | 手元の計算機 |
| ChipEV | chip EV。賞金ではなく、chipの数で値を測る。木の名前の中では空白を入れずに書く |
| HU | 2人の対戦（heads-up） |
| OOP | 位置の悪い席（out of position） |
| IP | 位置の良い席（in position）。IP addressのIPは、network上の番地 |
| EHS | 手の強さの2乗の平均（expected hand strength） |
| HS | 手の強さ（hand strength）。E[HS²]はEHSと同じ |
| CFR | 後悔を減らしながら戦略を学ぶ解き方（counterfactual regret minimization） |
| MCCFR | 標本を引いて進めるCFR |
| QRE | 各席が少し間違える前提の均衡（quantal response equilibrium） |
| KPI | 前の作業で利用者が決めた最終の物差し |
| RMS | 2乗平均の平方根 |
| TV | total variation。2つの確率の差の絶対値の和の半分 |
| GiB | 記憶の量の単位（2の30乗byte） |
| MB | 量の単位（100万byte） |
| KB | 量の単位（1000byte） |
| SHA-256 | fileの中身を確かめるhashの方式 |
| BLAKE3 | fileの中身を確かめるhashの方式 |
| JSON | dataを書く形式 |
| HTML | web pageを書く形式 |
| UTC | 協定世界時 |
| JST | 日本時間 |
| USD | 米ドル |
| vCPU | cloudの機械の、計算の単位の数 |
| RAM | 機械の記憶 |
| CLI | command lineで使う形 |
| AZ | AWSのavailability zone |
| PR | GitHubのpull request |
| LF | 改行の形（line feed） |
| CRLF | 改行の形（carriage return と line feed） |
| NL50 | GTO Wizardの解の名前にある、cashの卓の大きさ（no limit、50） |

## 使わない記号

古い記録を読むときの対応である。今の文書では使わない。

| 記号 | 意味 |
|---|---|
| K1〜K8 | 前の作業の卓の条件の番号。K1は100bb cashの卓、K3はstackが不揃いのcashの卓、K6は6人の決勝卓（自前の条件） |
| B0〜B7 | 木の番号（B3は6-max Cash Preflop Symmetric 20bb Checkdown、B6はHU Cash Preflop Symmetric 20bb Bench、B7は6-max Cash Preflop Symmetric 20bb Bench）と、組の決め方の比べ直しの中の順番（B0〜B3） |
| L01〜L36 | lineの番号。木の名前と行動の並びで呼ぶ |
| L0〜L3 | L0はPreflopの部分、L1はflopの近似。seedの入れ替えでは、入れ替えの深さにも使った |
| S0、SA、SB-n、SB-e | S0は製品の組の決め方、SAは手札だけの組、SB-nは固定の組 |
| D、D0、D1 | Dは学習の中で3人のflopを解く形。D1は基準の段 |
| M1〜M6 | 前の作業と外部の解との比べの、基準の番号。M3は崩れない基準と、callの値の基準の2つの意味に使った |
| T2、T3 | 2人のshowdownの表、3人のshowdownの表 |
| P1、P2、P2D2、P2D15 | P1はHU Postflop solver、P2はPreflop solver。P2D2は3人以上のflopをcheckdownで終える決まり、P2D15は見えている札だけで組を決める決まり |
| N0〜N10 | 改善策の調査の案の番号（N1は値の誤差の分解、N2はactionの下限、N3はsizeの傾き、N4はsizeを挟む方法、N6はseedの入れ替え）と、解の名前 |
| U1〜U36、C1〜C9 | 判断の番号。判断は短い名前で呼ぶ。Cは解の名前にも使った |
| 1文字の記号（A、B、C、W、Gなど） | 解の名前と木の記号。Wは6-max Tournament ICM Preflop Asymmetric General、Gは6-max Cash Preflop Symmetric 100bb General |
| Step 1〜6、Stage A〜C、Phase 1〜5 | 前の進め方の順番。計画の文書の中だけで、一時的な呼び名として使う |
| 方策1〜6、手の1〜6 | 精度の見直しで挙げた6つの方策。中身の名前で呼ぶ |

<!-- doc-terms:end -->
