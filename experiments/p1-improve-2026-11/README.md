# HU Postflop：2026年11月の改善と採否

製品に入ったのは、指定した線の解き直しと、盤面reportの3つの変更。通常の解法は従来どおりDCFR。10月までの採否と受入条件は[性能計画](../../docs/plans/p1-performance.jp.md)・[資源効率計画](../../docs/plans/p1-efficiency.jp.md)を参照。

| 目的 | 記録 | 結果と適用範囲 |
|---|---|---|
| 到達しにくい線を詳しく解く | [到達しない線の診断](unreached-line-resolve-20261110/README.md)・[製品の解き直し](line-resolve-product-20261110/README.md) | 親の行動を固定したうえでその先だけを反復し、その線のpotを基準に停止する。手元のTurnの一例は1.76→0.30秒。元の木全体の均衡を改善する操作ではない。 |
| 同じ盤面reportを早く返す | [採用済みの変更の索引](../README.md#採用済みの変更診断のアーカイブ) | 使う手だけのOOP equityを求め、profileなしでは全木の閲覧indexと子孫の表示情報を作らない。最後の変更単独で、受入機の4-bet Flop・0.1% pot到達が2.108→2.012秒。短い起動計測とは区別し、変更ごとの倍率は掛け合わせない。 |
| 多数の盤面を解く | [独立盤面の並列実行](board-throughput-20261122/README.md) | 32論理CPUで同品質の直列比に対し、Turnは2面並列で23%、Flopは4面並列で34%短縮。RAMに余裕のある場合の運用で、単一盤面の高速化ではない。 |
| 保存した方策を別の盤面で引く | [スート置換](board-orbits-20261122/README.md)・[実カードで照会](orbit-path-lookup-20261122/README.md)・[方策の移し替え](orbit-profile-transfer-20261122/README.md)・[品質予算](orbit-quality-budget-20261122/README.md) | 両席のrange重みを保つスート置換では、代表の保存方策から実際のカードの線を照会できる。独立に解いた2戦略が一致するという意味ではない。[第3回の条件](wave3-20261122/protocol.md)も保持する。 |
| Riverの数値・出力費用を調べる | [独立の値・BR検算](river-value-audit-20261122/README.md)・[保存と再求解の費用](river-output-cost-20261122/README.md) | 保存からRiverを省くと容量は減るが、後から解き直しても元の保存方策にはならない。 |
| 小さいRiverで独立に解く | [sequence-form LP](river-sequence-lp-20261122/README.md)・[両席の双対検算](river-lp-dual-20261122/README.md) | 定和の木では独立した検算に使える。レーキで利得和が変わる木を零和化しても、元の木における解の品質は保証できない。 |

品質は元のゲームで両席の最適応答を測った。利得和が変わるときの `NashConv/2` は零和ゲームのexploitabilityの保証ではない。11月22日の[Spot 4台の累計推計](wave3-20261122/spot.json)は $0.436324（税・転送等を除く。請求確定額ではない）。第4回以降はクラウドを起動していない。

削除した原記録と全9回の詳しい索引は、タグ `archive/pre-1.0-cleanup` の `experiments/p1-improve-2026-11/` にある。[採らなかった方式](../README.md#採らなかった方式)に主な結果をまとめた。文献は[11月10日の調査](../../docs/research/2026-11-10-p1-improvement-survey.jp.md)、[厳密解法](../../docs/research/2026-11-22-p1-exact-methods.jp.md)、[同型縮約とLP双対](../../docs/research/2026-11-22-p1-exact-reductions.jp.md)、[レーキと方策混合](../../docs/research/2026-11-22-p1-rake-and-mixtures.jp.md)を参照。
