# Riverを保存する費用、開いた時に解き直す費用

同じ全木を解き、`[output] solution_streets = "full"` と `"no-rivers"` を比べた。**後で元のRiver戦略・EVを検証するなら `full`**。`no-rivers` は保存量を減らせるが、再解決値は元の値ではない。CFRの反復やroot誤差を減らす方法ではない。

## 同じroot、異なる利用費

基準 `4d15a79a628056db579bec0f926b005070a9b4da`、変更していない製品CLI。公開のrake付き[turn](../configs/turn_srp.toml)（開始pot 5.5 BB）と[flop](../../../examples/hu-postflop/flop_4bp.toml)（48.5 BB）で、両方式を `NashConv/2 ≤ 0.1% pot` まで解き、最終checkpointは保存しない。停止反復・両席EV・BR利得も、実際にexportしたrootの`decision`全体も方式間で一致。turnは376反復で0.09908%、flopは106反復で0.09615% pot（rake付きの逸脱利得の平均）。

受入機 `c6a.8xlarge` Spot、同一bootで16/32スレッド。各セルで1対のウォームアップ＋交互順3対。Riverを一つも開かない場合のsolveは、process起動から`.sol`保存完了まで。開く場合はその実行に、別の`solvers export decision`で指定件数の異なるRiver入口を**一括**で開く時間を加える。ページキャッシュは消していない。`no-rivers`の再解決は入口ごとに500反復。測定前に固定した[盤面選択・評価条件](plan.json)、[全対・入力hash・各入口の差](aws-results.json)。表は対内の `no-rivers / full` 時間比の中央値で、1より小さければ`no-rivers`が速い。

| 開始street、threads | solveだけ：full → no-rivers (秒、各中央値) | solve＋River 1入口 | 同4入口 | 同12入口 | `.sol` (MiB、full → no-rivers) |
|---|---:|---:|---:|---:|---:|
| Turn 16 | 0.793 → 0.758 | 0.981 | 1.045 | 1.198 | 7.92 → 0.037 |
| Turn 32 | 0.731 → 0.681 | 0.954 | 1.022 | 1.197 | 7.92 → 0.037 |
| Flop 16 | 2.461 → 2.365 | 0.954 | 0.956 | 0.963 | 20.80 → 0.564 |
| Flop 32 | 2.347 → 2.224 | 0.948 | 0.952 | 0.959 | 20.80 → 0.564 |

このturnでは1入口と4入口の間で順序が逆転した。32 threadsで12入口込みは **0.752秒 (`full`) / 0.900秒 (`no-rivers`)**。flopは12入口まで逆転せず、同じ条件で2.398 / 2.299秒。ファイル削減はturn 99.54%、flop 97.29%。クラウド保管料・ダウンロード時間やOS全体のメモリを測った数値ではない。1入口ずつ別process/HTTP requestで開く場合や他の木にこの損益分岐を流用しない。

## 解き直しの値は元の戦略の保存値ではない

各入力で12入口の両側に現れる同じcombo・actionを突き合わせた。500反復再解決と保存値のroot action頻度の最大差は、**各River入口**でturn 4.30、flop 0.60 percentage points。特定ハンドのEV差はもっと大きい。turn `xx[3h]` のIP `Kd3d` で3.064 BB、flop `xx[8h]xx[4d]` のOOP `AdKh` では `−50.377625 BB` と `−0.0000019 BB` だった。後者の自分のweightはその席の当該入口のexport weight合計の0.0763%、互換な相手の到達weight和は0.00614。両方式でこの手と相手の到達は同じ。Windowsで独立に同じ差を特定し、2,000反復でも再解決値はほぼ0だった。[最大差の入力・値・到達](extremes-windows.json)。これらは**同じroot解から得た別の局所方策の表示値の差**であり、それだけではどちらが正しいか、量子化誤差がいくらか、全木のexploitabilityがいくら増減するかは分からない。

[同じ方策を固定した検算](../river-value-audit-20261122/README.md)では、同じ停止時点のcheckpointから丸め前の到達と平均戦略を取り出し、rake・blockerを含む全終端を列挙した。flopの `AdKh` は **−50.377628 BB** で元の表示と一致した。同じ相手への最適応答なら **+0.271104 BB**。誤差の原因はこの例では保存形式や分母の誤りでなく、到達が極小の線での元方策の選択だった。この手・線だけを直しても全木への寄与は **2.05×10⁻⁹ BB**。逆にturnの `Kd3d` は再解決を2,000→8,000反復にしてもEVが0.137 BB動いた。root目標・局所の方策誤差・特定ハンドのEVを別の指標として使う。

## 再現

native release (`cargo build --locked --release -p cli --no-default-features --bin solvers`)、Python 3.10以上。準備・compileは計時外。使用機はAMD EPYC 7R13・16C/32T、RAM 66,030,714,880 bytes、Ubuntu 24.04.5、Linux `7.0.0-1018-aws`、Rust 1.97.0。基準binary SHA-256 `66b806fb7ae8ce9ede2853f969814b57ef1af85376a555279f82981fcc126c3f`、`Cargo.lock` `e229ebcdea29e472a52237e876e3e728862d3a20a3da55aa01b8b7cde3bac3d8`。原configとdriverのhashはデータに保存。`.sol`は試行ごとの一時ファイルで、結果JSONだけを保存する。

```sh
D=experiments/p1-improve-2026-11/river-output-cost-20261122
S=runs/river-output-repeat
mkdir -p "$S"
python3 -B "$D/measure.py" target/release/solvers "$S/measurements.json" --scratch "$S/tmp"
python3 -B "$D/extremes.py" target/release/solvers "$S/measurements.json" "$S/extremes.json" --scratch "$S/tmp"
```
