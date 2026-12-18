# 6-max Tournament ICM Preflop Asymmetric General：外部のICMの解と同じ卓を解いて、Preflopをnodeごとに比べる

Preflop solver検証計画（2026-11）の6人の決勝卓での外部の解との比べ。2026-11-19に手元のPCで木を作り、外部の解と照合した。手元のPCでは必要な記憶が上限を超えたので、solveはcloud（AWSのSpot）で行った（下の「cloudでのsolve」）。再現状態は`partial`（外部の解・条件・木はlocal-onlyで、木のhashだけを記す）。

## 問い

外部のPreflopのICMの解（6人、stackが不揃い）と同じ卓を私たちのsolverで解き、Preflopの戦略をnodeごとに比べる。外からの物差しであり、外部の解に合わせる調整は何もしない。

## 状態

- 木を作るgeneratorと、外部の解との照合：終わった。外部の解が示す全nodeで、行動者・行動の集合・all-inでないraiseの額が一致した。
- solve：手元のPCでは始めていない（下の「記憶と時間」のとおり、上限に収まらない）。cloudで2000 + 2000 iterationを終えた（下の「cloudでのsolve」）。
- 比較（頻度、TV距離、EV）：終えた。方法は下の「比較の方法」。外部の解と比べた数値はlocal-only。
- leafの転送のmodeでの解き直し（1000 iteration）：終えた（下の「leafの転送での解き直し」）。

外部の解の値、条件（stackと賞金）、木、ruleはcommitしない。このREADMEには、私たちのsolverの資源の数値と方法だけを書く。

## 入力と環境

- source revision：`334f9979`（branch `p2-verify-2026-11`）に、このcommitのexampleとscriptを足したもの。
- 機械：Windows 11、Intel Core i7-10700KF（8 core・16 thread）、RAM 31.9 GB。
- 外部の解：Preflopのnode（`gtowizard-icm-preflop-nodes/v1`のJSON 3つと、menuだけの取得）。local-only。
- 条件：`solvers.nlh/v1`の6人のtournamentの条件（全席ante）。local-only。
- Postflop：6-max Tournament ICM Preflop Asymmetric Product（`p2-abstraction-2026-11`、local-only）のPostflopのruleをそのまま使う。
- できた木：`tree.toml`（local-only）。SHA-256の先頭16桁`045035176cf4699d`、235,273 byte、rule 1,140本。

## 方法

1. **外部の解を読む**（`scripts/w_ref.py`）。fileを履歴で併合する。
2. **履歴を再生する**（`scripts/w_game.py`）。Preflopの賭けを、solverの木と同じ規則（最小raise、短いall-inの後のraiseの可否、まだ賭けられる相手の有無）で再生し、tree scriptが見られる量（席、raise回数、残り人数、最後のraiser、pot、call額、SPRなど）を出す。
3. **nodeごとのmenuを決める**（`scripts/w_tree.py`）。
   - 外部の解が示すnode：その行動の集合とraiseの額。
   - 示さないnodeで、solverの規則でraiseできない所：fold / call（ruleは書かない）。
   - 示さないnodeで、all-inに面し、その上にall-inできる所：まだcallもraiseもしていない席はfoldとall-in、した席はfold・call・all-in。
   - それ以外の示さないnode：最も近い外部の解のnode（同じ席、raise回数、callerの数。無ければ順に緩める）のmenuの形。raiseの大きさは「合わせる額」に対する倍率で移し、0.5 bbに丸める。
4. **ruleを書く。** 鍵は席、raise回数、残り人数、最後のraiser、pot、call額。同じ鍵でmenuが違うnodeがあれば、SPR、次にflats・limpers・preflop_participantを足す。
5. **solverの木と比べる。** 新しいexample `preflop_tree_dump`（`crates/mw-preflop/examples/`）で、solveせずにPreflopの判断の一覧を出し、意図した木と全nodeで比べる。1つでも違えば終了code 1。

all-inは`a`（stack全額）で書いた。外部の解はall-inを「残っている相手の最大stack」で止めた額で表す。`100%effective`はその額を出すが、その額が最小raiseに届かず、自分のstack全額でもないとき、solverはその大きさを捨てるか最小raiseまで上げる。外部の解のnodeにそういうall-inがあったので使えなかった。ゲームとしては同じで、all-inの後のpotとcall額だけが外部の解と違う。

## command

```bash
# 木を作って照合する（solveしない）。出力：tree.toml、tree-dump.json、nodes.json、check.md
python scripts/w_tree.py --condition CONDITION.toml --postflop-from K6_TREE.toml \
  --reference REF1.json REF2.json REF3.json --menu-dir MENU_ONLY_DIR \
  --dump-exe preflop_tree_dump.exe --out OUT_DIR

# 記憶の見積り（[run] threads = N を足したfileで、thread数ごとに）
solvers validate OUT_DIR/tree.toml --resources --format json
```

解く手順は、6人の決勝卓（自前の条件）の基準の解と同じ2回のpass（`p2-abstraction-2026-11/bench/ref_solve.sh`）を使う予定だった。

## 結果（私たちのsolverの数値）

木：Preflopの判断5,142、木のnode 11,906、2人のflopのleaf 272、slot 4.79億。solverが作った木は、意図した木と全nodeで一致した。

`solvers validate --resources`の見積り（GB）：

|thread|必要量|戦略の保存|table|作業領域|
|---:|---:|---:|---:|---:|
|16|18.83|7.66|1.45|9.67|
|8|15.03|7.66|1.45|5.87|
|4|12.39|7.66|1.45|3.22|
|1|10.40|7.66|1.45|1.23|

## 記憶と時間

- 上限は、空きの物理記憶の70%と空きのcommitの小さい方（かつ搭載の半分以下）。測った時点で空きの物理は12.3 GB、空きのcommitは6.8 GBで、上限は6.8 GB。
- 戦略の保存だけで7.66 GBあり、thread数に依らない。**どのthread数でも上限に収まらないので、solveを始めなかった。**
- 参考に、縮めた木（同じ条件に6-max Tournament ICM Preflop Asymmetric Productの汎用のPreflopのscriptを付け、Postflopのbetを1つにしたもの。2人のflopのleaf 107、slot 1.01億、4 threadの見積り5.51 GB）で、1回目のpassの設定の20 iterationを4 threadで測った：1 iteration 約9.6秒、記憶の山はworking set 3.80 GB・private bytes 3.87 GB（見積りの0.70倍）。
- これをslotの数で上の木に延ばすと（測定ではなく外挿）、4 threadで1 iteration 約46秒、1000 + 2000 iterationで約38時間になる。

## 木を狭める案の見積り（solveなし）

外部の解が示すnodeのmenuは変えずに、「最も近い外部の解のnodeのmenuの形」を借りた席だけを狭めた木の大きさを見積もった。3つの案とも、外部の解が示す全nodeの照合は元の木と同じ結果で、solverが作った木は意図した木と全nodeで一致した。

- call後をcheckdownにする案（`--cheap-leaves nearest`）：menuはそのまま。借りた席のcallから出る2人のflopを、checkdownのruleで賭けの無いflopにする。solverはcheckだけのflopを木から省くので、2人のflopのleafにならない。
- 行動済みならcallを残す案（`--nearest like-all-in`）：借りた席を、まだ行動していない席はfold / all-in、既に賭けた席はfold / call / all-inにする。
- foldとall-inだけにする案（`--nearest fold-all-in`）：借りた席をすべてfold / all-inにする。

|木|Preflopの判断|2人のflopのleaf|slot|4 thread|8|16|
|---|---:|---:|---:|---:|---:|---:|
|元の木|5,142|272|4.79億|12.39|15.03|18.83|
|call後をcheckdownにする案|5,142|46|1.46億|6.59|9.24|13.03|
|行動済みならcallを残す案|2,611|132|3.12億|9.40|12.05|15.85|
|foldとall-inだけにする案|2,204|58|1.86億|7.21|9.86|13.66|

必要量は`solvers validate --resources`の見積り（GB）。測った時点の上限は6.9 GBで、4 threadで収まるのはcall後をcheckdownにする案だけ（foldとall-inだけにする案は3 threadまで）。縮めた木の測定をslotの数で延ばすと（外挿）、4 threadの1000 + 2000 iterationはcall後をcheckdownにする案で約12時間、foldとall-inだけにする案で約15時間、行動済みならcallを残す案で約25時間になる。「上限に4 threadで収まり、約8時間まで」を満たす案は無かった。

## cloudでのsolve（2026-11-19）

元の木（Preflopの判断5,142）を、6人の決勝卓（自前の条件）の基準の解と同じ2回のpassで解いた。1回目はleafごとのflopの群なし、2回目は1回目のprofileから作った群（`own:49:A.profile.json`）を使い、0 iterationから始める。設定は`--l1-boards 32 --l1-seed 0 --seed 0 --t3-seed 0 --k4-samples 2048 --t3-samples 4096 --solver-k4-samples 256 --solver-k4-min-samples 16`、solveの中の評価は無し（`--eval-every 0`）。機械はAWS us-east-2のSpotだけ。jobは[`scripts/job_w.sh`](scripts/job_w.sh)、起動は`experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh`（`ZONES`でavailability zoneを絞れるようにした）。

**計時**（1回目のpassの設定で20 iteration。thread数 = vCPUの数）：

|instance|thread|1 iteration（秒）|記憶の山（GiB）|
|---|---:|---:|---:|
|m7a.2xlarge|8|20.6|11.9|
|c7a.4xlarge|16|11.8|14.4|
|c7a.8xlarge|32|6.1|19.1|
|c7a.16xlarge|32|6.0|18.6|
|c7a.16xlarge|64|3.9|26.1|

**本番**：

|段|instance|thread|iteration|時間|1 iteration（秒、最後）|記憶の山（GiB）|
|---|---|---:|---:|---:|---:|---:|
|1回目|c7a.16xlarge|64|2000|2:16:58|3.7|29.7|
|2回目の前半|c7a.8xlarge|32|0 → 1000|1:46:36|—|20.6|
|2回目の後半|c7a.8xlarge|32|1000 → 2000|1:53:02|6.7|20.7|
|行動の値（`node_ev_cards`、3回）|—|64 / 32 / 32|—|2:01 / 5:01 / 7:31|—|5.8|
|評価（1024 board、1回）|c7a.8xlarge|32|—|3:09|—|8.1|

- 1回目が終わった直後にSpotの回収があり、2回目は別の機械（c7a.8xlarge、32 thread）で0 iterationから始めた。thread数が変わったのはpassの境目で、passの途中でthread数の違う状態から再開したことは無い。2回目の途中の回収は無い。
- 最後の解の評価（`--evaluate-profile`、1024 board）：NashConv 0.00205、held 0.00135（単位は条件の`payouts`と同じ。6席のgainの和。席ごとのgainは0.0001〜0.0006）。`auxiliary_nash_conv`は0.535である。これは、Postflopのleafでも最善応答の値を使ったときのgainの和で、NashConvとは別の診断である（`crates/mw-preflop/src/trunk/l1/eval.rs`）。
- 保存したもの：各段のprofile（1回目、2回目の1000、2回目の最後）と、Preflopの全判断・全行動・169 classの行動の値（`node_ev_cards`、`--min-reach 0`、1024 board、seed 0）。
- 費用は約4.5 USD（計時と失敗した起動を含む）。終わったあと、instance、volume、launch templateが残っていないことを確かめた。

## leafの転送での解き直し（2026-11-21）

2回目のpassを、実験用のleafのmode（`--l1-leaf3-transfer true`、既定はoff）を入れて0 iterationから1000 iteration解いた。flopの群は1回目のprofile（`own:49:A.profile.json`）のまま、ほかの設定も上と同じ。jobは[`scripts/job_leaf3.sh`](scripts/job_leaf3.sh)。500 iterationでprofileを書き、転送した量gを50 iterationごとに書く（`--l1-leaf3-log`）。

|段|instance|thread|iteration|時間|記憶の山（GiB）|
|---|---|---:|---:|---:|---:|
|前半|c7a.8xlarge|32|0 → 500|53:56|20.8|
|後半|c7a.8xlarge|32|500 → 1000|53:59|20.5|
|行動の値（`node_ev_cards`）|c7a.8xlarge|32|—|7:12|5.8|
|評価（1024 board）|c7a.8xlarge|32|—|2:40|8.1|

- Spotの回収は無い。
- 評価（`--evaluate-profile`、modeを入れたまま）：NashConv 0.00321、held 0.00227（単位は条件の`payouts`と同じ。6席のgainの和。席ごとのgainは0.0002〜0.0009）。これは転送を最後のprofileに固定して測った指標で、転送なしの上のNashConvと並べて比べる値ではない。`auxiliary_nash_conv`は0.905である（意味は上と同じ）。
- 転送した量g（[`scripts/leaf3_g.py`](scripts/leaf3_g.py)、HUのleaf「open、ほかは全員fold、BBがcall」）：caller（BB）側は50 iterationで−0.22〜−0.26、500で−0.13〜−0.16、1000で−0.145〜−0.170。raiser側は1000で−0.01〜+0.01。2席の和は1000で−0.153〜−0.157。
- 費用は約1.15 USD（modeの確認のrunを含む）。終わったあと、instance、volume、launch templateが残っていないことを確かめた。
- 外部の解との比較（距離、EV、3人以上のflopに行くlineの内訳）はlocal-only（`E:\solvers-data\p2-verify\leaf3\`）。
- 点検、gの全部の表、引きすぎの出どころの点検は[leaf3-transfer-20261121/README.md](../leaf3-transfer-20261121/README.md)に書いた。

## 比較の方法

外部の解と比べた数値は、どれもlocal-only（`compare.md`）。ここには方法だけを書く。賞金表は推定（外部の解の画面には出ない）で、外部の解のPostflopのmodelと精度は見えない。外部の解に合わせる調整は何もしていない。

- **戦略の距離**（[`scripts/w_compare.py`](scripts/w_compare.py)）：外部の解が示すnodeごとに、classごとのtotal variationを外部の解のrangeで平均する。nodeを6つのgroup（open、vs open、vs 3-bet+、vs all-in、cold callの後、limpの後）に分け、外部の解のline probabilityの重みと単純平均の2つで示す。物差しは、2回目の1000 iterationと最後の間の自分の動き（同じ定義）。
- **自分の解のline**：Preflopの終わり方（all-inのshowdown、3人以上のflop、2人のflop、争いなし）の確率と、menuを借りたnodeを通る確率。
- **EV**（[`scripts/w_ev.py`](scripts/w_ev.py)）：行動の値（foldを0とする）を外部の解のEVと比べる。単位は1つの定数で合わせ、nodeごとに当てはめ直さない。
  - showdownだけで決まる判断で、外部の解のcallのEVを我々の値に回帰する（slope、intercept、残差）。
  - 外部の解のEVで測った、我々の戦略のloss（nodeごとと、groupごとの和）。
  - callの値の差（我々 − 外部の解）。all-inの値の差は情報として並べる。
  - callのあと、我々のlineがどの終わり方に行くか。
  - 我々のcallの値と、外部の解のrangeから別に計算したcheckdownの値との差。
  - all-inへの応答の頻度と、我々のall-inの値と別に計算した値との差。
- 3人以上のflopは、我々の解ではcheckdownの値で終わる。2人のflopは2人のflopのleaf。外部の解はfoldした席のcardを配る（bunching）が、我々のPreflopの部分は配らない。

scriptの引数は、各scriptの先頭のdocstringにある。

## local-onlyの結果

`E:\solvers-data\p2-verify\w\`：条件（`condition.toml`）、木と照合（`tree\`）、縮めた木の計時（`calib\`）、3つの案の木（`tree-a\`、`tree-b\`、`tree-c\`）、照合と比較のまとめ（`compare.md`）、cloudの出力と比較の表（`cloud\`）。外部の解のmenuや値、それと比べた数値を含むので、commitしない。

## script

- [`scripts/w_ref.py`](scripts/w_ref.py)：外部の解の読み込み。menuだけを取ったfileの、先の決まった行動（`future_actions`）も読む。all-inの記号`RAI`は、raiseの額の名前に読み替える。
- [`scripts/w_game.py`](scripts/w_game.py)：Preflopの賭けの再生。6人と8人の卓（`set_players`）。
- [`scripts/w_tree.py`](scripts/w_tree.py)：menuの決定、ruleの生成、solverの木との比較。`--inferred children|none`は、外部の解が示さないnodeのraiseを減らした木の大きさを見るための切り替え。`--nearest`と`--cheap-leaves`は上の行動済みならcallを残す案・foldとall-inだけにする案とcall後をcheckdownにする案。2026-12の8人の決勝卓のために、木を小さくする指定を3つ足した：`--cheap-leaves uncaptured`（戦略を取っていないnodeの後の2人のflopをcheckdownにする）、`--cut-players N`（取っていないfoldとcallだけのnodeで、すでに指定した人数以上が今のbetを入れていたらfoldだけにする）、`--menu-min-lp P`（menuだけを取ったnodeを、来る確率の見積りが指定した値以上のものと、戦略のあるnodeの祖先に限る）。
- [`scripts/w_compare.py`](scripts/w_compare.py)：戦略の距離、自分の解のline。solverの木でraiseの額が外部の解と違うnodeは、残った1つのraise同士を対応させ、読み替えたnodeとして挙げる。
- [`scripts/w_ev.py`](scripts/w_ev.py)：EVの比較（上記の各指標）。
- [`scripts/job_w.sh`](scripts/job_w.sh)：Spotの機械で2回のpassを解くjob（状態をS3に置き、回収のあと続きから始める）。
- [`scripts/job_leaf3.sh`](scripts/job_leaf3.sh)：leafの転送のmodeで2回目のpassを解き直すjob（上の「leafの転送での解き直し」）。
- [`scripts/leaf3_g.py`](scripts/leaf3_g.py)：転送した量gのlog、または`node_ev_cards`の出力から、HUのleafのgを表にする。
- [`scripts/run_watched.ps1`](scripts/run_watched.ps1)：手元のPCで実行を見張るwrapper（記憶とcommitの空きを確かめる）。
