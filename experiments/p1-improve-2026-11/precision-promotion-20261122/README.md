# 同一ゲームでの Mixed → f32 DCFR（2026-11-22）

SOL-32の実験。基準は `ae15da1613fb7c99191861bad8ae573e9a00cfd7`。
[10月29日の収束測定](../../p1-efficiency-2026-10/storage-floor-20261029/README.md)は固定backendの比較で、今回の段階切替を試していない。
PF2の `i16-f32avg`（regretはnode単位のi16量子化、戦略累積はf32）とPF7のDCFRをそのまま使う。
PF11（容量が足りればf32、足りなければmixed）を変更しない。relock、途中でのmenu/range変更、製品checkpointとの互換性は対象外。

**判断: この切替を採らない。** 3木とも固定mixedより上限時点の残差が下がったが、9件の目標比較で固定f32より少ない反復で到達した例がない。受入機でも小型flopは厳しい目標まで約6–7%遅く、ピークメモリも増えた。製品・既定値は変更していない。

## 方法

- 3本の独立processで固定 `f32`、固定 `MixedStorage`、`MixedStorage → F32Storage` を比較。各木・方式で `CfrPrecision::F32`、alternating DCFR `(1.25, 0.5, 4, pow4_reset=false)`、同じroot rangeとpot。乱数を使わない（seedなし）。
- 全方式とも25反復ごとに `Solver::evaluate()`。切替は **mixedの最初の定期評価が `0.2% pot` 以下** の時点と先に固定し、探索しない。各目標 `0.1 / 0.02 / 0.005% pot` の最初の到達だけを記録し、到達後も同じ上限まで全曲線を測る。定期評価とは別に、切替直後だけ同じiterationで検証用の全木EV/BRを再計算する。
- 公開入力は11月の [`river_srp`](../instant-update-trees-20261110/configs/river_srp.toml)、[`turn_srp`](../configs/turn_srp.toml) と同梱小型flop [`flop_4bp`](../../../examples/hu-postflop/flop_4bp.toml)。3件ともcash rake 5%・cap 4 BBであり、表の品質は **half NashConv**（両席の `BR−EV` の和を2で割り開始potで正規化）。零和exploitabilityではない。
- 実装は [`promotion_probe.rs`](promotion_probe.rs)。`state()` で取得した `i16` 値ごとに `f32::from(raw) * regret_scales[storage_ref.index]`。engineの `update_regrets_i16_impl` と同じf32積であり、量子化前のregretの復元ではない。`into_game()` で同じ compiled game を移動し、既存のconfigで新f32 solverを作り、`restore_stream` で各regret・f32平均累積・元のiterationを設定する。再構築もgameの複製も0。旧backend形式をf32 checkpointとして読ませていない。
- 切替直後に全要素のdecode bit、f32戦略累積bitと全nodeの正規化後平均戦略bit、root weight bit・compiled treeの同一性を検査する。元のmixed snapshotをnode単位でstock `MixedStorage` に載せ、stock `F32Storage` と正規化後の全current policy entryを突き合わせる（CFR f32・診断f64とも絶対差 `1e-6` 以下）。切替前後の全木EV、両席のBR（`EV + gain`）、gainを照合（各 `1e-10` BB以下）。
- `algorithm_s` はpreflight + build + 最初のarena確保 + CFR + 定期EV/BR + 切替費用（snapshot・旧solver破棄とf32確保・decode/restore・snapshot破棄）。`elapsed_s` は同じ起点の実経過で、切替の全要素検査・追加評価も含む。どちらも保存なし。Windowsのpeakは `GetProcessMemoryInfo` のpeak working set、Linuxでは `/proc/self/status` の `VmHWM`。それぞれOSの累積high-waterで、周期サンプリングではない。

### 切替に必要な容量

storage要素数を `L`、storage ref数を `N` とすると、固定f32は `8L`、固定mixedは `6L+4N` bytes。転送中のarena最大は `max(12L+8N, 14L+4N)` bytes（snapshot取得中はmixed×2、旧solver破棄後はf32とmixed snapshot）。ここに1つのcompiled game、ref配列のコピー、最大1 nodeの検証用scratch、worker scratchが加わる。戦略累積の値は変わらないが、この公開API経路では同じf32累積のbufferが一時的に2本存在する。

容量判定は固定f32のpreflightと転送中の見積りの両方を通さなければならない。固定f32すら入らない木は切替の対象外。固定f32が入っても転送中の余分なarenaが入らない場合は対象外であり、PF11でmixedを選ぶ根拠を置き換えられない。

## 結果（Windows、2 thread、各1回）

各欄は最初に到達した定期評価の **反復 / `elapsed_s`（秒）**。右端は反復上限時点の half NashConv（% pot）。

| 木 | backend | 0.1% | 0.02% | 0.005% | 上限時点 % pot |
|---|---|---:|---:|---:|---:|
| river | 固定f32 | 225 / 0.014 | 525 / 0.027 | 1,100 / 0.053 | 0.000364 |
| river | 固定mixed | 250 / 0.016 | 550 / 0.031 | 1,425 / 0.071 | 0.003428 |
| river | 段階切替 | 225 / 0.016 | 550 / 0.036 | 1,250 / 0.078 | 0.000398 |
| turn | 固定f32 | 375 / 5.50 | 975 / 15.02 | 2,375 / 36.53 | 0.001379 |
| turn | 固定mixed | 425 / 6.50 | 1,125 / 17.01 | 2,700 / 43.93 | 0.004081 |
| turn | 段階切替 | 425 / 5.90 | 1,050 / 14.93 | 2,375 / 33.70 | 0.001550 |
| flop | 固定f32 | 125 / 14.58 | 250 / 27.52 | 500 / 52.58 | 0.001211 |
| flop | 固定mixed | 125 / 19.55 | 250 / 36.93 | 525 / 75.28 | 0.002524 |
| flop | 段階切替 | 125 / 18.08 | 250 / 34.50 | 525 / 69.59 | 0.001592 |

Turnの深い目標では切替が固定f32と同じ反復数で、単発elapsedは約8%短い。ただし300反復までの解の履歴が同一のmixedと切替同士でさえ、同じ定期チェックまでの `algorithm_s` が4.472秒対3.832秒（切替費用を含む）と14%ずれた。共有ローカルの時間差を方式の効果とは判定しない。

上限での切替の残差は固定mixedの0.12/0.38/0.63倍（river/turn/flop）だが固定f32の1.09/1.12/1.31倍。切替と固定f32の0.005%到達はriverで+150反復、turnで同数、flopで+25反復。Flopの最初の100反復だけをmixedにして固定f32の500反復に勝つには、定期評価と転送費用を無視しf32の反復単価を一定と仮定しても、mixedの反復時間がf32の0.75倍未満である必要がある。今回の固定backend全反復の平均CFR単価はf32/mixedで `0.0415/0.0444`、`14.23/14.55`、`107.02/117.67` ms。ローカルでmixedの単価優位は観測していない。静的backendの10月の速度差をこの同一木の受入計時へ転用しない。

### 切替境界と資源

| 木 | 切替反復 / % pot | current policy最大絶対差（f32 / f64） | 転送 / 検証 ms | arena最大 MiB（固定f32 / 切替） | peak working set MiB（f32 / mixed / 切替） |
|---|---:|---:|---:|---:|---:|
| river | 175 / 0.166656 | 1.19e-7 / 5.96e-8 | 0.136 / 0.462 | 0.065 / 0.113 | 7.21 / 7.22 / 7.30 |
| turn | 300 / 0.198945 | 1.79e-7 / 5.96e-8 | 15.4 / 147 | 29.79 / 52.15 | 45.33 / 37.70 / 67.29 |
| flop | 100 / 0.117742 | 1.79e-7 / 5.96e-8 | 60.8 / 666 | 119.82 / 210.48 | 180.63 / 158.66 / 275.61 |

全3件で累積と平均戦略はbit一致し、各席の全木EV・BR・gainの絶対差はすべて0 BB。切替までの各定期scoreも固定mixedと完全一致した。変換後の平均戦略を評価した結果であり、current policyを解として使ったのではない。木の再構築時間・複製数はともに0。

[コンパクト結果](windows-2t.json)に全9走の初回到達、最良値・末尾20%の範囲、CFR時間、切替直前・直後の席別EV/BR/gain、phaseごとの時刻とpeakを保存。[manifest](manifest.json)に入力・probe・binary・結果のSHA-256、元のローカルtraceの場所とhash、toolchainを記録した。[検証器](summarize.py)で、同一入力・間隔・上限、初回目標判定、切替位置、mixed prefix、境界不変条件を確認済み。

## 結果（AWS受入機、16/32 threads、各3回）

10月の測定には大きな木でmixedの反復単価が低くなる例があるため、ローカルの反復数だけで時間を決めず、稼働中の[同じSpot受入機](../board-throughput-20261122/spot.json)で公開`flop_4bp`を追加確認した。同一boot・native release・16/32 threads、3方式の順を巡回してそれぞれ3回、上限1,600反復（18走）。`algorithm_s`は木のbuild・定期評価・転送を含み、実験の全要素監査を除く。表は0.005% potに最初に届いたときの時間中央値で、`VmHWM`は各走全体の観測最大の中央値。

| threads | f32 → mixed → 切替の到達反復 | 各方式の `algorithm_s` (秒) | 各方式の `VmHWM` (MiB) |
|---|---|---|---|
| 16 | 500 / 525 / 525 | 8.695 / 8.920 / 9.157 | 205.5 / 175.4 / 296.1 |
| 32 | 500 / 525 / 525 | 7.968 / 8.395 / 8.512 | 218.7 / 189.9 / 305.2 |

同じ巡の切替/f32時間比の中央値は1.056と1.069。監査も入れた32 threadsの実経過は7.968秒→8.997秒。1,600反復時点の`NashConv/2`は固定f32 0.001211%、固定mixed 0.002524%、切替0.001592% pot。固定mixedに対する精度改善は再現したが、固定f32に対して速度・精度・メモリのどれも改善していない。この結果はメモリに収まる当該flopのもので、全サイズの木の順位ではない。

[全測定](aws/)と[再集計結果](aws/summary.json)を保持。基準archiveとprobeを別directoryに展開し、`cargo build --locked --release -p hu-postflop --example p1_precision_promotion_1122`、`RUSTFLAGS`追加指定なし。binary SHA-256 `d512ee4d7322ef9c60ccae7131ab0785321486e307adaf5f729686e13c01be71`。全18 traceから`summarize.py`で保存値を再構築して一致を確認した。

## 再実行

Linux再現はリポジトリrootで次を実行する。基準sourceを `git archive` で隔離し、再実行ごとに新しい出力先を使う。acceptance計時は排他状態の同一VMで16・32 threadを実行する。以下は実測した小型の公開flop。別の木なら `river` / `turn`、さらに大きい木なら `flop-srp` / `flop-3bp` を選べるが、後者は変換用の追加メモリまで確保可能であることが前提で、本実験では未測定。

```sh
D=experiments/p1-improve-2026-11/precision-promotion-20261122
OUT=runs/p1-promote-1122-accept
sh "$D/run.sh" build "$OUT"
for T in 16 32; do
  sh "$D/run.sh" sweep "$OUT" "$T" 8192 flop 3
done
python3 "$D/summarize.py" "$OUT"/flop-t*-r*.json > "$OUT/summary.json"
```

ローカルは2 thread、1回ずつ、各方式を別processで逐次実行。上限2,048 MiB、`river` 6,000、`turn` 4,500、`flop` 1,600反復。Linuxと同じ `sweep` / `summarize.py` を使い、Linux用CPU flagは使わない。打ち切りは未到達であり、漸近的な精度床を証明しない。10月のelapsedも今回のローカルelapsedも、受入VMでの時間を示さない。
