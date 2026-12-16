# 座席別の過去平均戦略を全木BRで選ぶ（2026-11-22、SOL-32）

## 問いと選択則

同じ f32 DCFR 学習と同じ評価時点を使い、最新の平均戦略を返す代わりに、OOP と IP が別々の時点の平均を使うと、観測済みの目標到達を早められるか。

`C` を終端の2人の payoff の和とする。全終端で `C` が同一なら、profile の EV の和も `C`。`BR0(IP)` は IP の戦略だけ、`BR1(OOP)` は OOP の戦略だけに依存するので、

```text
NashConv(OOP, IP) = BR0(IP) + BR1(OOP) - C
```

となる。OOP は相手 `BR1` の絶対 payoff が最小の checkpoint、IP は相手 `BR0` の絶対 payoff が最小の checkpoint を保持する（符号付きの効用値そのもの。絶対値 `abs` ではない）。自分の EV や gain、相手の gain は選択に使わない。同比較値なら古い時点を維持。これで**観測済みの各座席戦略の直積**の最小値がオンラインで得られる。未評価反復・任意の戦略混合・均衡そのものに対する最適性ではない。学習の収束率や反復の原価は変わらない。

実装は [seat_probe.rs](seat_probe.rs)。P0=OOP、P1=IP。`C` は root の gross pot (BB) から、製品が root EV の報告時に足す2人の実投入額 `ev_offset()` の和を引く。開始前 baseline の engine 単位であって、root から報告する EV の和である gross pot ではない。Turn は SB の dead money が 0.5 BB あり、製品は `zero_sum=false` だが `C=0.5 BB` の**定和**。rake 無しの現金 chip-EV、lock/incentive 無しだけを許可し、全 leaf の bake で fold/win/tie の和を検査する。rake 額が line・pot・showdown で変われば定和ではない。ICM は外部選手・賞金配分で2人の効用和が一般に一定とは限らず、実証範囲外（特別な定和構成はここでは扱わない）。

- **独立 f64 BR**: 製品の public tree と terminal payoff pipeline を用い、全非同型化 public runout を列挙。terminal の raw chip 貢献と board は公開 action metadata と deal mask から復元し、`nlh::rank_of` と明示的な hole-pair 互換表で評価する。相手の生の f32 戦略累積を hand ごとに f64 で正規化（総和0なら一様）、行動 reach は親 reach に条件付き確率を掛ける。自手番では private hand ごとに max、相手手番では確率付き reach を渡して sum。chance では両者に blocker mask、固定した両 hole pair に対する `1/45` または `1/44` を使用する。相手 reach、終端和、後退 CFV、root 正規化まで f64。抽出された実数 profile に対する全木計算であり、値は浮動小数点である。
- **実 profile**: 履歴の行動確率や現在戦略を混ぜない。各座席が行動する全 infoset の own-reach 加重済み raw 平均累積を、更新時だけ座席別 buffer に保存する。選んだ時点が違っていても、座席単位の全行が同じ時点なので、各座席の behavioral/realization policy が保存される。stock 評価の直前だけ古い座席の raw 行と訓練 arena を swap し、`Solver::evaluate()` で両者の EV と gain を再計算して戻す。最新同士は stock 評価を、変化しない pair は前回の評価を再利用。最初の異時点 pair では混成後に独立 f64 BR も再実行し、swap 復元前後の訓練用平均 arena を BLAKE3 で比較する。regret は変更しない。保存したのはメモリ上の実 profile と数値ログのみ。公開 API・`.sol`・製品設定は変更せず、profile ファイルを出力していない。
- **stock 照合**: stock は exact terminal kernel を使用するが、reach/CFV と正規化後の平均は f32、root 集計は f64。`BR = gain + EV` の復元では `zero_sum=true` の IP の EV に `-EV0` を使う（gain 計算と同じ原点）。比較は source と混成の absolute BR、EV 和、`NashConv/2` のすべてで `2e-6 × pot BB`、terminal 定和は `1e-11 × pot BB`、独立混成 BR の再計算は `4e-13 × pot BB` の絶対許容差。
- **停止と費用**: 0.1/0.05/0.02% pot は `NashConv/2` 基準。候補は定和式と stock 再評価の**両方**が閾値以下になる最初の check を数える。cap までは停止せず測り、閾値未達は未達として扱う。Auto は製品 `next_evaluation` に stock の観測値と入力目標 0.02% を渡す。同一 schedule を両者で使い、候補値で cadence を変えた実験ではない。訓練と stock 評価を共通の baseline とし、参照 f64 BR、保存コピー、swap、stock 再評価を別時計で積む。初期化・監査 hash・JSON I/O は停止時間比較に入れない。独立 f64 BR を毎回実行して停止時だけ stock 再評価する費用と、stock から復元した BR で選ぶ場合の下限も計算する。後者は測定された f64 選択との一致を確認するための proxy で、実行時間 A/B や f64 保証ではない。

## 実験結果

**証明値と混成 profile の実測値は一致。速度改善の根拠は得られなかった。** 固定5反復間隔の turn でのみ2目標の初回到達が早まった。独立 f64 BR を加えるとその反復差より費用が大きく、製品の auto cadence（0.02% pot 目標）では到達反復も同じだった。

| fixture（公開ルールから作成した合成入力） | Board / SPR | root hands (OOP/IP) | nodes / chance edges | 定和 (BB) | 保存する raw 行の合計 |
|---|---|---:|---:|---:|---:|
| [River](river.toml) | Qs Jh 8h 3c 2h / 4.50 | 48/54 | 51 / 0 | 0 | 10,200 B |
| [Turn](turn.toml) | Tc 8s 4c 8d / 1.85 | 31/31 | 4,107 / 432 | 0.5 | 455,576 B |
| [Flop](flop.toml) | As 9s 6d / 1.10 | 11/10 | 116,580 / 21,315 | 0 | 4,001,088 B |

| 評価間隔 | 観測回数（異時点 pair） | 0.1% stock → 候補 | 0.05% stock → 候補 | 0.02% stock → 候補 | cap の stock / 候補 (% pot) |
|---|---:|---:|---:|---:|---:|
| River: 固定10 | 120 (89) | 140 → 140 | 220 → 220 | 420 → 420 | 1,200: 0.002035 / 0.002035 |
| Turn: 固定5 | 130 (80) | 200 → 195 | 265 → 265 | 645 → 630 | 650: 0.019244 / 0.018980 |
| Flop: 固定10 | 15 (0) | 90 → 90 | 150 → 150 | 両者未達 | 150: 0.045596 / 0.045596 |
| Turn: 製品 auto | 17 (4) | 200 → 200 | 300 → 300 | 650 → 650 | 650: 0.019244 / 0.019244 |

固定 turn は 195 反復で (OOP,IP)=(195,190)、630 反復で (630,615) を選択。630 の stock は 0.020473%、過去の同時点 profile の最良も 0.020426% だが、混成は stock 再評価 0.019750%、f64 定和式 0.019751%。その混成の EV は (−0.1871253, 0.6871254) BB、gain は (0.00150615, 0.00106130) BB。River の 240 反復でも (230,240) で 0.054874% → 0.040300%、過去の同時点最良 0.044127% を下回ったが、0.05% 初回到達はすでに220反復。Auto turn の 400 反復も (400,300) で 0.049675% → 0.042210%（同時点最良 0.043251%）。
固定・auto turn が共有する15時点では、mix の評価有無や評価時点列が違っても stock EV・gain・BR および独立 f64 BR が完全一致した。

全282 checkpoint の最大絶対誤差 (BB): stock BR 対 f64 `2.67e-7`、混成 stock BR 対選択 BR `1.97e-7`、混成 `NashConv/2` 対定和式 `1.72e-7`、stock/混成 EV 和対 `C` `2.13e-7`。最初の異時点 pair 3本の混成 f64 BR と保存した BR は数値上完全一致。bake の定和誤差は turn の最大 `1.78e-15 BB`。stock から復元した absolute BR だけを使った選択時点も全 checkpoint で f64 選択と一致した（この3木に限る）。

| 目標 / cadence | stock 訓練 + stock 評価 (s) | f64 BR + 変化時に stock 混成評価 (s) | f64 BR + 停止時のみ混成評価の見積 (s) | stock BR 再利用、停止時のみ混成評価の下限 (s) |
|---|---:|---:|---:|---:|
| Turn 0.1%、固定5 | 0.170 | 0.282 | 0.274 | 0.168 |
| Turn 0.02%、固定5 | 0.529 | 0.911 | 0.866 | 0.522 |
| Turn 0.02%、auto | 0.427 | 0.476 | 0.473 | 0.427 |

固定 turn の cap までの共通費用は 0.533 s。追加分は独立 f64 BR 0.354 s、座席行のコピー 0.00348 s（payload 33.7 MB）、往復 swap 0.00347 s、52回の追加 stock 評価 0.0450 s。コピーそのものより追加 BR が支配的。ただし f64 BR は独立照合のため hole-pair の積を走査する実装で、最適化された製品 kernel の見積ではない。Flop では異時点選択がなくても毎回両方の incumbent を更新し、60.0 MB をコピーした。stock BR 再利用の固定 turn での差は約1%で、計測誤差・追加初期化を除外した下限。auto run では再利用でも反復数の利益がない。各結果は共有ローカル機での1回の診断値であり、実停止 A/B、RSS、広い flop、同型化、多様な rake-free 木での速度は未計測。製品変更・受入機計測をこの結果だけで正当化しない。

## 再現

repo root で実行する。CPU は2 worker、ケースは逐次、乱数なし。ビルド手順・実行引数は [run.sh](run.sh)。同ファイルは実験固有 example を一時的にコピーし、ビルド時のみ製品 crate から参照し、実行前にコピーを削除する。

```sh
# 保存済みの証拠とハッシュを検査（solver を再実行しない）
python -B experiments/p1-improve-2026-11/certified-seat-portfolio-20261122/verify.py
# 同じ source と lockfile から再実行する場合（別の空出力先）
sh experiments/p1-improve-2026-11/certified-seat-portfolio-20261122/run.sh runs/p1-seat-1122/replay
python -B experiments/p1-improve-2026-11/certified-seat-portfolio-20261122/verify.py --data runs/p1-seat-1122/replay
```

[manifest.json](manifest.json) に source revision、ビルド設定、機材、binary・config・ログの SHA-256。`raw/` の JSONL は観測各回の原データ。`verify.py` は BR の seat 反転、最小値／同点の扱い、定和式の単調性、コピー量、混成時の stock 再評価、cadence、cap と誤差範囲を保存値から独立に点検する。再実行ログでは checkpoint と年齢、木サイズ、絶対 BR も比較し、壁時間は一致を要求しない。
