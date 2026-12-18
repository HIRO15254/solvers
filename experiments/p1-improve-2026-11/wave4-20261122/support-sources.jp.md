# 二人一般和展開形ゲームのsupport探索：一次資料

調査日: 2026-11-22。対象は完全記憶の有限二人一般和ゲーム。候補supportの検証、sequence-form LCPの一般解法、bounded local repairの探索保証を分ける。既存の[一般和の固定support検査と混合の調査](../../../docs/research/2026-11-22-p1-rake-and-mixtures.jp.md)と、[既存一次資料表](../../../docs/research/2026-11-22-p1-exact-methods.jp.md)のKoller et al. 1996を再確認するもので、新規の一般solver提案ではない。

## 一次資料

|資料・位置|確認できる結果|境界|
|---|---|---|
|Daphne Koller, Nimrod Megiddo, Bernhard von Stengel, “Efficient Computation of Equilibria for Extensive Two-Person Games,” *Games and Economic Behavior* 14 (1996), 247–259. [著者公開PDF](https://ai.stanford.edu/~koller/Papers/Koller+al:GEB96.pdf), DOI [10.1006/game.1996.0051](https://doi.org/10.1006/game.1996.0051). §2, pp. 249–251; §3, pp. 251–254; §4, pp. 254–256; §5, pp. 256–258.|§2は完全記憶を仮定し、realization plan `Ex=e`, `Fy=f`, `x,y≥0`と二人それぞれの利得行列A,Bを定義する。固定した相手に対する各best-response LPと双対条件を導き、双対slackとのcomplementarityをまとめてsequence-form LCPとする。§4 Theorem 4.4では、両プレイヤーの各葉terminal payoffから定数を差し引いて全て非正にできることを用い、Lemke法のsecondary-ray terminationを排除する。degeneracy時はlexicographic ruleが必要。§5は全2ⁿ補完変数集合を検査する方法で全均衡を得られると述べ、方法は一般に指数的、Lemke法も最悪時指数的とする。|有限ゲーム・完全記憶の数学的表現と指定されたpivot経路の結果であり、局所的な座標add/drop修復の結果ではない。「efficient」は実務上の漸近多項式保証を意味しない。すべてのLCP解がbasic solutionとは限らず、全補完基底の列挙は別の記述である。|
|John F. Nash, “Equilibrium Points in n-Person Games,” *PNAS* 36(1) (1950), 48–49. [DOI / 原文](https://doi.org/10.1073/pnas.36.1.48), [安定PDF複製](https://people.irisa.fr/Nicolas.Markey/PDF/Papers/pnas36(1)-Nash.pdf). Theorem 1, pp. 48–49.|有限n人ゲームの混合拡張に均衡が存在することを、各プレイヤーのbest-response correspondenceの閉グラフ等を示してKakutani不動点定理を適用して証明する。|best responseは集合値対応であり、単一の連続best-response写像ではない。存在はある均衡があることだけで、support識別の局所規則、初期supportからの距離、有限回repairの上限は与えない。完全記憶EFGは有限normal-form gameとして適用できるが、sequence-formのLCP/pivot停止定理とは別の論点。|

## 固定support検査と探索保証

固定した実現supportを検査するなら、support外のrealization probabilityを0にし、正の各sequence上で各プレイヤーの最適応答LP双対slackを0にする。support外を含むすべてのsequenceの双対不等式は維持する。これにより得た実行可能解は元利得上の相互最適応答を証明する。一方、失敗はそのsupport候補を棄却するだけで、均衡不存在の証明にはならない。正のreachを持たない情報集合のbehaviorはrealization planから一意に定まらない。これらの固定support条件と検算例は比較対象文書の一般和節に詳述済みであり、ここでは重ねて再掲しない。

Koller et al.のpivot保証は、定義されたsequence-form LCPに対するLemke相補pivot、payoffの非正化、退化時のlexicographic tie-breakingという特定手続きの保証である。Lemkeは保証条件下で均衡LCP解を得るが、選ぶ均衡は一つであり、全均衡を列挙する方法は指数的。一般的な固定上限回の「違反が大きいsequenceをadd、別sequenceをdrop」という規則が、解のsupportへ到達するとの定理はこの資料にない。Nashの存在定理もその探索主張を含まない。したがってbounded local phase-Iはヒューリスティックとして測定できるが、今回確認した理論から成功保証・上限時間内解・失敗時の不存在判定を主張できない。

## 既存資料との比較・制限

- 比較文書は元利得上の固定support実行可能性と「候補検査≠候補発見」を既に記述する。本報告の追加価値は、その区別をKoller et al.のsequence-form LCP、退化対応を含むLemke pivot条件、指数的なsupport列挙と照合し、Nash存在定理とも切り分けること。
- Koller et al. 1996は既存のexact-methods表とrake-and-mixtures文書に記載済み。ここでは同じ一次資料を精読し直したので新規出典とは数えない。Nash 1950は今回追加した一次資料。
- どの論文もP1実装のbounded phase-I ruleを解析・実験していない。厳密解算出の費用、rake付き実木への実装容易性、実測成功率について本報告から推論しない。
