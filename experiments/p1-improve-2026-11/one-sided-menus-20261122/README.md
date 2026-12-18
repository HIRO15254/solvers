# 片側だけのbet size削減（2026-11-22）

## 判定

**採用しない。** dry riverとturnでは抽象化損失の下界が正であり、2 solveの合計wall時間もfull 1 solveより長かった。paired/flushは下界0で、測定精度内では損失を判別できない。小さいローカル例だけであり、時間受入や他のrangeへの一般化はできない。製品の既定や木は変更していない。

## 条件と方法

- 6人cash、rake 0、開始pot 5.5 BB、残stack両者27.5 BB。OOP=BB、IP=BTN。BB range `JJ,TT,99,AJs,KJs,QJs,T9s,98s`、BTN range `AA,KK,QQ,AKs,AQs,KQs,76s`。各boardで同じrange指定。board blocker後の有効comboはboardによって異なる。
- fullは各streetで `replace bet [33%, 75%, a]` と `replace raise [a]`。片側だけ `when !in_position` または `when in_position` でbetを `[33%, a]` に置換する。raise、fold、call、checkは変更しない。合法性、丸め、all-in capは製品の通常文法のまま。
- dry `Ks 7h 2d 3c 9s`、paired `Ks 7h 2d 7c 9s`、flush `Ks 7s 2s 3c 9s`、turn `Ks 7h 2d 3c`。turnはturnと全riverに同じrule。小さな範囲であり現実のrange代表性を主張しない。
- stock DCFR、f32 auto storage、1 thread、各game自身の停止目標NashConv/2 ≤ 0.1% pot、上限1000反復。評価は製品内の全木BR、sample評価ではない。各runのEV・両利得・iteration・木・storage・時間・config hashは [results.json](results.json)。
- `tree --node all` の全action historyをfullと照合。各restricted木の全historyでactionがfullの部分集合で、相手actorではbetへの応答を含め**完全一致**を確認。各riverの両restricted木は相手5 node、そのうちbetに直面4 node、制限actorで実際にsizeが減った1 node。turnではそれぞれ965、772、193 node。inputのtree以外、cash/rake、ruleもcheckerで照合。木外に隠れた対戦相手の選択肢を削ったゲームとして扱わない。

## 証明区間

`B_i = EV_i + expl_i` はそのsolveの相手戦略に対するplayer iのBR値、`P=5.5`。payoffは利益の負和でなくspot開始potを分ける製品基準なので `EV0+EV1=P`。OOP制限solveのOOP戦略に対するfull-game IP BRと、IP制限solveのIP戦略に対するfull-game OOP BRは、上記全historyで相手menuがfullと一致するため、それぞれ `B1(oop)` と `B0(ip)` である。

2つのdefensive policyを概念上組み合わせたfull-tree NashConvの**certificate**は `U = B1(oop) + B0(ip) - P`。stock `.sol`として実際に結合しておらず、独立full-tree traversal/BRも行っていない。full/fullでは同式がfullのNashConvと一致することを毎回確認した。

制限gameの理想均衡値を `v_oop`, `v_ip` とすると、縮小による損失合計 `v_ip - v_oop` の区間は `[max(0, P-B1(ip)-B0(oop)), U]`。0未満になる生下界も下表に残す。区間幅は両restricted solveのNashConv合計に対応し、抽象化損失と有限反復によるsolver誤差を区別する。数値は浮動小数演算を含み、厳密な有理数・区間演算の証明ではない。

| board | full gap BB | 生下界 BB | 抽象化区間 BB | 抽象化区間 %pot | solver誤差幅 BB | full時間 秒 | 両solve合計 秒 |
|---|---:|---:|---:|---:|---:|---:|---:|
| dry | 0.004107 | 0.089228 | [0.089228, 0.106481] | [1.6223, 1.9360] | 0.017253 | 0.0306 | 0.0598 |
| paired | 0.009837 | -0.012964 | [0, 0.006473] | [0, 0.1177] | 0.019437 | 0.0297 | 0.0593 |
| flush | 0.010397 | -0.004688 | [0, 0.012231] | [0, 0.2224] | 0.016919 | 0.0285 | 0.0581 |
| turn | 0.005881 | 0.011675 | [0.011675, 0.025589] | [0.2123, 0.4652] | 0.013914 | 0.2767 | 0.3624 |

上界Uは結合戦略のfull-tree gapであって、片側制限game自身のexploitabilityではない。時間はprocess起動・保存を含むPython wall clock、各1回で順序固定。数十msのriverは起動時間に支配される。storageはf32 arena見積りで、dry full 7680 bytes、各片側6240 bytes、turn full 2,005,120 bytes、各片側1,304,680 bytes。両solveは同時実行していない。ピークRSSは未測定。

## 再現・保持

- source `ae15da1613fb7c99191861bad8ae573e9a00cfd7`、開始時tracked差分なし。`cargo build --release -p cli` 成功、`solvers --version`: `solvers 0.2.1 (ae15da16)`、binary SHA-256 `cabee5d1c4831682fc6bcca417071a06e1ae7aca1144b3e09382e72eec7bf778`。Cargo.lock SHA-256 `e229ebcdea29e472a52237e876e3e728862d3a20a3da55aa01b8b7cde3bac3d8`、`.cargo/config.toml` の `target-cpu=native`。
- Windows 11 build 26300、Intel Core i7-10700KF、RAM 34,275,098,624 bytes、rustc 1.97.0 (2d8144b78)、cargo 1.97.0、Python 3.13.7。seedは使用しない。
- 空の `runs/p1-menus-1122/` を用意して、repository rootから以下を実行。既存runを上書き・削除しないこと。runnerが12 configを生成し、それぞれ `solvers validate CONFIG --resources --format json`、`solvers tree CONFIG --node all --format json`、`solvers solve CONFIG --out RUN --threads 1` を順に実行する。完全なpath付きargv、exit、各wall time、stdout/stderr、run JSONとsolutionはscratchに保存される。

```sh
cargo build --release -p cli
python experiments/p1-improve-2026-11/one-sided-menus-20261122/run.py
python experiments/p1-improve-2026-11/one-sided-menus-20261122/check.py
```

- checkerは4 caseとも成功。[results.json](results.json)は各solveの数値を保持する。LFでのSHA-256は`1cf4326c1c16f2cca9fa26492fe017f0e15e41c13d30ddd90bb87e88c280f496`（当時のWindows出力のCRLFでは`b1f8453811df098646afae5bf436ac4b164592fb9a0deb2a0e83a98f7813734e`）。元の12入力のhashはJSON内にあり、runnerはOSによらず元のCRLFで再生成する。詳細ログ・solution・全treeは手元のignored `runs/p1-menus-1122/` 約4.2 MiBにあり、Git-backedではない。再現時の集計は同scratchの新しい`summary.json`へ書き、保持した証拠は上書きしない。
