# 物差しの木（2026-12-02から）

Preflop solverの精度を測るのに使う木を、判断「物差しの整理と、100bb cashの物差し」（2026-12-02）と判断「ICMの卓の選び方と、GTO Wizardのmenuの取得」（2026-12-03）で絞った。新しく測るときは、下の優先の順に使う。前の呼び名は[用語の説明](glossary.md#名前)にある。

外部（GTO Wizard）の解に由来する木のsize、外部の解の値、外部の解と比べた数値は、Gitに入れない（[書かないもの](README.md#書かないもの)）。

## 木の名前の決まり

木は「人数 ゲーム Preflop stack 選択肢の木」の形で呼ぶ（2026-12-03に利用者が決めた）。

| 部分 | 書き方 |
|---|---|
| 人数 | HU、6-max、8-max |
| ゲーム | Cash、Tournament ICM、Tournament ChipEV |
| stack | 全員同じならSymmetricと深さ（例：Symmetric 100bb）。不揃いならAsymmetric。8人の決勝卓は、区別のために実効stackを足す（例：Asymmetric 13bb） |
| 選択肢の木 | Simple、General：GTO Wizardの同じ名前の木と同じ選択肢。Product：製品が既定で作る選択肢の規則。Checkdown：flop以降は誰も賭けない。Bench：性能測定用の例の木（`examples/bench/`） |

1本のlineは「木の名前 の 行動の並び」で呼ぶ（例：6-max Cash Preflop Symmetric 100bb Product の UTG open・SB 3bet・UTG call）。

## 優先1：主な物差し

精度に関わる変更を評価するとき、最初に使う。

| 名前 | 卓 | 外部の解 | 測れること | 解く場所と費用 |
|---|---|---|---|---|
| 8-max Tournament ICM Preflop Asymmetric 11bb General、同 13bb、16bb、24bb、31bb | 8人の決勝卓。利用者のノートの卓で、stackが不揃い | ある。ノートにある局面だけで、1卓33〜41 node、頻度とEV | ICMでの戦略の距離と値 | まだ解いていない。木を削らずに作り、大きさと費用を測ってから決める。GTO Wizardの利用制限で、menuの取得が止まっている（2026-12-03） |
| 6-max Cash Preflop Symmetric 100bb Simple | 100bb cashの卓。cold callもlimpも無く、3人以上でflopに行かない | ある。135 node、手の種類ごとの頻度とEV | 外部の解との戦略の距離、外部のEVで測った損、値の合い方、実際の配りとの値の差、収束 | cloud。学習（2,000 iteration）は`c6i.8xlarge`で約4時間、実際の配りでの採点は1,024 boardで約21分。2026-12-03の1回はSpotの回収が続いて約$3.9。[記録](simple-cash-20261202/README.md) |
| HU Postflop 12 lines | 製品の大きさの木から選んだ、2人でflopに行く12本のline。100bb cashの卓から7本、stackが不揃いのcashの卓から2本、6人の決勝卓（自前の条件）から3本 | 無い。HU Postflop solverで解いた正解と比べる | flopの近似の誤差（potに対する%） | 手元かcloud。正解の解き直しは、cloudで約$1.4だった。[前の作業](../p2-abstraction-2026-11/README.md)と[組の決め方の比べ直し](step4-sb-20261121/README.md) |

## 優先2：理由があるときに使う物差し

| 名前 | 卓 | 外部の解 | 使う時 | 解く場所と費用 |
|---|---|---|---|---|
| 6-max Cash Preflop Symmetric 100bb General | 100bb cashの卓。BB以外の席もcold callでき、3人以上でflopに行く | ある。144 node、頻度とEV | 3人以上のflopの扱いを変えたとき。6-max Cash Preflop Symmetric 100bb Simpleとの差で、その扱いの誤差を見る | cloud、1回 約$3。[記録](leaf3-d-20261123/README.md) |

## 優先3：確かめ用

主な物差しの結果を読むときに使う。

| 名前 | 卓 | 外部の解 | 使う時 | 解く場所と費用 |
|---|---|---|---|---|
| 8-max Tournament ICM Preflop Symmetric 15bb General、同 25bb General | 8人の決勝卓。利用者のノートの卓で、全員同じstack | ある。1卓18 node | 主の5卓の結果が、ICMのせいか、stackの並びのせいかを切り分ける | 主の5卓と一緒に見積もる |
| 8-max Tournament ChipEV Preflop Asymmetric 11bb General など（上の7卓のchip EV） | 上の卓と同じ | ある | 同じ | 同じ |
| 6-max Tournament ICM Preflop Asymmetric General | 6人の決勝卓。GTO WizardのICMの解と同じ条件 | ある。188 node、頻度とEV。賞金表は推定 | ICMの解を確かめる方策の段3で解き直した（12-10。判断「ICMの段3の上限」）。flopのある決勝卓で、外部の解があるのは、8人の決勝卓の木ができるまではこの卓だけである。賞金表が推定なので、外部の解との距離は向きだけを読む | cloud、補正ありの解は1,000 + 1,000 iterationで約4.7時間、約$3.3。[11-19の記録](w-wizard-icm-20261119/README.md)、[段3の記録](icm-flop-20261210/README.md) |
| 6-max Cash Preflop Symmetric 20bb Checkdown（`examples/bench/6max_20bb_checkdown.toml`）。6席とも約2割の手で始める狭いrangeの形もある | 6人、全員20bbのcash | 無い。実際の配りでの採点と比べる | foldした席の札の補正（bunching）を変えるときだけ。Postflopの近似を含まないので、札の配り方の誤差だけが見える | 手元、$0、1回 1〜2時間 |
| 6-max Tournament ICM Preflop Asymmetric Checkdown（[config](icm-deal-20261209/configs/icm-6max-checkdown.toml)）。卓は前の作業の6人の決勝卓（UTG 25、HJ 60、CO 15、BTN 40、SB 10、BB 20 bb、賞金40、25、15、10、6、4）で、Preflopの木は上と同じ | 6人の決勝卓、ICM | 無い。実際の配りでの採点と比べる | ICMでの札の配り方の扱いを変えるときだけ。Postflopの近似を含まないので、札の配り方の誤差だけが見える | 手元なら$0で、300 iterationの学習が25分、採点が1回30〜35分。応じ方を作る採点は、memoryが約2.5 GB要り（推測）、12-09のPCでは止まった |

## lineの元としてだけ残す卓

全体は解かない（2026-12-03に利用者が決めた）。HU Postflop 12 linesのlineの元として残す。

| 卓 | 木 | 外部の解 |
|---|---|---|
| 100bb cashの卓 | 6-max Cash Preflop Symmetric 100bb Product | 卓としてはある（SimpleとGeneral）。この木とは選択肢が合わない |
| stackが不揃いのcashの卓 | 6-max Cash Preflop Asymmetric Product | 無い |
| 6人の決勝卓（自前の条件） | 6-max Tournament ICM Preflop Asymmetric Product | 無い |

## 使わなくなったもの

どれも、fileは消さない（製品のtestや計画が使っているものがある）。比べる対象から外すだけである。

| もの | 理由 |
|---|---|
| 6-max Cash Preflop Symmetric 100bb Productを外部の解と比べること | 大半のnodeで外部の解と選択肢が合わず、比べが粗い。役目は6-max Cash Preflop Symmetric 100bb Simpleに移した。製品の既定の選択肢を変えるときだけ、1回解いて確かめる。数値の控えはlocal-onlyの`E:\solvers-data\p2-verify\git-removed-20261217.md`にある |
| HU Cash Preflop Symmetric 20bb Bench | 測る道具の確かめに使った。役目は済んだ |
| 6-max Cash Preflop Symmetric 20bb Bench | 手元のPCでは製品の設定で解き切れず、cloudで解くなら6-max Cash Preflop Symmetric 100bb Simpleと6-max Cash Preflop Symmetric 100bb Generalで足りる |
| 前の作業の卓の条件のうち、全員50bbのcash、全員25bbのchip EV、6人でstackが不揃いのchip EV、全員25bbのICM、全員200bbのcash | 今の作業で使っていない |
