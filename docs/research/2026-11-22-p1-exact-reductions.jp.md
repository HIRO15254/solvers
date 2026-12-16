# P1改善調査：厳密な縮約とLP双対の根拠

調査日: 2026-11-22。目的は次の実験が依拠する仮説・反証条件を一次資料で限定すること。採否・推奨は行わない。既存の[一次資料表](2026-11-22-p1-exact-methods.jp.md)を再掲しない。

## 資料の区分

|区分|資料|確認できた主張と境界|
|---|---|---|
|新規一次資料|Kevin Waugh, “A Fast and Optimal Hand Isomorphism Algorithm,” AAAI Workshop (2013; repository author-copy PDF carries a 2015 copyright notice). [AAAI proceedings entry (June 20, 2013)](https://aaai.org/papers/aaaiw-ws0977-13-7042), [PDF](https://cdn.aaai.org/ocs/ws/ws0977/7042-30528-1-PB.pdf)|ランク集合・スート別ランク群を正準化し、スート置換で同値な手の衝突しない完全indexを構成。Texas Hold’emのflop/turn/river index数を報告。個々の合法カード手を正準代表へ写す話であり、任意のrange重み・相手とのカード衝突確率まで同じ値へまとめられるとの主張ではない。|
|新規一次資料|SciPy `linprog(method="highs-ds")` 公式API, SciPy v1.18.0 manual（更新日表示なし）。[公式文書](https://docs.scipy.org/doc/scipy/reference/optimize.linprog-highs-ds.html)|問題を `min cᵀx`, `A_ub x ≤ b_ub`, `A_eq x=b_eq`, bounds と明記し、`ineqlin.marginals`を目的値の不等式右辺偏微分と定義。marginalの符号は多くの非線形solverのLagrange multiplier規約と逆、と明記。返却値は数値最適化結果で、有理数厳密証明・丸め誤差区間ではない。|
|既出・再利用|Daphne Koller, Nimrod Megiddo, Bernhard von Stengel, “Efficient Computation of Equilibria for Extensive Two-Person Games,” *Games and Economic Behavior* 14 (1996), 247–259. [DOI](https://doi.org/10.1006/game.1996.0051), [Stanford PDF](https://ai.stanford.edu/~koller/Papers/Koller+al:GEB96.pdf)|完全記憶のsequence-form realization planは非負で、各情報集合の子sequence確率和が親sequence確率に等しい。固定相手の最適応答はLP、そのdualは相手best-response値のboundを与える。旧surveyとriver LP報告に既出。今回の対象がこの条件を満たすことの証明にはならず、chance確率を正しく係数へ畳み込む必要がある。|
|新規一次資料|Andrew Gilpin, Tuomas Sandholm, “Lossless Abstraction of Imperfect Information Games,” *Journal of the ACM* 54(5), Article 25 (2007-10), DOI 10.1145/1284320.1284324. [DOI/ACM](https://doi.org/10.1145/1284320.1284324), [著者所属先PDF](https://www.cs.cmu.edu/~sandholm/extensive.jacm07.pdf)|順序信号ゲームのordered-game isomorphismで、同確率のsignal-tree枝と対応部分木・utilityが一致する場合、縮約ゲームの均衡を元ゲームへ戻せる定理を示す。別途、private signalのcoarseningは実信号確率による加重平均を使う。証明は定義したordered signal modelに限る。任意の非対称rangeを対称扱いしてよい根拠ではない。|

## 実験仮説と反証条件

### suit automorphism / index

Waughの変換は、同一rank構造を保つ全suit permutationに対する手の正準化であり、同じ公開boardを suit-renaming した状態を再利用する候補になる。前提はカード価値・合法行動・chance law・utilityがその置換の下で不変で、同時にprivate cardとboardの重複が除かれること。重みなしの全range、または同じ置換に不変な両rangeなら、各classの重みと残りdeckのchance multiplicityを保つ形で集約できる可能性がある。

反証用入力は、特定comboだけ重いrange、seat間で異なるrange、boardによりsupportが欠けるrange、および同じ正準class内のhandごとに異なるblocker-compatible opponent mass。各ケースで元の全列挙と縮約後の各hand別EV/BR・chance massを照合する。単に同一hand-class内のvalueを平均してweightを足すのは一般に同値と立証されていない。非対称rangeがsuit-renaming不変でなければ、対称性をゲーム全体のautomorphismとみなせない。

### sequence form / dual recovery

親sequenceのrealizationを各情報集合のaction realizationへ分解するflow等式と非負制約を検査し、decodeしたbehavior strategyから全realizationを再構築して照合する。chance重みはterminal payoff係数へ入る。双方が同一chance lawを使う定和ゲームのLP primal/dual objective差と、独立な全木BRによる上下界を照合する。負のBR利得・bound幅をそのまま「厳密なゼロ」と丸めない。

SciPyが示すmarginalは `∂ optimum / ∂ b_ub`。制約を `A_ub x ≤ b_ub` と書いたとき、dual multiplierとして使う符号を慣習で決めず、制約行を反転した同値LPや小さい解析可能例で、右辺を微小変更した有限差分と比較する。符号反転、primal infeasibility、dual boundの破れは即時の反証ケース。これはdouble solver tolerance内の数値検査であり、数学的に厳密な有理数解とは区別する。

### exact private-hand merging

分離すべき2種類: (a) 完全同型な情報状態を一つの代表へ写すlossless abstraction、(b) payoffが似ている私札を同じbucketへまとめるpositive-weight approximation。Gilpin–Sandholmの定理は(a)の構造条件を要求する。異なるweightの私札を単純に平均しても同じ情報集合・belief・utilityにはならない。正確な集約にはsignal class内の確率質量、および他seat/boardとのcompatible massの条件付き分布を保持する必要がある。

反証ケースは、互換hand数が違う同class内のhand、非対称range、board blockerで特定handを除く場合、異なるchance transition確率、utility tie/split。元の全組合せ列挙と、縮約後の各相手情報集合へのbelief・terminal payoff係数・両seat BRを比較する。class総weightだけ一致しても、class内で相手private handとの衝突条件付き分布が変われば不十分。positive-weight abstraction一般の誤差上界を今回確認した資料からは導けない。

## 算術精度と数学的主張

|主張の種類|何を示せるか|示せないこと|
|---|---|---|
|浮動小数点反復・残差・BR照合|指定した実装、入力、toleranceで観測した数値的一致|有理数での厳密均衡、丸め誤差を含む認証区間|
|HiGHS optimal status / marginals|LP solverの終了状態、数値的解と局所感度値|LP primal/dualの無誤差証明、任意変換で符号規約を保つ保証|
|既知の群作用・lossless abstraction定理|明示した対称性・確率・utility条件下の数学的同値性|range/weightsがその条件を破る時の同値性|

高精度累積重みやexact stopping評価について、今回の実験に新しく適用できる一次資料は確認していない。したがって根拠として主張しない。数学的認証を要する場合の有理数/区間演算の一次資料も本調査では未確認。

## 低reach手の条件付き損失と根の指標

[同じ方策でのRiver検算](../../experiments/p1-improve-2026-11/river-value-audit-20261122/README.md)では、固定した相手への当該ハンドの条件付き最適応答利得はflop `50.648732 BB`、turn `2.287366 BB`。どちらの手・線への到達確率も**正だが極めて小さく**、その手・線だけを直したrootへの寄与はそれぞれ`2.050e−9`、`1.587e−9 BB`だった。5% rake、4 BB cap、整数chip丸めのため定和は仮定せず、二席のBR gainを別々に評価した。root NashConvの小ささはすべてのハンドで条件付き損失が小さいという証明ではない。

|一次資料|成立範囲・示すこと|この観測からは言えないこと|
|---|---|---|
|David M. Kreps, Robert Wilson, “Sequential Equilibria,” *Econometrica* 50(4), 863–894 (1982). [Econometric Society](https://www.econometricsociety.org/publications/econometrica/1982/07/01/sequential-equilibria), [JSTOR DOI](https://doi.org/10.2307/1912767)|逐次合理性を各information setで要求し、equilibrium path外のinformation setにもbeliefを定める解概念を提示。有限ゲームでbeliefと行動の整合が重要。|root-weighted NashConvの小ささから全information setのconditional BR gainが小さいとは帰結しない。rake gameに特有の保証でもない。|
|Peter Bro Miltersen, Troels Bjerre Sørensen, “Computing a quasi-perfect equilibrium of a two-player game,” *Economic Theory* 42, 175–192 (2010; online 2009-02-10). [Springer/DOI](https://doi.org/10.1007/s00199-009-0440-6)|完全記憶の2人展開形ゲームで、Lemkeの線形相補性問題（LCP）解法によりbehavior strategyでのQPEを計算する。一般の結果はゼロ和に限らず、ゼロ和の場合にはLCPをLPに置換できる。QPEは逐次均衡でもある。|非定和のrake付きP1にゼロ和用の**LP版**をそのまま使えることや、同じ計算費で有限反復の元ゲームBRが改善することを示す実験ではない。|
|Gabriele Farina, Nicola Gatti, Tuomas Sandholm, “Practical exact algorithm for trembling-hand equilibrium refinements in games,” NeurIPS 31 (2018). [Proceedings](https://proceedings.neurips.cc/paper_files/paper/2018/hash/fc79250f8c5b804390e8da280b4cf06e-Abstract.html), [PDF](https://proceedings.neurips.cc/paper_files/paper/2018/file/fc79250f8c5b804390e8da280b4cf06e-Paper.pdf)|完全記憶の2-player zero-sum extensive-form gameで、QPE/EFPEをtrembling LPの`epsilon→0` limitとして計算するbasis-stability algorithmを示す。QPEは相手の将来mistakeを考慮、自身の将来mistakeは無視。EFPEは双方の将来trembleを考慮。実験はKuhn/Leduc各種とGoofspielでQPE/EFPE solver費用を比較。|論文の高速化は従来refinement solver比であり、通常NE/CFRや有限ゲームの元木BRに対する高速化ではない。極限のrefinementを数値的に得る方法であって、製品のfinite-game exploitability低下・低reach conditional BR低下の実証ではない。zero-sum前提はrakeの本監査へそのまま適用不可。|
|Martin Zinkevich, Michael Johanson, Michael Bowling, Carmelo Piccione, “Regret Minimization in Games with Incomplete Information,” NeurIPS 20 (2007). [Proceedings PDF](https://proceedings.neurips.cc/paper_files/paper/2007/file/08d98638c6fcd194a4b1e6992063e944-Paper.pdf)|有限perfect-recallの2-player zero-sum gameでcounterfactual regretを情報集合ごとに定義し、その和がoverall regretを束縛する。論文のcounterfactual valueは対象information setに自身を到達させる反実仮想重みを使う。実験はabstractionしたlimit Hold’emのself-play。|局所counterfactual regretと選定handのconditional BR gainは同じ量でない。root reach、相手/chance reach、手の正規化が違うため変換には明示的重みが必要。rake付き一般和への収束保証ではない。|

Brown–Sandholm (2017), “Safe and Nested Subgame Solving”は既存のexact-methods surveyで確認済みのためここでは再掲しない。入口counterfactual valueを守るsafe resolvingと低reach条件付きBRの要求は別概念であり、情報集合整合性・entrance value境界の議論から、今のP1 treeに対する有限budgetのBR高速化を推論しない。

指標を混同しない。根のNashConvはroot deal distribution下のunilateral gainsの合計。指定hand conditional BRはそのhand/lineへ条件付けたcontinuationの最大利得で、局所値自体は根reachによる割引前。low-reach branchの巨大なBB lossはrootで小さく重み付けされ得る。逆に、reachを捨てる操作がconditional strategyを改善する保証もない。さらに5% rake/cap/roundingではterminal payoffがconstant-sumではない場合があり、zero-sum equilibrium refinementsやsingle payoff endpointをそのまま適用できない。原ゲームの両席BR、root-weighted metric、対象conditional metricをそれぞれ明示して比較する必要がある。

本節では4件の一次資料を追加確認し、そのうちKreps–Wilson、Miltersen–Sørensen、Farina–Gatti–Sandholmの3件は新規。Zinkevich et al. (2007)は既存exact-methods表の収束基礎資料の再利用で、新規件数に重複計上しない。2026-11-22時点の新しい査読済み研究で、このrake付きroot-vs-conditional監査に直接合致する追加実証は確認できなかった。

## 別ゲームの実測を受入値に使わない理由

Behbod Keshavarzi, Hamidreza Navidi, “Comparative analysis of extensive form zero sum game algorithms for Poker like games,” *Scientific Reports* 15, 2917 (2025), [原論文](https://doi.org/10.1038/s41598-025-86899-8)。CFR+、MCCFR、DCFR等10手法を、2人Kuhn/Leduc/Royal Pokerと3–5人Kuhnで、exploitability・平均utility・反復/秒・収束速度・規模の異なる軸で比較した。評価指標を分ける根拠として採るが、対象にはrake付きHU NLHの実戦サイズのflop木がなく、論文の順位をP1での採用判断にしない。ML近似は製品範囲外であり追加しない。

## 既出資料との重複

本書の2表と比較研究で9件の異なる一次資料を確認した。既存の[21論文の表](2026-11-22-p1-exact-methods.jp.md)からの再利用はKoller et al. (1996)とZinkevich et al. (2007)の2件。重複を除く追加は論文6件（Waugh、Gilpin–Sandholm、Kreps–Wilson、Miltersen–Sørensen、Farina et al.、Keshavarzi–Navidi）とSciPy公式API仕様1件。文献全体を尽くしたという主張ではない。商用の解・戦略値や除外対象の実装コードは参照していない。
