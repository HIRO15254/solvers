# 片席修正の品質改善は、同品質の回答を速くするか

**この実装は不採用。** 元ゲームの両席BRで半減を確認できた2件だけを、同じリバー・要求品質・Windows機で通常DCFRと比較した。片席の最適化により必要なDCFR反復は少なくなるが、利用者が両席の全方策・EV・BR・逸脱利得をファイルから読み戻すまでの時間は増えた。

| cap / 修正席 | 反復数 DCFR / LP用donor | 要求品質（NashConv/2、% gross pot） | 直接 / 修正の全時間中央値 | 対ごとの時間比の中央値 | 子processの最大working set（直接 / 修正） |
|---|---:|---:|---:|---:|---:|
|330 chips / IP|4,180 / 1,870|0.000347640876|0.239 / 1.326 s|5.545|7.11 / 78.65 MiB|
|1,500 chips / OOP|1,750 / 990|0.000358051044|0.215 / 1.308 s|6.095|7.08 / 79.38 MiB|

要求品質はstockに完全方策を戻したときの実値。直接DCFRも10反復ごとに元ゲーム両席BRを調べ、方策の再読込み後に0.000341069087 / 0.000355921656% potを達成。別のf64全木スコアでも、直接 / 修正は順に0.000341175149 / 0.000347636205、0.000355539617 / 0.000358380941%で、いずれも直接の方が小さい。stock f32と独立f64の値は同一ではない。いずれも片席修正の半減そのものを否定しない。

- [事前条件](protocol.md)、[4条件の品質証明](../free-flow-20261122/protocol.md)、[2候補とstock目標](cases.json)、[全試行と両席の個別実値](results-windows.json)、[stock制御driverのビルド識別](build-windows.json)。
- 1 warmupと3対、順序交替、CPU 4、1 thread。両armとも子プロセス起動前から終了後までの実時間。完全方策と6値の保存・close・再読込みを含む。LPは元チップ表をstockから作成し、同じ実行内でDCFRを行い、その出力を実際にLPに渡す。固定証明方策の読み出しや別の測定時間の加算ではない。子のpeakは個別プロセスのOS high waterで、同時使用量の合計ではない。共通のPython driver自身の最大は24.56 MiB。計時外に全回答を独立全木スコアと突合した。
- ローカルの小さな木・Python/SciPyによる証明付きLPと、native release版DCFRの比較。実装共通の理論的下限、他の盤面、受入機の速度、AWS請求額を示さない。

再現スクリプトは [build_direct.py](build_direct.py)、[compare.py](compare.py)。専用の許可された実験checkoutで、以前のstock runとreleaseライブラリ（`runs/p1-round2-orbits/cargo-stock.jsonl` と記載のrlib、`runs/p1-river-rake-certificate-win`）が必要。control buildは旧証拠の全rlib SHA-256を照合し、停止条件だけを引数化したdriverをリンクする。Windows、Python 3.13、NumPy、SciPy、psutil、Rust。現在の停止印を外す手順ではない。

```sh
p=experiments/p1-improve-2026-11/free-flow-cost-20261122
mkdir -p runs/p1-wave9-control
python -B "$p/build_direct.py" runs/p1-wave9-control
python -B "$p/compare.py" "$p/cases.json" runs/new-final-cost
```
