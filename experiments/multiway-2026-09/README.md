# 2026年9月のMultiway実験

再構築前の研究記録で、現在の契約や再開指示ではない。[品質判断](quality-decision.md)と[保持証拠](quality-evidence/README.md)から読む。設定や過去の検証記録を取り出して、主要2実験の集約結果のhashと符号集計を再検査できるようにした。Preflop Tree全体の戦略品質は未認定。計算全体の再現状態は `historical-only`。

| 領域 | 記録 | 確認する内容 |
|---|---|---|
| 深い枝の評価 | [一判断の逸脱](endpoint-deviation-20260910/README.md)・[counterfactual](preflop-counterfactual-20260910/README.md)・[訂正](erratum.md) | fitとheld-outの分離、評価対象の範囲、訂正後のbr1結果。 |
| 学習・探索 | [Preflop endpoint基準](preflop-endpoint-20260910/README.md)・[周期割引 seed 0](preflop-discount-20260910/README.md)・[11](preflop-discount-seed11-20260910/README.md)・[29](preflop-discount-seed29-20260910/README.md)・[レイズ後の相手列挙](raised-opponent-20260910/README.md) | 深い判断の診断、周期割引のseed依存性、列挙の費用と限界。 |
| 品質評価 | [全Preflop逸脱](whole-preflop-deviation-20260910/README.md)・[fit予算校正](whole-preflop-fit-calibration-20260910/README.md) | 初回の候補fitと全席held-out結果、16倍fitでの検出力と限界。 |
| 保存と検証 | [state 4境界](state4-boundary.md)・[旧品質計画の結果](quality-plan.md)・[当時の集計スクリプト](scripts/README.md) | 比較の境界、研究結果の索引、集約の再検証。 |

設定系統、長時間計測、初期化・保存などの削除した記録は、タグ `archive/pre-1.0-cleanup` の `experiments/multiway-2026-09/` にある。当時の `runs/` や `output/` のファイル、外部の参照値はGitからは取得できないものがある。

保存済みJSONと集計スクリプトの旧 `runs/`、`tools/`、`docs/validation/` パスやhashは測定当時の証拠として変更していない。移設先でそのまま実行できない場合は、当時のパスに入力を復元した隔離環境で再実行する。保持済みの証拠だけを検査する場合は [quality-evidence/verify.py](quality-evidence/verify.py) を使う。
