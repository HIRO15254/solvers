# 同型flopの代表に反復予算を配り直すときの時間と誤差

[両席の全1,326コンボを調べるplanner](../board-orbits-20261122/README.md)で、互いに別のランク構成のrainbow・two-tone・paired・monotone各1組、計8公開flopを分類。4組ともS4が有効で、各組は2面とも実際に指定したもの。既存の[狭い12反復試験](../board-orbits-20261122/workload-windows.json)とは別に、製品例のrake付き4-bet pot（48.5 BB）の全木を固定150/300反復まで解いた。学習は製品と同じf32、各runの最後に全木の両席EV・BRを計算。全体を1つの確率分布とは扱わない。

## 時間：4代表は短い。同じ総反復数にしても実行は4回で済む

`c6a.8xlarge`、同じboot・直列実行。各thread数で3方式の順序を巡回する3ラウンド。計時はplannerの起動、全config検証・生成、各製品CLI起動、木の構築、CFR、最終評価、各`.sol`の書込まで。8面を300反復ずつ解く監査は表の時間外。列はそれぞれの総時間の中央値、括弧は同じラウンドの8面×150に対する時間比の中央値。[全生データ](aws-results.json)。

| threads | 8面 × 150（1,200反復） | 4代表 × 150（600反復） | 4代表 × 300（1,200反復） |
|---:|---:|---:|---:|
| 16 | 17.983秒 | 8.990秒 (0.500) | 16.049秒 (0.892) |
| 32 | 17.452秒 | 8.723秒 (0.500) | 15.360秒 (0.880) |

**得られた `.sol` は4ファイルであって8ファイルではない。** 代表を150反復した場合は、その同じliteral boardをraw方式で解いた場合と全6評価項目が一致した。対象に同型面を含まなければこの方法で省けるsolveはない。22,100面すべての所要時間を実測したものでもない。

## 精度：独立runはスート名を替えただけでも同じ軌跡を辿らない

`100 × NashConv / (2 × 48.5 BB)` （% pot）。左が実際に選ばれた代表、右が別途**独立に**解いた同型面。16/32 threadsで同じ数値。右側を代表の認証値から埋めていない。

| 代表 / 同型面 | 代表150 → 300 | 同型面150 → 300 |
|---|---:|---:|
| `Ac Kd 6h` / `As Kh 6d` | **0.03870 → 0.05279** | 0.20861 → 0.01371 |
| `9d 8d 4c` / `9h 8h 4s` | 0.13651 → 0.11491 | 0.38973 → 0.07528 |
| `8c 8s 5d` / `8h 8d 5c` | 0.17155 → 0.07353 | 0.18430 → 0.06477 |
| `Jc 6c 3c` / `Jh 6h 3h` | 0.73199 → 0.08375 | 0.10506 → 0.03821 |

代表4面の最大値は0.73199→0.11491% pot、3/4面で低下した。一方、最初の代表では**36.4%悪化**した。独立に解いた場合も7/8面で低下したが、同型面間の差の最大は150反復で0.62693 percentage points、300反復でも0.04554 pp。同型のゲームであることは、有限精度CFRが同じ方策または停止反復を選ぶことを意味しない。目標値を約束する場合は所定の木で実際の方策の両席BRを確認し、十分な反復数を固定で決め打ちしない。rake付きなのでゼロ和均衡の厳密証明ではない。

この差は、少なくともrainbow・monotoneの2組では「移した方策そのものが別ゲームになった」ためではなかった。[全決定nodeの固定方策を対応させた独立試験](../orbit-profile-transfer-20261122/README.md)では、checkpointの平均戦略を変えず、両側の元の木で両席EV・BRを再計算した。150反復monotoneの移植後は **0.732%** のままで、別に150反復したheartsの **0.105%** にはならない。元と移植先でのEV・BR・BR利得の最大差は検証した6条件で **1.04×10⁻⁶ BB**。実験用`transfer query`はmemberで学習せず、そのboard・実際に配ったcard・handを指定して元方策のaction確率を返す。別のboard名を付けた`.sol`は生成しない。

## 別の8面：同じ反復数を2つのスート表記に分散する案は不採用

同型ゲームの独立CFRが違う方策を選ぶなら、150反復ずつ2表記で解き、全木BRがよい方の**方策全体**を選ぶ方が、代表1面で300反復するより有利かもしれない。この着想の元になった上の8面は判定に使わず、[別の8面・2方式・採用閾値](portfolio-plan.json)を `82389d5a97` で先に固定した。全4組で合計1,200反復ずつ、元のゲーム設定は共通。32 threadsの同一bootで順序を交互にした3対。全8面を独立に300反復する監査は比較時間に入れない。

[結果](aws-portfolio.json)：2表記を試す方式で残差が下がったのは**4組中1組**。最悪値は0.37969%→0.19961% potになったが、終了までの時間は代表を深く解く場合の**1.132倍**だった。「4組中3組以上で改善・最悪値が増えない・時間1.05倍以下」のうち2条件を満たさない。最大残差だけを事後に選んで推奨しない。複数ラベルの試行を既定にはせず、目的の元ゲームで実際の方策をBR評価する。
勝ったrainbow組は第1表記が選ばれ、150反復の時点で0.19961%だった。つまりその勝ちは第2表記を試した結果ではない。第2表記が実際に選ばれたmonotone組は、2本の良い方でも0.15180%、1本を300反復した方は0.12039%。各方式の総時間の中央値は17.792秒対15.711秒だった。

## 計算を省いた盤面でも、実際に指定した手の答えを受け取るまで

上で方策全体の対応を検算したrainbowとmonotoneの2組（計4面）で測定した。各面についてOOPのcheck後のIPの `AdAh` の行動確率を1回ずつ取得。4面で独立に150反復して`solvers export`を使う場合と、2代表だけを150反復し、残り2面では代表のfull `.sol`に`transfer query-sol`を使う場合を比較した。32 threads、同一bootで3対、順序を交替。木の構築・学習・保存・別processでの読込・手の対応付けを含む。メンバーの`.sol`もcheckpointも作らない。[計測データと返した全確率](aws-through-hand.json)。

| 4面ぶんの作業 | 各面を独立に解く | 2代表＋方策を移して答える | 対ごとの時間比の中央値 |
|---|---:|---:|---:|
| solve・保存まで | 8.237秒 | 4.139秒 | 0.502 |
| 保存後の4つの手照会だけ | 0.127秒 | 3.148秒 | 24.759 |
| **指定した4つの手の答えが揃うまで** | **8.364秒** | **7.283秒** | **0.871** |

従来の照会は両方の物理木を構築して保存方策を展開する。solve・保存を約半分にできても、利用者の待ち時間の短縮は**12.9%**だった。元の保存方策に対して製品の`export`で照合した行動確率の最大差は `4.58×10⁻⁹`（0〜1）。一方、独立に学習した同型面の確率との差は最大13.63ポイントあり、方策が同じだという比較ではない。1面を解く時間や、多数の手を続けて照会する時間には外挿しない。

### 保存した一つの方策から読む費用の比較条件

改善対象は**開始streetで追加の公開cardがまだない照会だけ**。判断に使う4条件をあらかじめ固定する。rainbowとmonotone各1組について、同一の不変なfull `.sol` から、(a) `x` / `AdAh`、(b) `xx[2s]xx[4d]` / `QcQd` を従来と候補の別processで照会する。(b)は将来cardを通る対照で、ここでの速度向上は要求しない。各条件でwarmup各1回、その後順序を交替して5対。2席のrange・board・履歴・private handを満たした同じ問合せであること、元と先の座席・手・履歴・行動順・**全行動確率が従来と完全一致**することを先に要求する。開始streetの2条件で対ごとの時間比の中央値がそれぞれ1未満、上の4面を実際に解いて答える3対比較でも時間比が1未満なら、この用途の実験helperで採用する。製品solverやCFRの既定を替える試験ではない。

**結果：開始streetでは採用。** [4条件各5対の応答・時間・RSS](aws-lookup.json)。新しい受入機（`c6a.8xlarge`）の同じbootで、旧版 `9857b07a82` と候補 `5e7bad4695` を同じstockライブラリから別々にbuildした。両方に同じ`.sol`を渡し、全4条件で指定した手の方策・座席・行動・履歴が一致、照会前後のファイルhashも一致した。Windowsでの全件照合は[32決定node・1,144ハンド行・3,146行動確率](../orbit-profile-transfer-20261122/README.md)。いずれも**保存された方策の読出し**を検査するもので、その方策が均衡であることの証明ではない。

| 照会 | 旧 → 新：壁時間の中央値 | 旧 → 新：最大RSSの中央値 |
|---|---:|---:|
| rainbow、追加cardなし | 1.919秒 → **45.9 ms** | 375.7 → **49.6 MiB** |
| monotone、追加cardなし | 1.170秒 → **21.8 ms** | 242.2 → **19.9 MiB** |
| rainbow、turn・riverを通る | 1.913 → 1.924秒 | 375.8 → 412.4 MiB |
| monotone、turn・riverを通る | 1.175 → 1.189秒 | 242.3 → 250.3 MiB |

新しい公開cardのない照会は旧版比0.0237／0.0187倍（対ごとの中央値）。公開cardの後は、スートの対応を合成する従来の全木走査が必要で、この実装に時間短縮はない。後者のピークRSSは対ごとに**9.7%／3.3%増えた**。全streetに速さ・省メモリの効果を広げて扱わない。

さらに同じbootで4面を最初から解いて照会し、独立4面と2代表＋indexed照会を3対で比較した。[全回答と各区間](aws-through-hand-indexed.json)。solve・保存まで **8.159→4.090秒**、4面の手照会だけは **0.127→0.131秒**、**最初の起動から4つの答えが揃うまで8.288→4.221秒**。対内比は0.509／0.512／0.510で、中央値では**49.0%短縮**。この3対だけから得た結果であり、異なるbootの旧helperの時間を差し引いて作った値ではない。ソース側の製品`export`との差は最大 `4.58×10⁻⁹`、memberの追加学習は0反復。展開した全木を保存したわけではなく、4つの独立した`.sol`が必要な用途には代用できない。[環境と全実行ファイルのhash](aws-lookup-environment.txt)、[終了・料金根拠](spot-lookup.json)。

## 再現

基準 `4d15a79a628056db579bec0f926b005070a9b4da`。上記plannerと基準P1-only CLIをnative releaseで別にbuildし、両実行ファイルの絶対パスを渡す。元の[製品config](../../../examples/hu-postflop/flop_4bp.toml)に対する変更点は固定f32・反復数・検査間隔・threadsと最終checkpoint無しだけ。board順・2つの反復予算・同型判定・最終監査は[driver](measure.py)内に固定している。RAYON poolと明示的なsolveのthreadsを揃える。CPU・ツールチェーンは[同一マシンの記録](../river-output-cost-20261122/README.md)。plannerソースSHA-256 `97c00d6077b58578e0740d48489e0d321bb8f8f98668673b5753de0cdada811c`、Linux実行ファイル `511351960795a14502a2e4da9c267e9af29333986c81a0e69b2d5d595ac37869`。8面すべてに対する2予算の独立run、各config hash、完走・反復数照合、保存byte、元のEV・BR利得はJSONに含む。

```sh
D=experiments/p1-improve-2026-11/orbit-quality-budget-20261122
S=runs/orbit-quality-repeat
mkdir -p "$S"
python3 -B "$D/measure.py" /absolute/path/to/solvers /absolute/path/to/orbit-plan "$S/data.json" --scratch "$S/tmp"
python3 -B "$D/portfolio.py" /absolute/path/to/solvers /absolute/path/to/orbit-plan "$S/portfolio.json" --scratch "$S/tmp"
python3 -B "$D/query_cost.py" /absolute/path/to/solvers /absolute/path/to/orbit-plan /absolute/path/to/transfer "$S/hand.json" --scratch "$S/tmp"
```

上表の全木照会helperは `9857b07a827408ae7b2d112f16caafd679003ab2` の[ソースとbuild手順](../orbit-profile-transfer-20261122/README.md)。Linux実行ファイルのSHA-256は `293fee6ef7655a95386ecdc96218af5e3b5d1fb1c91eb7dc637e0daef7ba5baa`。`portfolio.py`は[固定済みの判定条件](portfolio-plan.json)を使う。

indexed照会の追試では同じstock releaseのCargoログで、上の旧版と候補、両方のhelperを[build](../orbit-profile-transfer-20261122/README.md)する。GNU `time` があるLinuxで次を実行する。

```sh
python3 -B "$D/lookup_cost.py" /absolute/path/to/solvers /absolute/path/to/orbit-plan /absolute/path/to/prior/transfer /absolute/path/to/candidate/transfer "$S/lookup.json" --scratch "$S/tmp"
python3 -B "$D/query_cost.py" /absolute/path/to/solvers /absolute/path/to/orbit-plan /absolute/path/to/candidate/transfer "$S/hand-indexed.json" --scratch "$S/tmp"
```
