# seedの入れ替えと外部のICMの解との比べの報告（2026-11）

2026-11-19。指示書のSetupとseedの入れ替えの検証を行った。6人の決勝卓での外部の解との比べは木の照合のあと手元のPCでは止まり（下の「外部の解との比べ：木の照合」の節）、のちにcloudで解いて比較まで終えた（「外部の解との比べ：cloudでのsolveと比較」の節）。sizeを挟む方法の検証の記録は[n4-size-bracket-20261119/README.md](n4-size-bracket-20261119/README.md)。

検証の全体の入口は[README.md](README.md)、今までの結果は[まとめ](summary.md)にある。この報告は2026-11-19の時点のもので、3人以上のflopのleaf、sizeを挟む方法の検証、固定の組の選び直しと比べ・全体の解を含む組の決め方の比べ直しは、そちらと各実験のREADMEに書いた。

## 場所

- worktree：`C:\Users\PC_User\solvers-wt\p2-verify-2026-11`、branch `p2-verify-2026-11`（`goal/efficiency-2026-10-08`の`f4f64210`から）。pushしていない。
- 出力：`E:\solvers-data\p2-verify\`（commitしない）。
- 記録：[n6-crossplay-20261119/README.md](n6-crossplay-20261119/README.md)。

## commit

localだけにある（pushしていない）。

- `379b18ef` `P2 verification: experiment-only examples for N6`
- `e7dd3073` `P2 verification: N6 cross-play of a seed pair and decision-reaching error`
- この報告のcommit（上の2つの次。subjectは`P2 verification: Step 1 (N6) report`）

`crates/`の変更は実験専用のexample 3つだけ（`crates/mw-preflop/examples/`の`l1_avg1_upgrade`、`node_ev_all`、`l1_store_swap`）。`cargo fmt --all --check`、`cargo build -p cli`、`cargo clippy --workspace --all-targets -- -D warnings`、`cargo test --workspace`（1,327通過、失敗0）を通した。testは、16並列のcompileがpage fileの不足で失敗したので`-j 4`で実行した。

## 結果の要点

値はbb/100。NashConvは`m-main`（上振れする値）を同じ単位で示す。対象は10月の設定のseed 0とseed 1の解の対の2000 iteration。

**(a) クロスプレイ**

- 基準：NashConvはseed 0の解が1.974、seed 1の解が1.901。席ごとの値の差（seed 1の解 − seed 0の解）は−0.071〜+0.044。
- 評価の雑音：評価のboardのseedを変えると、値は0.11〜0.26、NashConvは1.3動く。同じboardでの差（対）にすると、雑音はRMS 0.015、最大0.044。
- 戦略の距離だけ（到達確率で重み付けたTV）：全体0.80%（1000 iterationでは1.08%）。最大はBBのvs openの2.69%。
- Preflopだけ入れ替える（seed 0の解のstore、14個のprofile）：dev（自分だけseed 1の解にしたときの自分の値の変化）は−0.012〜+0.004。ext（ほかの席への影響）の最大は−0.046（BBがseed 1の解 → HJ）と−0.045（BTNがseed 1の解 → SB）。seed 1の解のstoreでも同じ（−0.050、−0.051）。
- leafを500 iteration解き直す：対照（入れ替えなしで解き直す）は、もとの値から最大0.4ずれる（BB）。対照との差でみると、入れ替えの効果は最悪−0.048で、Preflopだけ入れ替えたときと同じ。leafを解き直すときの雑音の床（同じprofileを、leafを解くseedだけ変えて解き直す）はRMS 0.038、最大0.065で、解き直したときの効果（最大0.072）はこれと区別できない。
- Postflopの戦略も入れ替える：devは6席とも負で−0.022〜−0.008。extの最大は−0.047で、Preflopだけ入れ替えたときやleafを解き直したときと同じ場所。
- 1000 iteration（要の行）：効果は最大0.15で、2000 iterationの約3倍。
- 読み方（実行前の決まり）：大半のマスは対の雑音の内側。Preflopだけ入れ替えた測定とPostflopの戦略も入れ替えた測定の最大の2つ（約−0.05）は、評価seedとstoreを変えても同じ場所に同じ大きさで出るので、評価の雑音ではない。その大きさは、2つの解の値の差と同じで、NashConvの約40分の1である。**このseedの対については、解の選び方が値に与える影響は、解そのものの誤差よりずっと小さい**。

**(b) 判断に届く誤差**（seed 0の解の2000 iteration、到達確率1e-4以上の178判断点、全判断の99.94%、100手あたり620.8判断）

- gap（最善と次善のEVの差）：中央値0.19bb。gapが0.05bbより小さい判断は17.0%、0.2bbより小さい判断は50.8%。
- seedの誤差：seed 0の解とseed 1の解で最善と次善が実際に入れ替わったのは1.13%（open 0.61%、vs open 1.32%、vs 3bet 2.15%、vs 4bet+ 6.16%）。seed 0の解の最善をseed 1の解のEVで測った損は0.28 bb/100。
- 指示書の定義の`s_seed`（groupごとのRMS）は実測に合わない（予測27.4%、実測1.13%）。最善から遠いactionのEVが、学習されていない行のためにseedで大きく違い、RMSを支配するためである。gapの区分ごとの頑健な推定`s_seed_bin`を足した（指示書からの追加）。gapが0.5bbより小さい判断の損失の期待値は0.05 bb/100。
- leafの誤差（記録済みの`m-class-pot`を帯ごとの定数として当てはめる）：`own`の値（SRP 2.09、3bet 4.27、4bet 3.83、5bet 1.63 % pot）で、最善が入れ替わる確率 > 0.1の判断が22.8%、> 0.3が11.6%。損失の期待値は6.2 bb/100（独立）、5.0 bb/100（完全に相関）。`own-olh`の値（1.21、2.53、2.13、0.77）では15.2%、7.4%、2.5 bb/100。
- 損失の大きい判断：小さいpairのopen（UTGの33・44・66、HJの33）、openに対する33・77の3bet、3betに対するAJo・AQo・AKoの選択。
- 読み方：**判断を左右しうるのは、seedの差ではなくleafの誤差である**。leafの誤差による損失の期待値はseedの誤差の10倍以上で、NashConv（約2 bb/100）より大きい。

**入力の確認**：10月のstoreは古い形式（`P2L1AVG1`）で今のコードでは読めないので、実験専用のexampleで今の形式に直した。記録のNashConv（seed 0の解 0.019741642938、seed 1の解 0.019007227480）を全桁再現した。snapshotの8ファイルは記録のSHA-256と一致した。

詳しい表と定義は[n6-crossplay-20261119/README.md](n6-crossplay-20261119/README.md)。

## 削ったこと、実行しなかったこと

- **leafの解き直しは500 iteration**（指示書は回数を決めていない。2000 iterationは1回1.7〜2.2時間で、4回で上限を超える）。入れ替えは対照2つとBB、UTG-CO-SBの4つ。
- **1000 iteration**は要の行（all、BB、UTG-CO-SB）だけ。seed 1の解のstoreでの1000 iterationはしていない。
- **評価seedを変えた測定**は3つのprofileだけ。
- **Postflopの戦略も入れ替える測定**は1席ずつとUTG-CO-SBの7個。補集合はしていない。
- **(b)の範囲**は、到達確率1e-3ではなく1e-4以上にした（広くした）。3人以上でflopに進む終端のleafの誤差は数えていない。
- **leafの誤差の大きさ**は、10月の設定そのものの記録が無いので、近い設定2つの記録を使った。
- **Postflopの戦略も入れ替える測定は1回やり直した**。最初の`l1_store_swap`はPostflopの手番を席の番号と取り違えていた。結果がPreflopだけ入れ替えたときと完全に同じだったことで気づいた。直した道具は、全席をseed 1の解にするとseed 1の解のstoreとbyte単位で一致する。誤った出力は使っていない。
- 6人の決勝卓での外部の解との比べ以降は始めていない。push、pull request、Linearの編集はしていない。GTO Wizard由来の値は、commitに入れていない。

## 時間と記憶

|内容|回数|合計（分）|1回の平均（秒）|記憶の山（GB、working set）|
|---|---:|---:|---:|---:|
|評価（`--evaluate-profile`、1024 board）|52|85.9|99|2.18|
|全判断点のaction EV（`node_ev_all`）|3|6.7|133|1.96|
|leafの解き直し（500 iteration）|5|132.0|1,584|2.40|
|Postflopの戦略も入れ替えるためのstoreの作成（`l1_store_swap`）|8|0.6|4|1.86|
|storeの形式の変換用のtemplate|1|0.3|19|2.23|
|やり直す前のPostflopの戦略の入れ替え（誤り、使っていない）|7|5.6|48|2.08|

- 合計は3.85時間（上限は約4時間）。途中で止めた実行（数分）は含まない。
- 1回の最長はleafの解き直しの約27分（上限は約2時間）。記憶の山は最大2.40 GB（private bytesで2.44 GB）で、実行前の空きは11〜13 GB、搭載は31.9 GB。`E:`の空きは85 GB以上。
- 実行は1つずつ。どの実行の前にも、`E:`の空き、記憶、ほかのsolver・cargoが無いことを`run_timed.ps1`が確かめた。cloudは使っていない。
- このPCはpage fileが小さく、検査の時点で空きのcommitは約7 GBだった（`cargo test`の16並列のcompileがこれで失敗した）。後の検証の記憶の見積りでは、物理の空きに加えて、これも上限になる。
- 1回ごとの時間と記憶は[n6-crossplay-20261119/results/runs.md](n6-crossplay-20261119/results/runs.md)。

## 未解決の問い

1. **`s_seed`の定義。** 指示書のRMSは、最善から遠いactionの信頼できないEVに支配される。`s_seed_bin`（gapの区分ごとの中央値）を今後の物差しにしてよいか。組の決め方の比べ直しで(b)を物差しに使うなら、先に決める必要がある。
2. **leafの誤差の当てはめ方。** 帯ごとの定数、正規分布、2つのactionの間の相関（独立と完全に相関の2つで挟んだだけ）は仮定である。HU Postflop solverの答えがあるlineで、actionの差の誤差を直接測れば確かめられる。
3. **最善から遠いactionのEV。** profileが取らないactionのあとは学習されていない行に従う。gapの大きい判断のEVの差は信頼できない。gapの小さい判断だけを物差しにするか、取らないactionのあとを解き直すかを決める必要がある。
4. **seedの対は1つ、設定は10月のもの。** 今の製品の設定（`olh`）のseedの対は手元に無く、作るにはこのPCの記憶の決まりを超える（下のメモ）。
5. **leafの解き直しの対照のずれ。** 500 iterationで解き直したstoreの値は、もとのstoreからBBで0.4 bb/100ずれる。解き直しの回数が足りないためか、一緒に解いたstoreとの違いかは分けていない。
6. **約0.05 bb/100のext。** BBの戦略の違いがHJの値を、BTNの戦略の違いがSBの値を0.05 bb/100動かす。どの判断から来るかは調べていない。

## 外部の解との比べ：木の照合

2026-11-19。記録は[w-wizard-icm-20261119/README.md](w-wizard-icm-20261119/README.md)。外部の解の値、条件、木、外部の解と比べた数値はcommitに入れていない（`E:\solvers-data\p2-verify\w\`にあり、照合のまとめは`compare.md`）。

### commit

- この節のcommit（subjectは`P2 verification: W tree generator and check against the reference`）。localだけにある。

`crates/`の変更は実験専用のexample 1つ（`crates/mw-preflop/examples/preflop_tree_dump.rs`。solveせずにPreflopの判断の一覧を出す）。`cargo fmt --all --check`、`cargo build -p cli`、`cargo clippy --workspace --all-targets -- -D warnings`、`cargo test --workspace -j 4`は通った（1,327 passed、0 failed、43 ignored）。target directoryは`E:\solvers-data\p2-verify\target`。

### 結果の要点

1. **木は外部の解と一致した。** 外部の解のmenuをnodeごとのruleにするgenerator（`scripts/w_tree.py`）を作った。外部の解が示す全nodeで、行動者、行動の集合、all-inでないraiseの額が一致した。solverが作った木は、意図した木と全node（Preflopの判断5,142）で一致した。
2. **all-inは`a`にした。** `100%effective`は、外部の解のall-inの一部（止めた額が最小raiseに届かないもの）で、solverに捨てられるか最小raiseまで上げられるので、使えなかった。
3. **必要な記憶が上限を超える。** 木はflopの近似のleaf 272、slot 4.79億。`solvers validate --resources`の見積りは16 threadで18.8 GB、8 threadで15.0 GB、4 threadで12.4 GB、1 threadで10.4 GB。戦略の保存だけで7.66 GBあり、thread数に依らない。上限は6.8 GB（空きの物理12.3 GBの70%と、空きのcommit 6.8 GBの小さい方）なので、どのthread数でも収まらない。決まりのとおり、solveを始めなかった。
4. **時間も足りない見込み。** より規模の小さな木（flopの近似のleaf 107、slot 1.01億）で1回目のpassの設定を4 thread・20 iteration測ると、1 iteration 約9.6秒、記憶の山は3.87 GB（見積り5.51 GBの0.70倍）だった。slotの数で延ばすと（外挿）、この木は4 threadで1 iteration 約46秒、1000 + 2000 iterationで約38時間になる。
5. **実行可能性メモの訂正。** 「汎用の木で8.7 GB」は、Postflopのmenuが6人の決勝卓（自前の条件）のものと違う木の値だった。その決勝卓のPostflopにすると、同じPreflopの木で16 threadの見積りは13.0 GB（slot 2.37億）になる。

6. **木を狭める案の見積り（solveなし）。** 外部の解が示すnodeのmenuを変えずに、menuの形を借りた席だけを狭める3つの案を見積もった（表はREADME）。4 threadの見積りは、借りた席のcallから出るflopを賭け無しにする案が6.59 GB、2つ目の案が9.40 GB、3つ目の案が7.21 GB。上限（6.9 GB）に4 threadで収まるのは最初の案だけで、1000 + 2000 iterationの見込みは約12時間（外挿）。「4 threadで収まり、約8時間まで」を満たす案は無かった。

### 実行しなかったこと

- 2回のpass、外部の解との比較、比較のscript（`compare.py`の写し）。solveが無いため。
- 「時間が余れば」の全員25bbの解。指示のとおり行わない。

### 時間と記憶

|実行|thread|時間|記憶の山|
|---|---:|---:|---:|
|より規模の小さな木の20 iteration（1回目のpassの設定）|4|209秒|working set 3.80 GB、private bytes 3.87 GB|

木の生成と照合は1回あたり数秒、`validate --resources`は1秒未満。

### 未解決の問い

どう進めるかの判断が要る。候補は、(1) cloudで解く（承認と予算が要る。6人の決勝卓（自前の条件）の基準の解の記録からの外挿で、32 vCPUで2000 + 2000 iterationが約8時間、見積り24.5 GB）、(2) このPCの記憶を空けて解く（4 threadで空きの物理17.7 GB以上と空きのcommit 12.4 GB以上が要り、約38時間）、(3) 木を小さくする（外部の解が示さないnodeにraiseを置かなくてもslot約3.2億で、今の上限には収まらない。収めるには外部の解のmenuを削ることになる）、(4) flopの近似の設定を粗くする。

## 外部の解との比べ：cloudでのsolveと比較

2026-11-19。記録は[w-wizard-icm-20261119/README.md](w-wizard-icm-20261119/README.md)の「cloudでのsolve」と「比較の方法」。外部の解と比べた数値（距離、EVの差、loss）は、外部の解から導いた値なのでcommitに入れていない。`E:\solvers-data\p2-verify\w\compare.md`にある。

### commit

localだけにある。

- `d35ab38d` `P2 verification: W comparison script, Spot job for the two-pass solve, page-file room in the run wrapper`
- `6e0ef80b` `P2 verification: W EV comparison script (control fit, loss, call value, where calls go)`
- この節のcommit（subjectは`P2 verification: W solved on Spot, comparison method and our own numbers`）

`crates/`の変更は、実験専用のexample `node_ev_cards`（`dba6ff3c`）だけ。

### 結果の要点（私たちのsolverの数値だけ）

1. **元の木を削らずに解いた。** Preflopの判断5,142、2000 + 2000 iteration。1回目は64 threadで2時間17分（記憶の山29.7 GiB）、2回目は32 threadで3時間40分（20.7 GiB）。
2. **最後の解の評価**：NashConv 0.00205、held 0.00135（単位は条件の`payouts`と同じ）。
3. **thread数とinstance**：1 iterationは8 threadで20.6秒、16で11.8秒、32で6.1秒、64で3.9秒。32から64で時間は0.64倍にしかならない。
4. **Spotの回収**は、本番で1回（1回目のpassが終わった直後）。passの境目だったので、失ったものは無い。
5. **費用**は約4.5 USD（上限は11.83 USD）。instance、volume、launch templateは残っていない。
6. **比較**は、1回目、2回目の1000 iteration、最後の3点で行った。数値はlocal-only。賞金表は推定である。

### 実行しなかったこと

- 「時間が余れば」の全員25bbの解。指示のとおり行わない。
- 外部の解に合わせる調整。何もしていない。

## 実行可能性メモ（記録とコードだけから。solveはしていない）

### 6人の決勝卓での外部の解との比べ

2026-11-19に別の報告として送り、指示書の6人の決勝卓での外部の解との比べに反映された。そこに書いた記憶の値（8.7 GB）は、上の「外部の解との比べ：木の照合」の節で訂正した。GTO Wizardから読んだ内容を含むので、commitには入れない。全文は`E:\solvers-data\p2-verify\w\feasibility\NOTE.md`にある。

### sizeを挟む方法の検証

- **line**：100bb cashの卓の`fold/fold/fold/raise/fold/call`（BTNがopen、BBがcall。BTNがposition内）。flopのpotは5.5bb、SPRは17.7。36本の中で到達確率 × potが最も大きい（`bench/select_lines.py`、選んだ結果は`E:\solvers-data\hind\runs\abs2\p1-K1\selection\selection.json`のBTN open・BB call）。1 sizeのHU Postflop solverが16 flop分、手元にある（`E:\solvers-runs\abs2\p1-K1\aws\results\out\L01-raise\`）。SRPの複数sizeのHU Postflop solverは、費用のため作っていない（`phase4.md`）。
- **道具**：HU Postflop solverの設定は`bench/p1_leaf.py`（menuの表）と`bench/p1_tasks.py --menu NAME --local-menus PATH`で作り、`bench/aws/p1_run.py`が`solvers solve`と`export`を呼ぶ。片方だけm sizeにするには、木のscriptで`in_position`（または`position == "BTN"`）を条件にして、たとえば`flop, turn, river when in_position { replace bet [33%, 50%, 75%, a] }`を、回数の上限の行より前に書く。`in_position_to_last_aggressor`はHU Postflop solverでは常に偽なので使えない。`--local-menus`で足せるので、commit済みのコードは変えなくてよい。
- **1 sizeの記録**：c7a.8xlarge、1 flopに4 thread、同時に8 flop、上限3分、目標0.3% pot。SRPの線は16 flopすべてが3分の上限で止まった（75〜225 iteration）。1 flopは180〜260秒、1本で約55分。止まった時点のNashConvは、BTN open・BB callでpotの約2%で、目標に届いていない。
- **BTN open・BB callの木と記憶の見積り**（1 size）：

  |flopの種類|node|f32|i16-f32avg|i16|
  |---|---:|---:|---:|---:|
  |monotone|79万|5.1 GiB|3.9 GiB|2.7 GiB|
  |two-tone|168万|10.6 GiB|8.0 GiB|5.5 GiB|
  |rainbow|276万|17.2 GiB|13.1 GiB|8.9 GiB|

- **このPCでの時間**：16 threadのこのPCは、cloudの4 threadより1 flopあたり約2.1倍速い（3betの線の記録）。100bbのSRPの木は、0.1% potまで250〜575 iterationかかった（`p1-perf-2026-10`）。収束させた1 sizeのBTN open・BB callは、1 flopあたり5〜8分と見込む。
- **m = 2、3の見積り**（測定ではなく、木の数え上げ）：片方の全streetのbetをm sizeにすると、1 sizeの約2.9倍（m = 2）、約6.4倍（m = 3）。flopだけなら約1.4倍、約1.9倍。記録では、position内のflopのsizeを2から4にしたとき記憶が2.4倍になっており、この見積りは低めの可能性がある。
- **記憶の決まりに収まるか**（約9.8 GB）：`auto`はRAMの80%まで使ってf32を選ぶので、`[run] memory`か`[solver] storage = "i16"`の指定が要る。
  - 1 size：i16ならどのflopも収まる（rainbowは8.9 GiBで際どい）。
  - m = 2、全street：収まらない。
  - m = 2、flopだけ：i16で、monotoneとtwo-toneのflopは収まる。rainbowは収まらない。
  - m = 3と、両者ともm sizeの木：収まらない。
  - i16は0.1〜0.3% potより下に収束しないことがある（`docs/nlh-input-v1.jp.md`）。
  - 収める方法：flopだけをm sizeにする、raiseを100%の1つにする（`r100`）、flopを減らす。

### 現行設定でのseedの入れ替え

- **seedの対は手元に無い。** 現行設定（`olh`、16 × 4、49群）の全体の解は、どれもseed 0で作っている。製品の設定にはseedの項目が無い（`l1_seed`は0に固定）。
- 近いもの：
  - 前の作業の基準の解：100bb cashの卓から6人の決勝卓（自前の条件）までの1回目・2回目。seedは同じで、対ではない。Preflopのprofileだけが残っていて、Postflopのstoreは無い。場所は`E:\solvers-data\hind\runs\abs2\p1-K{k}\ref\results\K{k}\`。
  - 前の作業の製品の設定の解：下の表。手元にあるのは`solution.mwsol`（Preflopだけ）で、`checkpoint.mwckpt`とPostflopのstoreはS3に上げたものだけである（今もあるかは確かめていない）。
  - 1本ずつのseed違い：`E:\solvers-runs\abs2\own-K1`・`own-K6`は、製品の解のレンジでlineごとにflopの近似を学習し直したもの（seed 1）。診断の文字のファイルだけが残り、storeは消してある。
- **製品の設定の解**：

  |条件|場所|`solution.mwsol`|時間|記憶の山|NashConv|
  |---|---|---:|---:|---:|---:|
  |100bb cashの卓|`E:\solvers-runs\abs2\p4-K1\aws\results\K1\`|21,543,387 byte|8:12:37|23.4 GB|0.04232|
  |6人の決勝卓（自前の条件）|`E:\solvers-runs\abs2\p4-K6\aws\results\K6\`|22,692,252 byte|5:31:52（中断をはさむ）|14.5 GB（再開後）|0.002404|

  どちらもcloudの32 thread、7000 iteration（1回目1000、2回目6000）。同じ場所に`pass1.profile.json`、`export\profile.json`、`run.toml`、`manifest.json`、診断がある。
- **2つ目のseedを作るには**：`trunk_solve`を基準の解と同じ2回の手順で動かし、`--l1-seed 1 --seed 1`を付け、`--output-profile`と`--output-postflop`で保存する。100bb cashの卓は1回約3時間・記憶23.5 GB（cloudの記録）で、このPCの記憶の決まりに収まらない。6人の決勝卓（自前の条件）は13.9 GBで、これも今の空きでは収まらない。6人で stack 25/60/15/40/10/20 の chip EV（12.4 GB、約1時間）も収まらない。

### 組の決め方の比べ直し

- **手順**：`bench/aws/matrix_run.py`が、lineごとに`trunk_solve --fixed-profile --fixed-lines LINE --iterations 2000 --l1-boards 32 --l1-seed 1 --seed 1 --threads 4`で学習し、`l1_leaf_diag`（2048 board）で診断する。固定の組は`--l1-relative-reach reference --l1-relative-reference <S0のstore>`を足すので、製品の組の決め方の学習が先に要る。128 boardの段は`--l1-boards 128`。設定は`E:\solvers-data\hind\runs\abs2\specs\p2a1`（製品の組の決め方・固定の組・leafに入ったときのrangeだけで組を決める決め方）、`p2b`（固定の組の128 boardと8000 iteration）、`p2d`（製品の組の決め方の同じ段）。
- **結果**（100bb cashの卓、手のまとめ方の誤差、% pot）：標準の段で製品の組の決め方 1.70、固定の組 2.14（差+0.44 ± 0.11）。128 boardの段（12本）で製品の組の決め方 1.43、固定の組 1.72（差+0.28 ± 0.11）。全員50bbのcashから6人の決勝卓（自前の条件）までは`phase3.md`。
- **1本の時間と記憶**（100bb cashの卓、cloud、4 thread、同時に8本）：

  |帯|製品の組の決め方 標準|固定の組 標準|製品の組の決め方 128 board|固定の組 128 board|
  |---|---:|---:|---:|---:|
  |SRP|940秒、2.1〜2.3 GiB|1,215秒、2.2〜2.5 GiB|4,280秒、3.7〜4.1 GiB|5,340秒、3.9〜4.2 GiB|
  |3bet|496秒|612秒|2,114秒|2,384秒|
  |4bet|219秒|292秒|743秒|903秒|

  固定の組の時間は、参照にする製品の組の決め方の学習を含まない。診断は25〜37秒、約2 GiB。このPCの6人の決勝卓（自前の条件）の測定（4 thread、同時に約3本）では、SRPの製品の組の決め方の標準が6.5〜12分、128 boardが25〜44分、固定の組の128 boardが31〜52分。
- **手元に残っている出力**（`E:\solvers-runs\abs2\p2-K1\`）：製品の組の決め方の標準のstoreは36本すべて（`p2a1\aws\results\out\{srp,3bet,4bet}\own-s0`）。128 boardは12本（`p2d`）。固定の組は128 boardの3bet・4betと、8000 iterationのSRPだけ（`p2b`）。固定の組の標準の段と6人の決勝卓（自前の条件）の128 boardのstoreは消してあり、診断の文字のファイルだけが残る。

### sizeの傾き

- **手元にある解**：50%・33%・75%の木の`own50-K{1,6}`・`own33-K{1,6}`・`own75-K{1,6}`（`E:\solvers-runs\abs2\`）は、全体の解ではない。製品の解のPreflopを固定し、3bet・4betの8本でflopの近似を学習し直したもの（2000 iteration、seed 1）。**Postflopのstoreは残っていない**（線が済むと消す作り）。残っているのは診断の文字のファイルと記録だけ。入力（木、profile、reach）は`E:\solvers-data\hind\runs\abs2\p5\<名前>\input\`にある。
- **保存したstoreを、bet sizeを少し動かした木で評価できるか**：今のままではできない。
  - storeの読み込み（`l1/pass.rs`の`read_average`）は、ゲームのfingerprintと、leafごとの配置のhashを確かめる。fingerprintは設定全体から作り、flop以降のsizeを含む。配置のhashは、nodeごとのslotの位置だけから作り、金額を含まない。
  - sizeを50%から45%に動かすだけ（行動の数は同じ）でも、fingerprintが違うので拒まれる。sizeを足すと、配置も違うので拒まれる。
  - Preflopのprofileは行動の名前で合わせるだけなので、動かした木でも読める。
  - `l1_leaf_diag --rebind-postflop`は、全leafの配置が同じならfingerprintを付け替える。用途は「同じゲームだと示したあとの付け替え」で、sizeを動かす使い方は本来の用途の外になる。
- **木の形が変わる場所**：flopの近似の規則は回数で上限を決めていて、`jam`や`merge`は無い。形が変わるのは、sizeがstackで切られてall-inと一つになる所だけで、主にSPRの低いleafである。
- **実験専用の道具に要ること**：2つの木を作り、nodeごとに手番・street・子の数が同じか確かめる。違うleafは一覧にして、除くか、行動の名前で対応させる。storeのfingerprintを付け替え、新しい木で評価する（終端の損得は新しい金額から計算し直される）。
- **評価1回の時間**：100bb cashの卓の`--evaluate-profile`の記録は無い。今回の10月の設定（slot 3,264万、1024 board）は93〜116秒、記憶の山2.1〜2.2 GB。100bb cashの卓はslotが約10倍（3.25億）なので、10倍前後と見込む。`l1_leaf_diag`は1本あたりcloudで20〜37秒、このPCで35〜72秒。
