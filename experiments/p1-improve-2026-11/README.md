# Heads-up Postflop Solver：2026年11月の改善と採否

`p1-improve-2026-11` に集約した、11月10日の事前計測と11月22日の全9回の実験記録。**製品に入ったのは、指定した線の解き直しと盤面reportの3つの変更。通常の解法は従来どおりDCFRである。** 実験の最終検証は `b9bdbc6f`。作業状態は [SOL-32](https://linear.app/sapphire2/issue/SOL-32)、10月までの採否と受入条件は[性能計画](../../docs/plans/p1-performance.jp.md)・[資源効率計画](../../docs/plans/p1-efficiency.jp.md)を参照。

## 目的別に選ぶ

| 目的 | 判断 | 何が改善し、どこまで使えるか |
|---|---|---|
| 到達しにくい線を詳しく解く | 製品・明示指定 | [`solvers relock --freeze-upstream --line`](line-resolve-product-20261110/README.md) は、親の行動を固定したうえでその先だけを反復し、その線のpotを基準に停止する。手元のturnの一例は1.76→0.30秒。元の木全体の均衡を改善する操作ではない。 |
| 同じ盤面reportを早く返す | 製品 | [使う手だけのOOP equity](report-equity-20261122/README.md)、profileなしで[全木の閲覧indexを作らない](report-root-only-20261122/README.md)・[子孫の表示情報を作らない](report-builder-metadata-20261122/README.md)。最後の変更単独で受入機の4-bet flop・0.1% pot到達が2.108→2.012秒。3反復の起動時間と目標到達時間は別で、各変更の倍率は掛け合わせない。 |
| 既存のsolverで多数の盤面を解く | 運用・RAMに余裕がある場合 | [32論理CPUで4面をまとめる](board-throughput-20261122/README.md)。同じ品質なら直列比でturnは2面並列で23%、flopは4面並列で34%短縮。別の8面では目標を0.10→0.075% potに厳しくしてほぼ同じ時間。単一boardの高速化ではない。 |
| 保存した解を別の盤面で引く・保存量を減らす | 既存の保存形式／研究用の照会 | [両席のrange重みを保つスート置換](board-orbits-20261122/README.md)なら[代表の保存方策を実カードで照会](orbit-path-lookup-20261122/README.md)できる。独立に解いた2戦略が一致するという意味ではない。[`no-rivers`](river-output-cost-20261122/README.md) はファイルを小さくするが、後からriverを解き直しても元の保存方策にはならない。 |
| 小さいriverで、解の誤差を独立に調べる | 検算用・既定にはしない | [定和なら単一のsequence-form LP](river-lp-dual-20261122/README.md)。[レーキで利得和が変わると零和化は元ゲームの保証にならない](river-rake-certificate-20261122/README.md)。その場合は[元の全合法行動に対する両席の最適応答（BR）で検算](river-support-repair-20261122/README.md)する。 |
| 複数のレーキ・私札rangeにまとめて答える | 研究用・多数の要求に限定 | [101のcapに品質を保証する費用](paired-cap-cost-20261122/README.md)、[固定方策の正確なEV・BRを全件返す費用](exact-range-vectors-20261122/README.md)は別の測定。後者は17×17通り・2 capで548→354 msだが、同じ添字の34件では利点なし。各入力を新たに解いた時間ではない。 |
| より少ない時間・メモリで通常のDCFRを置き換える | 今回は不採用 | [小確率の切捨て](threshold-20261110/README.md)は多くの例で品質が悪化。[途中でregret精度を上げる方法](precision-promotion-20261122/README.md)は固定f32より遅くピークも増えた。[片席を自由に修正](free-flow-20261122/README.md)すると2条件で誤差は半減したが、[同品質までの全費用](free-flow-cost-20261122/README.md)では通常DCFRが速く、メモリも少ない。 |

**比較の読み方:** 品質は元のゲームで両席のBRを測る。レーキで利得和が変わるときの `NashConv/2` はゼロ和exploitabilityの保証ではない。時間は、受入機での同品質比較、手元の局所計測、保存済み方策の照会を区別した。11月22日の[Spot全4台の累計推計](wave3-20261122/spot.json)は **$0.436324／予算$20**（EC2・gp3・公開IPv4。税・転送・エージェント利用料を除く。請求確定額ではない）。第4回以降はクラウドを起動していない。

**根拠をたどる:** 以下の各回から、全62件の実験・調査・事前条件のディレクトリに直接移れる。各回末の「次の比較条件」は当時の実験設計で、未実施の作業指示ではない。文献は[11月10日の調査](../../docs/research/2026-11-10-p1-improvement-survey.jp.md)、[厳密解法](../../docs/research/2026-11-22-p1-exact-methods.jp.md)、[同型縮約とLP双対](../../docs/research/2026-11-22-p1-exact-reductions.jp.md)、[レーキと方策混合](../../docs/research/2026-11-22-p1-rake-and-mixtures.jp.md)にまとめた。

## 11月22日・最終回：片席修正は品質を改善するが、直接解くより遅い

- [レーキ込みの元ゲームで片席の全方策を許した検証](free-flow-20261122/README.md)。相手を最新DCFR方策に固定し、全手・全合法行動に対する両席BRを使用。330-chip capのIP、1,500-chip capのOOPは、最新方策から両席の逸脱利得和をそれぞれ0.000104626→0.000041708 BB、0.000098463→0.000042986 BBへ半減できた。いずれもstockへの読戻し後も半減。反対の席だけを変える2条件では、実行可能な応答による厳密下限が半減目標を上回った。両席同時の変更を排除する証拠ではない。
- [同品質を利用者が取得するまでの費用](free-flow-cost-20261122/README.md)。新規のゲーム構築・donor取得・LP・方策書出し・stock再生・読戻し込みのWindows中央値は、通常DCFR / 修正が330 chipsで0.239 / 1.326秒、1,500 chipsで0.215 / 1.308秒。計算子processの最大working setも約7.1→79 MiB。反復数の減少は実時間の短縮にならず、この実装は不採用。製品変更・クラウド受入なし。

**検証・終了:** Windows x64、`CARGO_BUILD_JOBS=3 RUST_TEST_THREADS=1`。fmt、CLI build、workspace clippy（`-D warnings`）、workspace test（67 targets、1,316 passed、0 failed、39 ignored）、文書検査（38件）通過。利用者の指定でこの検証を最後に `gate stop`、対象の継続automationのみ無効化。担当workerは `succeeded / exited / released`。AWS起動なし。専用profileで07:49:45 UTCに照会した有効17 regionの対象タグの未終了instanceは0（請求額の照合ではない）。

## 11月22日・第8回：別盤面のレーキ曲線と、回答を受け取るまでの費用

起点 `90e79271`、[事前条件](cap-vector-sweep-20261122/protocol.md)。保存方策を評価する時間と、新しい均衡を求める時間は別に扱う。

- [二重ペア盤面の独立検証](paired-response-spans-20261122/README.md)。75% bet-callの実徴収がcap 749／750／751で749／750／750 chips。全101件の両席のEV・完全BR・逸脱利得が元の終端表と最大8.89e−16 BB以内で一致。端点の全手の最適行動が異なれば分割することで完全評価101→40件、全回答読戻し269.09→243.77 ms、peak 41.89→39.24 MiB。単独cap 750は215.22→216.50 msで不採用。
- [計算部分と一回の利用費を分けた追試](cap-vector-sweep-20261122/README.md)。最初のriverで終端値だけを補間し、全cap・全手で最大を取り直すと計算部分は27.32→2.85 msだが、全費用は0.937倍で不合格。そこでGit保存の元ゲーム・方策を同じ条件で検証し、各終端の勝・分・敗に相手の到達を集める独立readerを比較。NumPyを初めて読み込む場合に対し、標準Pythonは1件202.22→92.33 ms、101件205.30→141.25 ms、peakはそれぞれ0.647／0.638倍。製品や起動済みprocessの高速化ではない。
- [配布済みrange回答からの選択読込み](selected-range-read-20261122/README.md)。両形式を全体認証し、最後の1件または32件を逆順に出力。完全回答は同一だが共有形式の実時間は1.047／0.938倍でいずれも不合格。生成時に得た改善を別の利用者の読込みまで外挿できない。
- [片席に任意の方策を許すと以前の証明は使えるか](unrestricted-seat-20261122/README.md)。以前の手別2時点混合に対する応答を固定し、**全**実現方策に対する最小値を元のチップ利得から有理数で計算。4条件とも使える下限は0、片席修正で逸脱利得和を半減できるかは未決。[文献と適用条件](parametric-payoff-sources-20261122/README.md)。

**検査・資源:** Windowsで `cargo fmt --all --check`、`cargo build -p cli`、`cargo clippy --workspace --all-targets -- -D warnings`、`cargo test --workspace`（67 targets、1,316 passed、0 failed、39 ignored）、`python -B tools/check_docs.py`（38文書）が通過。製品crate・配布設定は変更なし。担当3 workerは `succeeded / exited / released`。AWS起動なし。専用profileによる07:34:13 UTCの照会で、有効17 regionの対象タグの未終了instanceは0。請求額・残額の確認ではない。

次の検証条件：cap 330／1,500・両席それぞれについて相手を最新方策に固定し、自由席の全sequenceに非負の実現確率と親子の保存則を置く。相手の全行動を含むLPで新たな応答を取得し、元ゲームで厳密な下限と実行可能な上限を確認する。上限が最新値の半分以下のときだけstock再生と、donor取得・構築・出力込みの通常DCFR同品質比較に進む。既済の2時点混合は再試験しない。

## 11月22日・第7回：レーキ付き2時点混合の限界と正確な一括回答

起点 `0cf18d6e`。[事前条件](continuous-hull-20261122/protocol.md)、[LPの双対値と多重アフィン境界の一次資料](continuous-hull-sources-20261122/README.md)。以下は元のゲームでの両席の最適応答（BR）と、Windowsで利用者が回答を読み戻せるまでの実測。製品の既定・均衡・受入機性能の変更ではない。

- [片席の全私札に独立した混合率を許す](hand-hull-lp-20261122/README.md)：相手を最新に固定すると、逸脱利得の和の最小値はcap 330でOOP／IP 0.000094553／0.000068056 BB、cap 1,500で0.000066277／0.000091817 BB。元利得の完全BRで上下界を検算し、幅は最大6.94e−13 BB。4件とも最新値の半分には届かず、新規donor取得・構築・stock読戻し込み1.30–1.49秒。
- [両席を同時に手別混合しても半減できない](continuous-hull-20261122/README.md)：応答を1個に固定した局所判定では早期重み1/2048までしか排除できなかった。元利得の交差項と手別の相手応答を含む緩和で全域を判定。保存した応答を有理数で独立検算した下限は0.000053479129／0.000057325901 BBで、それぞれの半減目標0.000052313245／0.000049231600 BBを上回る。改善そのものを否定する結果ではない。他の時点・ゲームは対象外。
- [32件の実カード置換の完全な回答を小さく保存](shared-range-answer-20261122/README.md)：元の方策を1回だけ格納し、元ファイルなしで各対象の両席全方策・BRを復元。906,444→30,781 B、完全展開までの時間は対の中央値0.874倍、ピーク0.921倍。単独は0.971倍で時間条件を満たさず。均衡の再計算ではない。
- [101個のレーキcapに対する正確な両席のEV・BR・逸脱利得](cap-response-spans-20261122/README.md)：端点で両席の全手の最適行動が一致する区間だけを補間。不一致区間を分割し、全評価は101→33 cap。全101件の独立検算で最大差1.34e−15 BB。回答読戻しまで369.98→325.29 ms、ピーク35.57→35.62 MiB。

**検査・資源:** 製品crate・依存・CLIの変更なし。Windowsで `cargo fmt --all --check`、`cargo build -p cli`、`cargo clippy --workspace --all-targets -- -D warnings`、`cargo test --workspace`（67 targets、1,316 passed、0 failed、39 ignored）、`python -B tools/check_docs.py`（38文書）が通過。Git保存の元ゲーム・donor・証明書だけでも両capの有理数判定を再現。3 workerはOrcaで `succeeded / exited / released`。AWS起動なし。専用profileの07:09:56 UTC読取照会では有効17 regionの対象タグの未終了instanceは0。請求額・累積残額は未確認。

次の比較条件：[別の実カード履歴での正確なcap曲線](cap-response-spans-20261122/README.md)。二重ペア盤面の75% bet-call、750-chip徴収折れ点、25／27手、既存のcap-750方策を固定し、700–800 chipsの全件と1件を分ける。両席6値を元の木で全件照合し、構築・読戻しを含む壁時間0.90倍以下かつ実ピーク1.10倍以下を満たした用途だけを次の候補とする。現段階で製品化・AWS受入は行わない。

## 11月22日・第6回：方策を固定し、異なる入力に答える費用

起点 `8b5960af`。[事前の比較条件](range-cache-20261122/protocol.md)。いずれも新しく均衡を求める時間とは区別する。

- [118／129手のriverで両席の実カードを同時に置き換えた32件](range-cache-20261122/README.md)：新たな衝突を含む全配札と元の木の両席BRを独立検算。0.1% potを満たす保存方策は16/32。差分更新は32件の終端計算を0.710→0.222 msに短縮したが、初期cache・全方策の出力と読戻しを含む実時間は31.27→30.25 ms（対の中央値0.953倍）、1件は22.28→22.53 ms。規定の0.90倍にどちらも届かず不採用。新しい均衡を解いた結果ではない。
- [レーキと両席の私札重みを同時に変えたときの保証](joint-domain-20261122/README.md)：330-chipで得た方策を固定。奇偶別のcap端点と両席の重みの4隅、計16組の元利得・両席BRから、101のcapと連続する重みの全域で `NashConv/2` は0.078495% pot以下。505組を直接検算。0.05%を求めると同じ境界では1組も保証できないが、実際には384組が合格した。donor付近で区間を分け、判定できない123組は全木で評価すると、合否が505組すべて一致。準備から方策・回答の読戻しまでの中央値は566.65→410.56 ms、実ピークは35.98→35.82 MiB。
- [合否でなく両席のEV・完全BRを全件返す場合](exact-range-vectors-20261122/README.md)：相手range・cap・方策が同じときだけ、自分の各手の評価を再利用。2つのcapで両席の重み17×17通りをすべて要求すると、木を評価する回数は1,156→68回、Windows実時間548.14→353.81 ms、peak 36.50→36.02 MiB。同じ添字の範囲だけを組み合わせる34件では68→68回で、事前の時間条件に届かない。どちらも出力全バイト一致、独立f64で全6値の最大誤差4.45e−16 BB。
- [レーキで利得和が変わる元のゲームで異時点の方策を混ぜる](raked-cross-time-20261122/README.md)：0.1%・0.001% potの初回到達時に得た各席の実現確率を独立に混合。330・1,500 chipsの両方で、36組中最良は両席とも最新の方策で、品質半減の条件に届かない。相手が最新方策に対するBRを変えないと仮定して手別の混合先を選ぶ追試でも、候補4組は元の両席完全BRでかえって悪化した。ただし1個の応答から得た下限はいずれも0以下であり、手別の混合全体が不適合という証拠ではない。
- [検証済みの解を一時ファイルの同じハンドルから読む対話](orbit-spool-dialog-20261122/README.md)：全解をRAMに持った前回と違い、64 KiBずつ書き、既知のdigestが一致してから4質問に答える。[OSとAPIの保証範囲](orbit-spool-sources-20261122/README.md)。時間（終了・cleanup込み）はmono 115.73→67.69 ms、rainbow 211.52→112.55 ms、peakは単発比1.005／0.998。初答はどちらも遅くなり、一時領域は論理10.2／15.8 MB必要。入力の置換・削除後も全回答一致、digest異常は回答前に拒否。Windowsの私的試作であり、製品・他OS・異常終了時の保証ではない。

**検査・資源:** 製品crate・依存・CLI・配布物の変更なし。Windowsで `cargo fmt --all --check`、`cargo build -p cli`、`cargo clippy --workspace --all-targets -- -D warnings`、`cargo test --workspace`（67 targets、1,316 passed、0 failed、39 ignored）、`python -B tools/check_docs.py`（38文書）が通過。3 workerはOrcaで全員 `succeeded / exited / released`。AWSを起動せず。専用profileの06:39:56 UTCの読取照会では有効17 regionの対象タグの未終了instanceは0。請求額・累積残額は未確認。今回のローカル結果は受入機での製品高速化を意味しない。

次の比較条件：レーキ330・1,500 chipsの同じ2時点を保ち、片席の各手に別々の混合率を許し、相手の最新方策を固定する。元の両席の利得和を使い、相手の可能な全応答を含むBellman不等式付きLP（または完全BRによる分離）で、最小 `NashConv` の上下界を両方得る。下限が最新値の半分を超えればその席・ゲームに限って棄却。上限が半分以下ならstockに戻して完全BRを検算し、donor取得・方策構築・出力までの同じ実時間で通常DCFRと比較。上下界が目標をまたぐ場合は未決のまま。片席の結果を両席が同時に変わる場合へ拡張しない。

## 11月22日・第5回：両席のrangeが変わるとき、元の方策を使えるか

起点 `65e899d9`。[事前条件](weighted-domains-20261122/protocol.md)と[実行・両席の元利得・再現手順](weighted-domains-20261122/README.md)。以下はWindowsの小さいriverに関する局所検証。元方策を持っている場合の照会と、新規のsolveを区別する。

- [別の重み付きriverで、新しいdonor取得から全方策の読戻しまで](paired-cap-cost-20261122/README.md)：`Qd Qs 9c 9h 4d`の75% bet-callで実際の徴収額の折れ点750 chipsを確認。700〜800 chipsを奇偶・折れ点で分けた。通常DCFR→証明方式の時間中央値は単独22.61→28.57 ms、10刻み11件32.02→40.81 ms、全101件118.54→94.13 ms。101件だけが事前の時間・peak条件を満たし、peakは9.88→8.51 MiB。202組の異なる方策・対象capを元の両席BRで検算。全件が範囲内で通常DCFRへのfallbackは発動せず、その場合の費用は未検証。
- 330-chip capでOOP `4h4d`の重みを半減すると、元均衡をそのまま使ったIPの逸脱利得は0.099293 BB、`NashConv/2`は0.827440% pot。広い区間は不採用。一方、両席から1手ずつを独立に最大1/64だけ減らした289設定は、互換な配札の質量で補正した4隅の両席BRで全件0.1%以下。保存方策と可否を読めるまでの中央値は全件を直接評価する488 msから371 ms、peak 39.14→38.93 MiB。単独では342→348 ms。新しい方策を得た時間ではない。
- 全終端で互換性と両利得が等しい手の間で両席の重みを1/8ずつ移した。各手の行動確率をそのままコピーすると0.417445% pot。移動前の重みで**自分の過去の行動を含む実現確率**を平均して戻すと、元の両席EV・BR・逸脱利得が独立f64で一致。均衡でない対照でも最大差1.34e−15 BB。個々の手が元の頻度を維持するとは限らない。
- 元rangeに無い手への置換では、旧相手とだけ照合すると両席の新しい手がともに`2c`を含む例を見落とす。新しい手同士を含めて比較し、正例を受理・この反例を拒否。違いの出た各席1手だけを**全相手・全行動**に対して再評価し、残りは前の計算を再利用すると、配札を除く向きも戻す向きも元の木の完全BR・EVとの差は最大4.45e−16 BB。分母の補正だけでは最大0.00600 BBずれる。小さい例では差分検出と再評価の合計は全評価より遅く、時間短縮としては採らない。
- [確かめたバイト列そのものから次の手を読む対話](orbit-owned-dialog-20261122/README.md)：入力を一度読み、既知のSHA-256と一致した同じバッファから4回の質問に答える。元ファイルを置換・削除しても回答一致、digest違いは最初の回答前に拒否。mono・rainbowの時間は単発4回の0.523／0.459倍だったが、実ピークが1.424／1.292倍となり、事前上限1.10倍を両方で超過。製品に入れない。

**検査・資源:** 製品crate・依存・CLIは変更せず。Windowsで `cargo fmt --all --check`、`cargo build -p cli`、`cargo clippy --workspace --all-targets -- -D warnings`、`cargo test --workspace` が通過（build jobs 3、test thread 1、67 targets・1,316 passed・0 failed・39 ignored）。`python -B tools/check_docs.py` は38文書を通過。今回AWSを起動していない。専用profileを使った06:10 UTCの読取照会で、有効17 regionの対象タグの未終了instanceは0。これは請求額の確認ではない。

次の比較条件：`river-lp-dual-20261122/medium.toml`（118/129手）の元の実カード履歴に、両席同時に1手ずつ置換する要求を与える。各席で元の手をstock順、未使用の合法2枚をrank/suit順に取り、候補選択にBRを使わない。同じ利用者指定の保存方策に対して、全要求ごとのnative全木評価と、初回の座席別cache代・置換と衝突の特定・局所再評価・出力代を含む方法を、1件と32件で比較する。新カードに接する全行・列を検査し、「新手同士の1セルだけ」と仮定しない。両席のEV・BR・利得、方策と結果ファイルのreadback、wallとpeakを照合できるまでAWS・製品変更を行わない。

## 11月22日・第4回：レーキ変更後にどこまで解を使えるか、対話照会と実メモリ

[事前条件](wave4-20261122/protocol.md)。比較対象は、解が変わるレーキ変更、同じ保存済み方策を読む照会、同じreportのメモリ測定。いずれもローカルの検証であり、既定の変更・AWS時間の受入ではない。

- [レーキ設定を変えて既知の方策・supportを移した9組](rake-transfer-20261122/README.md)：元のゲームの両席BRで0.1% potを満たしたのは299→330 chipsの1組だけ。0.001%は0組。許されたsequenceだけを移して確率を解き直す方法も9組すべて不適合。一方、同じ299-chip方策のまま、pot・メニュー・カード・両rangeを固定した5%レーキの**300〜400 chips全101設定**では、奇数・偶数別の端点の両席BRから `NashConv/2` の上限を**0.092213% pot以下**と確認。全101回解いたのではない。端点4件と未使用の内点2件でstockを実行し、内点の全終端利得も整数で検算した。
- [次の質問が前の答えで決まる4回の対話](orbit-dialog-20261122/README.md)：各質問の前後で全ファイルをハッシュし直す常駐経路は単発4回の2.96倍（mono）・2.42倍（rainbow）の時間。全回答一致でも遅いため、この実装は不採用。CFRを回さず既存の方策を読んだ時間。
- [一次資料：均衡の存在、固定supportの検算、support自体の探索の違い](wave4-20261122/support-sources.jp.md)。特定の相補pivotの停止定理は、上限を決めた局所修復が成功する保証ではない。
- [元利得に基づくsupport修復](river-support-repair-20261122/README.md)：前回19候補すべてが失敗した330-chip capで、IPの`8c6d`のfoldを候補から1個外すと、元の全逸脱に対する両席の数値証明書が得られた。1,500-chip対照と未使用915-chipでは修復不要。3件の独立f64で各席偏差利得の絶対値は最大4.45e−16 BB。near-capは既存seedから検算込み159 ms、通常DCFRの0.001%到達は47 ms。異なる精度であり高速化ではない。
- [Windowsで変更を禁止して保持する対話照会](orbit-dialog-lease-20261122/README.md)：同じ2ファイルを開いたまま4回の質問に答え、全結果一致。全ハッシュの再読なしでmonoの対話は131.6→27.7 ms、rainbowは193.9→45.9 ms。子processの実ピークは単発比0.998／0.995。書込・置換を拒否するローカルWindows専用実験であり、製品daemon・他OSの保証ではない。
- [広いflopでどの工程がメモリを占めるか](report-phase-memory-20261122/README.md)：32 threads・3反復のSRP／3-betで、木構築後の瞬間working setは111／234 MiB、arenaの確保・初回アクセス後は3,902／2,304 MiB。両席の評価とCSV照合を含む。CFR後からreport行完成までのピーク増は34／8 MiBにすぎず、最後にregretを解放するだけでは観測ピークの1%も削れない。
- [donorを新規に解き、回答ファイルを読めるまでの比較](rake-domain-cost-20261122/README.md)：同じ0.1% pot以下を要求し、通常DCFRも1プロセスで全件を逐次処理。101設定は225.08→100.19 ms、最大working set 11.27→9.09 MiB、単一設定は逆に25.11→51.61 ms、6.84→8.93 MiB。両方式の202組の元ゲーム方策・両席BRと、通常法が停止する前の1,636時点を独立検算。元の1盤面を超える性能受入ではない。
- [前の自分の行動から最後の戦略和を復元する案](average-flow-residual-20261122/README.md)：実際のf32で4,360値中4,002がbit不一致、9/10時点で負の和が発生。無補正は棄却。[差分を1 byteで保存し例外は原値を戻す追試](average-flow-corrections-20261122/README.md)は全値をbit復元できたが、戦略和に限っても節約は1.68〜6.15%。事前の10%を10件すべてで下回り、実行中のarenaには採用しない。

次の比較条件は、同じ101設定の再計時ではなく、未使用の重み付きriver・別メニューで、実際の終端徴収額の折れ点をまたぐ範囲。折れ点・奇偶で区間を分け、0.1%に届かない区間は通常DCFRで補い、その費用も含めて全要求の方策・両席BR・回答時間・ピークを比べる。1設定と密な一括照会の結果から中間件数の損益分岐を推定しない。
具体例は[`paired.toml`](river-sequence-lp-20261122/paired.toml)の `Qd Qs 9c 9h 4d` と両レンジを固定し、初手betを75%だけ、raiseをall-inとする5% flop-dealt・1チップ単位切り捨てのriver。開始pot 6 BBの75% bet-callの徴収額750 chipsを**stock終端出力で確認してから**、700〜800 chipsを対象にする。新規donorは750 chips、要求を750単独／700から10刻みの11件／全101件とし、各組でdonor取得・fallback・成果物readbackを利用者の実時間に含める。独立盤面で品質・時間が再現するまでクラウド受入・製品化は行わない。

**検査（Windows、研究用コード・証拠のみ）:** `cargo fmt --all --check`、`cargo build -p cli`、`cargo clippy --workspace --all-targets -- -D warnings`、`cargo test --workspace`（67 targets、1,316 passed、0 failed、39 ignored）。build並列3、test thread 1。`python -B tools/check_docs.py` は38文書を通過。製品crate・feature・依存・配布物は変更していない。この回の計時はすべてローカル。AWSは起動せず、専用profileの読取照会では05:28 UTCに有効17 regionの対象稼働instanceは0。これは請求額の確認ではない。

## 11月22日・第3回：配られたカードを含む照会、レーキ、report構築

起点 `62e0cbb4`。[事前に決めた対照と棄却条件](wave3-20261122/protocol.md)、[均衡・レーキ・方策混合の一次資料と反例](../../docs/research/2026-11-22-p1-rake-and-mixtures.jp.md)。今回の変更は「保存した同じ方策を速く読む」「同じ解を速く報告する」「解そのものの誤差を減らす」を区別する。

| 対象 | 採否と観測 |
|---|---|
| [実際のturn・riverと手札の照会](orbit-path-lookup-20261122/README.md) | 実験用helperに採用。代表のfull `.sol`を変えず、文字どおりに配られたcardを追跡。150反復で保存済みの同じ方策のriver照会がrainbowで1.916秒→45.8 ms、monotoneで1.190秒→21.7 ms。peak RSSは412→50 MiB、250→20 MiB。二つの小さい木で5,072,575確率がbit一致し、独立に展開した両席EV・BRの差は0。別盤面で独立CFRを走らせた解との同一性や、CFR自体の高速化ではない |
| [製品の盤面report](report-builder-metadata-20261122/README.md) | profile無しに採用。子孫の表示情報を作らず、元と同じ全木を解く。32 threadsで4-bet flopの0.1% potまでが2.108→2.012秒。3反復で止めた広いSRP・3-bet flopは時間0.810・0.663倍だが、これを収束時間とみなさない。通常turnは1.001倍。全10条件のCSV（計時以外）・警告・停止反復が一致 |
| [レーキを含む実際の利得を使うriver検算](river-rake-certificate-20261122/README.md) | 全合法終端・私札対で定和を確認した場合に限って単一LPを使える。5%・cap 0.299 BBの例は和が5.701 BB。変動する4条件で半差を零和化したproxyの元ゲーム誤差は0.04166・0.76039・0.56605・1.03276% pot。3/4で0.1%を満たさず、既定には不採用。元のDCFRは6/6で0.001%に到達。WindowsとLinuxで候補の元ゲームの両席EV・BR・利得は一致 |
| [実際のゲームは別の零和ゲームと戦略同値か](river-rake-interactions-20261122/README.md) | 6ゲームで各64方策組の元利得を有理数で計算。レーキ変動4例は、各席を正定数倍して相手だけに依存する項を加減する零和化を**すべて厳密に反証**。薄いcallの例では同じscaleに28/29と10/9が必要で両立しない。あらゆる一般和ゲームについての不可能性ではない |
| [零和化せずに元のレーキ付きriverの解を求める](river-rake-support-20261122/README.md) | 候補方策から95通りのsupportを作り、候補に含まれない逸脱も許したまま両席の最適応答条件を解いた。定和対照2例とレーキ変動4例中3例で数値証明書を得た。13通りで独立f64偏差利得の絶対値は最大8.89×10⁻¹⁶ BB、製品との最大差1.28×10⁻⁷ BB。near-capの19通りはすべて不適合。均衡の不存在でも、通常DCFRより速いという証拠でもない |
| [過去3時点の方策を実現確率で混ぜる](realization-hull-20261122/README.md) | 2種類のriver×2予算。全相手方策に対する最適応答で混合比を選ぶと、300反復の広いriverは座席別の最良checkpointの0.018783→0.016370% pot。一様混合は悪化。手元の同じ時間には通常DCFRが1,500反復・0.000795%まで進み、速度目的には不採用 |

**費用と検査:** [第4台の単価・終了・累積予算](wave3-20261122/spot.json)。専用profileのSpot 1台を11分38秒使い、推計 **$0.058820**。全回累計 **$0.436324／$20**（税・転送等を除く、請求確定額ではない）。インスタンス終了、付随volume等0、17 regionの再確認で対象稼働台数0。`cargo fmt --all --check`、`cargo build -p cli`、`cargo clippy --workspace --all-targets -- -D warnings`、`cargo test --workspace`が通過（Windows、67 targets、**1,316 passed、0 failed、39 ignored**）。

## 11月22日・第2回：同型盤面、単一LP、保存と再計算

基準は第1回終了時の `4d15a79a628056db579bec0f926b005070a9b4da`。[既存研究に対して増えた根拠と反証条件](../../docs/research/2026-11-22-p1-exact-reductions.jp.md)。Astraが仮説・対照・予算・採否を担当。Solはゲームの同型性・LPの双対・条件付きEVの独立検算、Terraは製品report経路と回帰試験、Lunaは一次資料の出典と適用範囲を担当した。

| 手法 | 使える条件と実測 |
|---|---|
| [レンジの重みを守るスート同型](board-orbits-20261122/README.md) | 全22,100のflopを列挙。両席の重みに応じて代表は1,755、5,252、12,519、または22,100。完全に非対称なら一つも省けない。定和riverの一例では方策をすべて移し、210個の行動確率・両席EV・BRを再現 |
| [同じ総反復予算を4代表へ](orbit-quality-budget-20261122/README.md) | 未使用8面。32 threads、8面×150反復17.452秒、4代表×150は8.723秒、4代表×300でも15.360秒。代表の最悪`NashConv/2`は0.7320→0.1149% pot、3/4面で改善したが1面は悪化。独立にCFRを回した同型面の最終方策・反復・実行時間を同一視しない |
| [代表の平均戦略で別のflopの具体的な手を照会](orbit-profile-transfer-20261122/README.md) | rainbowとmonotoneでturn/river・全actionとblockerを含めて対応を検算。独立CFRの誤差は盤面ごとに違ったが、**同じ方策**を移すと両席EV・BRの差は6条件で最大1.04×10⁻⁶ BB。実験用`transfer query-sol`で代表のfull `.sol`だけから別のboardの履歴・手に対するaction確率を取得できる。checkpoint・追加学習は不要 |
| [保存・照会を含めた利用者の待ち時間](orbit-quality-budget-20261122/README.md) | rainbowとmonotoneの計4面で各1手を照会。2代表だけを解き、開始streetでは保存済み行動ブロックだけを読むと、4面すべてを独立に解く場合の**0.510倍**で全回答を取得。同じ保存方策の3,146確率は独立の全木検算とbit一致。新しい公開cardの後は従来の全木経路で、照会自体の高速化はない |
| [スート表記を分散して2本の良い方策を選ぶ](orbit-quality-budget-20261122/README.md) | 採用条件を先に固定し、別の4組で「2表記×150反復」と「1代表×300反復」を比較。良くなったのは1組だけで、その組でも第1表記が選ばれた。時間は13.2%長く、既定にしない |
| [二つの方策を一つのsequence-form LPから取り出す](river-lp-dual-20261122/README.md) | 小さいゼロrake riverの検算用。中規模で2 LP→1 LPのwarm時間はWindows 4.324→1.023秒、Linux 3.125→0.880秒。元の全support上で独立BRを計算し、Linuxの全12方策をWindowsの製品で再評価・照合した。私札の縮約は常に速いわけではない。既定DCFRは変更なし |
| [保存コスト対River閲覧コスト](river-output-cost-20261122/README.md) | `full`/`no-rivers`でrootの停止反復・両席EV・BR・exportしたroot decisionは一致。turnの`.sol`は99.54%、flopは97.29%小さくなった。turn例では4入口を開くと時間は`full`の方が短い。`no-rivers`で再解決した結果は元方策ではない |
| [到達が低い線のハンドEVを全終端で検算](river-value-audit-20261122/README.md) | 0.1% pot到達済みでもflopの`AdKh`の条件付きEVは−50.378 BB、同じ相手へのBRは+0.271 BB。保存値の不具合でなく、局所の方策の差。該当の手・線だけを直すrootへの寄与は2.05×10⁻⁹ BB。未保存riverの再解決の利点とroot保証の限界を分離 |
| [製品reportの全木閲覧indexを省く](report-root-only-20261122/README.md) | profile無しに採用。公開4-bet flop 3面を0.1% potまで解く32 threadsの対内中央値は時間0.981倍・最大RSS 0.904倍。3-bet flop 1面を目標まで解くと時間0.994倍、広いsingle-raised potを3反復で止めた起動試験は0.928倍。通常のturnでの時間改善は見られない。全16条件で計時以外のCSVと警告が一致 |

**AWS費用（第2回・主要比較）:** [配置スコア・対象AZの単価・終了記録](river-output-cost-20261122/spot.json)。専用profileでSpotを1台、37分35秒。EC2 `$0.181555`、gp3・公開IPv4を含めて推計 **`$0.188917`**。第1回と合わせて`$0.346951`。終了を確認し、対象volume・SG・key pair・launch templateは残っていない。通信・税・割引・エージェント利用料は含まず、請求額ではない。
開始street照会の[独立追試と終了記録](orbit-quality-budget-20261122/spot-lookup.json)に同じ専用profileのSpotを6分05秒使用、推計`$0.030553`。**全3回の累計 `$0.377504`／予算 `$20`、残額 `$19.622496`**。追試のVMはterminatedでvolume・SG・key pair・launch templateはすべて0。

**回帰検証（第2回）:** Windows x64、`CARGO_BUILD_JOBS=3 RUST_TEST_THREADS=1`。`cargo fmt --all --check`、`cargo build -p cli`、workspaceのclippy（全target、warning禁止）・testは通過（67 target、**1,316 passed、0 failed、39 ignored**）。P1-onlyの`cargo clippy -p cli -p daemon --no-default-features --all-targets -- -D warnings`と`cargo test -p cli --no-default-features`も通過（**138 passed、0 failed、1 ignored**）。最初のworkspace試験ではWindowsのdaemon再起動試験2件が60秒timeoutになった。テスト用子processが2023年の固定開始時刻を報告し実CLIのlockやatomic manifestを再現していなかった既存差分を修正し、採用前／後の再起動・二重起動なしを検証した。失敗した方の試行は成功数に含めず、製品daemon・timeoutは変えていない。

## 11月22日：時間・費用・誤差を同時に比較

[一次資料の追加調査](../../docs/research/2026-11-22-p1-exact-methods.jp.md)を、11月10日の負の結果と照合した。対象revisionは `ae15da1613fb7c99191861bad8ae573e9a00cfd7`。DCFRの反復原価だけでなく、同じ木で閾値に届くまでの時間、利用者が結果を得るまでの時間を分けた。
分担は[公式model selection guide](https://developers.openai.com/api/docs/guides/model-selection)に沿い、Astraが仮説・対照・予算・採否と受入測定、Solが全木BR・LP・精度切替の実験実装、Terraが片側menuの照合とreport経路の実装・再現試験、Lunaが文献と適用条件の抽出を担当した。外部の商用解やML近似は使っていない。

| 観点 | 試験と判断 |
|---|---|
| 独立boardの並列実行 | [AWSの4面バッチ](board-throughput-20261122/README.md)。同じ32論理CPUで、turn 4面は1並列→2並列、flop 4面は1並列→4並列が最短。各boardの到達反復・両席の品質と、比較可能な保存戦略・EVに差なし。複数木のメモリを同時に確保できる時だけ使う |
| 浮いた費用を解の精度に振る | 同じ8面で停止目標を0.10→0.075% potに厳しくしても、4対の交互計測で4面完了の時間比はturn 0.901、flop 0.798（対ごとの中央値）。全8面で元の木の`NashConv/2`が下がった。rake付きなのでゼロ和exploitabilityの保証ではない |
| 別の盤面で確認 | 同じ設定を未使用の4 turn・4 flopに適用すると、全8面で実測値は23.5–41.0%下がったが、時間比は1.009／0.994。高精度化をほぼ同じ費用で得た例であり、未知の盤面での速度改善までは保証できない |
| 座席別に過去最良の平均戦略を選ぶ | [全木での混成profile評価](certified-seat-portfolio-20261122/README.md)。定和turn、5反復間隔で0.02% potに645→630反復。独立BRを含む時間は0.529→0.911秒。製品のauto評価では反復も減らず、不採用 |
| 片側だけbet候補を減らす | [対になった制限ゲームの上下界](one-sided-menus-20261122/README.md)。全木での保証を保つため片側ずつ解くと、4盤面すべてで全木1回より遅い。ドライriverの制限損失には正の下界がある。縮小木で測った品質を元の木の品質に読み替えない |
| CFRを使わない直接解 | [小さい定和riverのsequence-form LP](river-sequence-lp-20261122/README.md)。2盤面の方策を製品のlockなしBRへ戻し、`NashConv/2`は3.42e-7／6.74e-7% pot。DCFRは0.000001%目標に4万反復で未到達。通常目標ではDCFRが速い。高精度な検算用に残すが、f32の丸め以下の保証や一般のflop用solverとはしない |
| 製品のboard report | [OOP equityのsupport限定](report-equity-20261122/README.md)。全runout・blocker・極小weightを保持し、reportが使わないhandと席の計算だけを省く。受入機で狭い3反復flop reportは55–60%、0.1% potまで解くflop reportは3%短縮。目標付きturnはほぼ不変。CFRループや公開の両席equityの意味は変えていない |
| 途中でregret精度を上げる | [同一ゲームでmixedからf32へ切替](precision-promotion-20261122/README.md)。切替前後で平均戦略・EV・BRは一致。固定mixedより最終残差は小さいが、3本の木で固定f32より早く目標に到達した例はない。Spotでの追加18走でも、flopを0.005% potにするまでの時間は固定f32より5.6–6.9%長く、ピークRSSも40–44%大きい。既定のstorage選択を維持 |

**AWS費用:** 専用CLI profile `p1-portfolio-20261122` を作成。必要なSpot quotaがある5 regionを起動直前に評価し、同じplacement scoreのうち最安AZ単価が低い`sa-east-1`を選んだ。受入指定の`c6a.8xlarge`だけを全3 AZのsubnetに提示し、`instant` fleetが`sa-east-1a`に1台を起動。起動から削除確認まで31分26秒、EC2 **$0.151875**、gp3・公開IPv4を含む小計 **約$0.158**（予算$20、税・通信・割引は含まず、請求確定値ではない）。終了したVM・volume・実験専用SG・key・templateの削除確認は[料金根拠とリソース記録](board-throughput-20261122/spot.json)に残した。

**回帰検証:** Windows x64で `CARGO_BUILD_JOBS=3 RUST_TEST_THREADS=1` を設定し、`cargo fmt --all --check`、`cargo build -p cli`、`cargo clippy --workspace --all-targets -- -D warnings`、`cargo test --workspace` が通過（67ターゲット、1,315 passed、0 failed、39 ignored）。`python tools/check_docs.py` は36ファイル通過。2 test threadsで一度daemonの再起動試験がtimeoutしたため、これを並列試験の成功とは数えない。`spot`のrelock試験はWindowsの絶対パス表記ではなくファイル実体と内容のSHA-256を検証するよう修正し、単独・workspace双方で通過した。これはfixtureの検査修正で、relockの動作変更ではない。

## 11月10日：事前計測

[改善案の調査（2026-11-10）](../../docs/research/2026-11-10-p1-improvement-survey.jp.md)が「実装の前に測る」とした項目。11月10日に製品に入れたのは線の解き直し（E3）だけ。以下は当時の条件と判断。

- branch `p1-improve-2026-11`（`origin/main` `d881007b`から）。製品code（`crates/`）は、E3の線の解き直し
  （`freeze_upstream.line`）を除いて変更していない。
- 計測は実験専用の[`tools/p1_probe.rs`](tools/p1_probe.rs)で行う。`hu-postflop`・`hu-engine`の公開APIだけを使い、
  [`tools/build_probe.sh`](tools/build_probe.sh)がbuildの間だけ`crates/hu-postflop/examples/`へ写す。
- 実行は手元のPC（i7-10700KF、8 core / 16 thread、RAM 32 GB）だけ。1本10分程度・RAMの半分までの短いsolveに限った。
  **時間は手元の値で、速度の採否の証拠ではない。**
- [`configs/`](configs/)は過去の実験の木を現行のInput構文へ書き直したもの。各fileの先頭に由来を書いた。
- 表は[`tools/summarize.py`](tools/summarize.py)、manifestは[`tools/manifest.py`](tools/manifest.py)で作る。

| 計測 | 調査の案 | 記録 | 分かったこと |
|---|---|---|---|
| M1 streetごとのstorage | B1・B3 | [storage-by-street-20261110](storage-by-street-20261110/README.md) | riverはstorage要素の98.4〜99.8%。riverの平均戦略を持たなければf32で0.50〜0.51倍。flop・turnをf32のままにしてもbyteはほぼ変わらない |
| M2 riverの平均戦略を持たないprofile | B1 | [river-current-profile-20261110](river-current-profile-20261110/README.md) | riverを現在の戦略にしたprofileは、平均が0.1% potに届いた反復で0.83〜3.22% pot（9〜34倍）。全部現在の戦略とほぼ同じ。B1をそのまま採ると品質が保てない |
| M2b riverの戦略を間引いたsnapshotから作る | B2 | [river-snapshot-average-20261110](river-snapshot-average-20261110/README.md) | K反復に1回のsampleの和でriverの平均を代える。自身の到達×DCFRの重みならK=2で製品の1.00〜1.06倍、K=5で1.18〜2.22倍、K=10以上は3.6倍以上。到達を掛けないとK=1でも1.12〜2.19倍、一様の重みは9〜47倍。K=1は製品の戦略和とbit一致 |
| M3 BR利得の内訳 | E5 | [br-gain-split-20261110](br-gain-split-20261110/README.md) | 局所利得の和は報告値と相対2.1e-5以内で一致。flop木ではflopのnode（storageの0.01%以下）がNashConvの42〜56%、turnが21〜26%、riverが23〜33%。seat×lineの上位3件で45〜76% |
| M4 相手reachの分布 | A3 | [opponent-reach-census-20261110](opponent-reach-census-20261110/README.md) | 0.1% potの時点で、相手reachが厳密に0の終端評価は8〜45%（製品が既に省いている）。閾値1e-6で+0.2〜3.6 point、1e-4で+1.9〜18.5 point、1e-2で+22〜51 point。0はIPが更新するpassに偏る。記録（Flop 1 size 22.22%）とは終端数が一致、割合は反復ごとに15〜26%を動く幅の中 |
| M5 小さい確率の切り捨て | A7 | [threshold-20261110](threshold-20261110/README.md) | 切り捨てでexploitabilityは下がらない（40件中38件で上がる）。0.1% potの解は閾値0.5%で1.04〜1.71倍、1%で1.19〜3.44倍、5%で2.4〜27倍 |
| M6 予測を縮めたPDCFR+ | A2 | [pdcfr-shrunk-prediction-20261110](pdcfr-shrunk-prediction-20261110/README.md) | 予測の重みは小さいほど速いが、0（予測なし）でも既定のDCFRの1.62倍（Turn）・1.36倍（3-bet potのFlop）の反復が要る。重み1は記録（1,760・460）を再現 |
| N4 到達しない線の解き直し | E3 | [unreached-line-resolve-20261110](unreached-line-resolve-20261110/README.md) | 親の行動にlockを置いて`freeze_upstream`で解けば表せる（製品の変更なし。CLIでも確認）。到達の小さい線の保存戦略は、親に着いた全rangeがその行動を取る仮定でnodeのpotの3.7〜28%、基準解自身のrangeでも0.05〜9.4%悪い。解き直しは30本すべて0.1%に届き、手元でturn木・4-bet potのflop木は2.5秒以下、3-bet potのflop木は1.5〜25秒、checkの線は60秒・1.2 GB。2つの解の差は、rootのすぐ下の線では解き直すと0になり、2行動下の線では残る。製品は停止条件が木全体で、親がrootだと木全体を反復する |

## 11月10日に製品に入れた案

利用者の決定（2026-11-10）で製品に入れたもの。既定は変えず、指定した時だけ働く。

| 項目 | 調査の案 | 記録 | 分かったこと |
|---|---|---|---|
| 線の解き直し（`freeze_upstream.line`） | E3 | [line-resolve-product-20261110](line-resolve-product-20261110/README.md) | N4の2点（停止条件が木全体、親がrootだと木全体を反復）を`solvers relock --freeze-upstream --line`で解消し、結果に仮定を表示する（[nodelock計画](../../docs/plans/p1-nodelock.jp.md)のNL8）。製品のCLIで`turn_srp`の7本と`flop_4bp`の12本がすべて線のnodeのpotの0.1%以下で止まった。N4で53・96反復だった線は172・205反復。親がrootの`r4.125`は木全体376反復・1.76秒が275反復・0.30秒。`--line`なしの4本はN4の記録とbit一致。`flop_3bp`は手元のmemoryの都合で未実行 |

## 11月10日の試作（製品には入れない）

製品のCFR passを変える案は、差分を各実験の`scripts/`にpatchとして置き、製品crateはcommitで変えていない
（[dcfr-pdcfr-20261007](../p1-perf-2026-10/dcfr-pdcfr-20261007/README.md)の試作と同じ置き方）。環境変数が未設定なら製品とbit一致する。

| 試作 | 調査の案 | 記録 | 分かったこと |
|---|---|---|---|
| N1 Instant update | A1 | [instant-update-20261110](instant-update-20261110/README.md) | 木で向きが分かれる。0.1% potまでの反復はflopの2本で0.82・0.74倍、turnの2本で1.42・1.77倍。2倍の反復まで回しても向きは同じ（0.62・0.57倍、1.95・2.41倍）。1反復の時間は手元で1.02〜1.06倍 |
| N2 相手reachが小さい部分木を省く | A3 | [reach-threshold-20261110](reach-threshold-20261110/README.md) | 閾値1e-3・1e-4はexploitabilityが下がりきらない（最後の値が既定の14.5〜106倍・1.3〜10倍）。1e-6は小さい3本で既定と区別がつかないが、省ける量も増えない。手元では1反復の時間が変わらなかった |
| N1b Instant updateの向きを決める要因（途中で中止） | A1 | [instant-update-trees-20261110](instant-update-trees-20261110/README.md) | 利用者の決定（2026-11-10）で中止し、instant updateは進めない。終わった14本では、向きは開始streetではなくSPRに沿う（SPR 17.7の3本は反復1.42〜1.76倍、SPR 4.1以下の10本は0.66〜1.00倍）。暫定。flopのsingle-raised pot（SPR 17.7）は測れていない |
