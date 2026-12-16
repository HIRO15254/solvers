# P1調査：rake付き利得と方策混合の理論境界

調査日: 2026-11-22。対象は有限二人HU postflopゲーム。ここでは採否を決めない。既存の[一次資料表](2026-11-22-p1-exact-methods.jp.md)と[厳密縮約調査](2026-11-22-p1-exact-reductions.jp.md)にある出典を再利用と明示し、新しい出典と分ける。検索は一次資料を中心に行ったが網羅的ではない。

## 新規に一次資料で確認した根拠

|資料|確認した正確な結果・仮定|P1で使える範囲と境界|
|---|---|---|
|Ozan Candogan, Ishai Menache, Asuman Ozdaglar, Pablo A. Parrilo, “Flows and Decompositions of Games: Harmonic and Potential Games,” *Mathematics of Operations Research* 36(3), 2011, pp. 474–503. [INFORMS DOI](https://doi.org/10.1287/moor.1110.0500), [MIT著者版](https://dspace.mit.edu/entities/publication/447da5f9-5344-44bd-9d30-c950cd6082f8), [arXiv](https://arxiv.org/abs/1005.2405)|有限戦略形ゲームで、プレイヤーiの利得に**他プレイヤーの戦略だけ**で決まる項を足しても、iの一方的偏差の前後でその項は相殺され、BRと均衡集合は不変（nonstrategic component）。任意のprofile別定数に対する不変性ではない。|ポーカーでは、chanceを積分した後もその項の期待値が自seatの戦略選択に依存しないことを確認する。potや相手の最終行動だけで書ける終端手数料でも、そこへ到達する確率を自分で変えられるなら、この条件を満たすとは限らない。|
|Ozan Candogan, Asuman Ozdaglar, Pablo A. Parrilo, “Dynamics in Near-Potential Games,” *Games and Economic Behavior* 82 (2013), pp. 66–90. [arXiv原論文](https://arxiv.org/abs/1107.4386), [著者PDF](https://www.mit.edu/~parrilo/pubs/files/CandoganOzdaglarParrilo-Dynamics%20in%20near-potential%20games.pdf)|原論文§2は最大pairwise-difference距離δを、一人だけ戦略を変えたときの利得差（偏差利得）のゲーム間差の最大値として定義。Theorem 4.1は有限戦略形ゲームで、δだけ近いpotential gameに対するbetter/best-response軌跡がδh-approximate equilibrium setへ収束するとする（hはprofile数）。Corollary 5.3のlogit結果もδとhに依存する。|距離は単純な各セルpayoffのsup誤差とは別の、偏差利得誤差。任意の反復アルゴリズムの出力保証でも、二人零和近似一般の均衡保証でもない。実装へ持ち込む際は、実ゲームに対する実際の最大偏差利得差を計算し、定理の動学仮定を満たすかを別に確認する。|
|Jianzong Pi, Joseph L. Heyman, Abhishek Gupta, “Two Algorithms for Computing Exact and Approximate Nash Equilibria in Bimatrix Games,” arXiv:1904.00450v2 (2021-08-11). [原論文HTML](https://arxiv.org/html/1904.00450v2), [arXiv](https://arxiv.org/abs/1904.00450)|§2.1 Lemma 1は二人有限bimatrix gameの戦略同値を正の個別利得スケールと相手行動だけの加法項（行列形式でĀ=α₁A+1uᵀ、B̄=α₂B+v1ᵀ）で特徴づける。§2.2 Lemma 2: 各利得行列の各要素をε̃以内で近似したゲームのNEは元ゲームの2ε̃-WSNE。Lemma 3: 1-PAT（加法項、スケールは1）でのε̃-WSNEは元ゲームでも同じε̃-WSNE。Theorem 3.1は、特定の行列条件を満たすときに限りbimatrix gameがstrategically equivalentなzero-sum gameを持つ必要十分条件を与える。|これは査読済み会議論文と確認できずarXiv preprintとして扱う。Lemma 2は有限normal-form bimatrixの各要素に対する一様誤差、均衡解の仮定。各seatの誤差上限が異なるε₁, ε₂なら各seatのWSNE誤差は対応する2εᵢまで。展開形P1の理論保証ではなく、ゼロ和化が常に可能という根拠でもない。|
|Bernhard von Stengel, “Efficient Computation of Behavior Strategies,” *Games and Economic Behavior* 14(2), 1996, pp. 220–246. [DOI](https://doi.org/10.1006/game.1996.0050), [著者PDF](http://www.maths.lse.ac.uk/Personal/stengel/TEXTE/geb1996a.pdf)|完全記憶の展開形ゲームについてsequence formを示す。mixed strategyはrealization planの凸結合で表現され、behavior strategyで同じ実現結果を表現できる（論文のsequence-form/behavior-strategyの構成）。|perfect recallが前提。任意のsnapshot頻度を単純平均するのではなく、各snapshotが生む実現確率・混合重みを保ったrealization-plan平均を復元すべき。到達確率の異なるbehavioral確率をnodeごとに単純算術平均するのは同値とは限らない。 |
|H. Brendan McMahan, Geoffrey J. Gordon, Avrim Blum, “Planning in the Presence of Cost Functions Controlled by an Adversary,” ICML 2003. [ICML/AAAI proceedings PDF](https://cdn.aaai.org/ICML/2003/ICML03-071.pdf), [AAAI proceedings entry](https://aaai.org/papers/icml03-071-planning-in-the-presence-of-cost-functions-controlled-by-an-adversary)|§4.1–4.2は制限されたpolicy集合上のmaster LPと、相手混合に対するbest-response oracleからpolicyを追加するBenders / double-oracleを記述。有限二人零和matrix gameで両側oracleを使う手法はTheorem 1でminimax equilibriumへの有限収束（全有限純戦略集合が候補）。実験はロボット経路計画であり、ポーカーではない。|past policy集合をrestricted masterに入れること自体は計算枠組みとして裏付けられる。全体ゲームの相手best responseを使ってupper/lower boundsまたはNashConvを別途測らない限り、restricted master内の均衡を元ゲームの認証済解と称せない。零和仮定を外したrake付きbimatrix/EFGの一般解法とは異なる。|
|Bernhard von Stengel, Antoon van den Elzen, Dolf Talman, “Computing Normal Form Perfect Equilibria for Extensive Two-Person Games,” *Econometrica* 70(2), 2002, pp. 693–715. [出版社の原著要旨](https://www.econometricsociety.org/publications/econometrica/2002/03/01/computing-normal-form-perfect-equilibria-extensive-two%E2%80%90person)、[DOI](https://doi.org/10.1111/1468-0262.00300)|完全記憶をもつ二人展開形ゲームのsequence formで、開始点から区分線形な経路をたどり均衡を計算する。両側が完全混合の開始点ならnormal-form perfect equilibrium。比較対象は縮約標準形であり、論文はDCFRとのポーカー速度比較ではない。|レーキで定和を失っても展開形の表現を捨てる必要はない。下記の固定support検査はこの論文の経路を実装するものではなく、元の利得での最適応答条件からの独立な導出。完全性・処理時間の保証は移植しない。|

## 定理から直接出る摂動評価

有限bimatrixで、解いた近似ゲームの各seatの各pure profile payoffが元ゲームから最大δᵢずれるとする。同じprofileに対するseat iの任意の偏差利得は、基準利得と偏差後利得の二つが各δᵢ以内なので最大2δᵢずれる。よって近似ゲームのεᵢ-Nash profileは元ゲームで最大εᵢ+2δᵢのseat別 deviation gainを持つ。これは定義からの誤差伝播であり、Pi et al. Lemma 2のNE・一様誤差特殊ケース（WSNEで2δ）とも整合する。定和性／零和性はこの不等式の仮定ではない。P1の展開形で使うなら、chance、rake、chip roundingを含む元ゲーム上の双方のBR差で直接検査する。全terminal payoffの誤差上限だけで条件付きhandの誤差まで小さいとは言わない。

上限の鋭さを確認した2×2例：近似ゲームの両席の全利得は0。元ゲームのrow利得は両列とも上段−δ、下段+δ、column利得は0のまま。近似ゲームの純粋均衡（上段、左列）の元ゲームでの偏差利得はrowで**ちょうど2δ**、columnで0。δ=1/8を有理数で全純粋応答について検算し、(1/4, 0)を得た。2δを超える反例ではない。

## Rakeとzero-sum exploitabilityの境界

ポーカーの賭け金移動だけなら、二人のplayer payoff合計が一定となる設計があり得る。しかし、potからhouseへrakeを差し引くなら、両プレイヤー間の移転とは別の第三者への流出がある。例えば実効rakeをpotから控除し勝者側のnet payoffに含めるterminalでは、両seatのnet payoff合計は手数料分だけ低下し、通常はprofileにより異なる。手数料の課金対象、cap、no-flop-no-drop、refund、端数丸めをモデルから外したまま「定和」とするのは仮定のすり替えである。

今回の一次資料では、P1と同じ課金規則のrake付きHU NLHで、zero-sum exploitabilityをそのまま元ゲームのNash regretとみなせるという証明や、両席のnet payoff・均衡値を載せた実証は確認できなかった。全合法terminal・私札対でu₁+u₂が同一なら、元の利得のまま定和と認証できる。この検査は十分条件であって、chance積分後の定和性や他の零和ゲームとの**戦略同値**の必要条件ではない。例えば各seatの利得に相手の戦略だけで決まる別々の項を足すと、総和を非一定にしつつ元の偏差誘因をすべて保存できる。

**運用ルール（文献定理ではない）**: 解く目的ゲームが明示的なrakeを含むなら、プロファイルの品質はその元ゲーム上で各seatの最適応答との差gainを別々に算出し、必要なら合計NashConvも報告する。零和化した補助ゲームのvalue gapやexploitabilityは、zero-sum補助ゲーム内の指標としてだけ記載し、rake付き元ゲームのNash equilibrium／exploitability証明に転用しない。近似均衡の主張ではseat別の最大gainと許容ε、手/boardの条件付き指標を区別する。

反証用ケース: 同じ合法hand/board/action treeで、rake=0と非zero rake/capを切替え、terminalごとのu₁+u₂、両seat BR gain、NashConvを同じprofileについて計算する。一定和が成り立たないのに単一値から両seatのgainを推定して違う結果が出た場合、zero-sum指標の転用は反証される。rake=0対照では総和一定となるようchip accountingを設定し、両方のBR実装を既知の小さな手計算木と突き合わせる。

## Convex mixture・restricted master・original-game separation

realization planは自身の行動確率だけでなく、親sequenceの到達確率を含むため、perfect recall下では実現可能集合が凸である。したがってsnapshot realization vectorsの凸結合は合法なplanであり、behavior strategyへ復号できる。最適化時の各snapshotを任意の正規化で間引いたり、各nodeのbehavior確率をreach無視で平均したりすれば、元の混合と違うpolicyとなりうる。平均後profileそのものを作り、元のtreeでBRを計算する必要がある。

制限されたmasterは候補policy間の均衡を解くだけ。列生成の保証を主張するなら (1) 各側のrestricted strategyとmixtureを用いてmasterを正確に解く、(2) 元ゲームで相手側のbest responseを計算して新しい列を追加する、(3) restricted-game valueと元ゲームBRによる上下界または両seatの元ゲームregretの差を記録する、が必要。有限純戦略ゲームと厳密best-response oracleならMcMahan et al.のdouble oracle theoremが収束する。EFG policy集合の不完全表現、近似BR、停止閾値、非定和rakeでは同 theorem の有限ゼロ和保証をそのまま主張できない。

検算例：matching pennies（row利得は対角+1、非対角−1）で両側の候補をHだけにするとrestricted valueは+1だが、相手は元ゲームでTに変えると2改善する。両側にH,Tを含めた一様混合の値は0、元ゲームの両偏差利得も0。別の二段木では、等確率で選ぶ二方策の「入口へ進む」確率を9/10と1/10、その次で「続行する」条件付き確率を1/10と9/10にする。根で方策を選んだときの条件付き続行率は9/50で、node別単純平均1/2と異なる。realizationからの復号が再現すべきなのは、根で方策を抽選したときのterminal確率（ここでは続行で9/100）である。自身の到達がゼロの節では条件付き方策は一意に定まらない。

## 一般和で「候補を検証できる」と「候補が見つかる」の違い

両席のsequence-form利得をそれぞれ `xᵀAy`, `xᵀBy` とする。`Ex=e`, `Fy=f`, `x,y≥0` が実現計画。固定した相手に対する最適応答LPの双対から、`Eᵀu≥Ay`, `Fᵀv≥Bᵀx` が得られる。実現確率が正のすべての座標で対応する不等式が等号なら、両席とも元ゲームで最適応答である。候補supportを先に指定し、その外の実現確率を0、その内の双対条件を等号とすれば線形な実行可能性問題として検査できる。**外の不等式は削除しない**。候補が不適合ならそのsupportを棄却するだけで、元ゲームに均衡がないとは言えない。正の根から切り離されたsequenceでlocal方策は一意ではない。

検算：row利得を `[[1,3],[-1,5]]`、column利得を `[[2,4],[-1,-3]]` とすると、両側の二行動を等利得にする条件はそれぞれ相手の混合確率1/2。全純粋応答を有理数で比較すると、元の一様profileの利得改善は `(0,0)`。一方、ゼロ和proxy `(A−B)/2` の純粋鞍点（下段、左列）は、元のゲームではrowが2改善でき、元のsupport証明にならない。この例の `A+B` は行だけの項と列だけの項の和であり、戦略同値な零和ゲームが**存在しても**、単純な半差がそれであるとは限らない。

## 再利用出典と未確認事項

- **既出・再利用**: Heinrich, Lanctot, Silver, “Fictitious Self-Play in Extensive-Form Games,” ICML 2015はexact-methods表で既に取り上げたrealization-equivalentな平均とLeduc/river poker実験。今回も混合実現可能性の文脈で参照可能だが、新規件数へ足さない。元表の限界どおり、任意snapshot間引きの同値性やrake保証ではない。
- **既出・再利用**: Koller, Megiddo, von Stengel (1996) sequence-form LPも同表・exact-reductions文書にあるため再掲・新規数え上げしない。今回別に確認したvon Stengel (1996) “Efficient Computation of Behavior Strategies”は別論文。
- **未確認**: 今回の一次検索で、rakeありのP1相当ゲームにおける均衡計算の実証や、課金規則の差を含めたゼロ和／定和条件の学術的定理は見つからなかった。商用solverの解・値や第三者実装コードは使用していない。
- Pi et al.は査読状態を確認できなかったためpreprintと分類。近似誤差の不等式は論文の適用範囲を超えて一般化せず、展開形P1では元のゲームのBRを独立に計算する。
