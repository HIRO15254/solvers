# 数理的根拠：range と端点補間

本書は `protocol.md` の検証仮説に必要な一般的定理だけを記録する。ポーカーの測定結果・採否・実装根拠ではない。

## Sequence form の chance と payoff

Daphne Koller, Nimrod Megiddo, Bernhard von Stengel, “Efficient Computation of Equilibria for Extensive Two-Person Games,” *Games and Economic Behavior* 14 (1996), 247–259, §2 “The Sequence Form for Extensive Two-Person Games,” journal pp. 249–250, equations (2.1), (2.3)–(2.8). [DOI / publisher record](https://doi.org/10.1006/game.1996.0051) · [著者配布PDF](http://ai.stanford.edu/~koller/Papers/Koller+al%3AGEB96.pdf).

同節は perfect-recall の各席 realization plan `x,y ≥ 0` を `Ex=e, Fy=f`（root empty sequence は 1、情報集合で子 sequence realization の和は親 sequence realization）で定義する。payoff matrix `A,B` は「各 leaf が定める sequence pair」に対応し、chance があるときは同じ pair に対応する各 leaf の payoff に、その leaf へ chance が到達させる確率を掛けた値を合算する（journal p. 250）。従って期待利得は `xᵀAy` および `xᵀBy`（式 (2.3) の前後）である。

ここでの chance probability はゲーム木上の chance move による到達確率である。定義は blocker-compatible private deals の任意の重み付け・両 marginal range の正規化方式を特定しない。独立な private-hand weights を互換ペア上で積にして正規化する今回の手順は、当該論文から直接保証される主張ではない。また論文は一般の二人非ゼロ和 payoff `A,B` を扱うが、上記の期待利得表現は Nash equilibrium の定理でも、任意の一般和ゲームの解法・性質の保証でもない。

## Affine functions の pointwise maximum

Stephen Boyd and Lieven Vandenberghe, *Convex Optimization*, Cambridge University Press (2004), §3.2 “Operations that preserve convexity,” subsection “Representation as pointwise supremum of affine functions,” printed pp. 82–83 (PDF pp. 96–97). [著者公式PDF](https://web.stanford.edu/~boyd/cvxbook/bv_cvxbook.pdf).

同節は、凸関数の点ごとの supremum は凸であることを述べ、affine functions の点ごとの supremum もその特例として convex とする。有限個の affine 関数 `ℓᵢ(t)=aᵢt+bᵢ` については、任意の `t₀,t₁` と `λ∈[0,1]` に対して

`maxᵢ ℓᵢ(λt₀+(1−λ)t₁) ≤ λ maxᵢℓᵢ(t₀) + (1−λ) maxᵢℓᵢ(t₁)`,

ゆえに `g(t)=maxᵢ(aᵢt+bᵢ)` は凸である。有限 max は supremum の特例であり、式は各 affine 項の等号と max の上界から従う。

この数学的事実を、固定された候補方策の線形効用を最大化する値関数が affine 関数群の max になるモデルに適用することは可能。ただし、chance normalization を含む blocker-compatible ranges の下で「未正規化端点 bound が正規化後の BR 全体を挟む」ことはこの定理だけからは出ない。別個の示した不等式・条件が必要であり、ここにポーカーの実測やその成立を主張しない。
