# leaf3：3人以上のflopのleafの採点と、2人のleafの差の読み替え

Preflop solver検証計画（2026-11）のうち、6人の決勝卓での外部の解との比べの結果から足した作業。2026-11-19に採点、2026-11-21に実験用のmodeの点検と、cloud（AWSのSpot）での解き直しを行った。再現状態は`partial`（外部の解・条件・木はlocal-onlyで、ここには方法と私たちのsolverの数値だけを書く）。

## 問い

Preflop solverは、3人以上でflopに進んだら、checkdownの値で終える。6人の決勝卓での外部の解との比べでは、外部の解との差がこのleafへ進む判断に集まった。

1. checkdownの値は、外部の解のEVと比べてどれだけずれているか。ずれは3人に固有か。
2. 2人のleafでsolverが持っている「flopの近似の値 − checkdownの値」を3人以上のleafへ読み替えると、外部の解との距離は縮むか。

外部の解の値は採点にだけ使う。leafの定数や重みを、外部の解に合わせて決めない。読み替えは診断のための実験で、製品の案ではない。製品の3人以上のflopをcheckdownで終える決まりは変えていない。

## 状態

- 採点：終えた（2026-11-19〜21）。数値はlocal-only。
- 実験用のmodeの実装と点検1〜4：終えた。4つとも通った。
- 解き直し（1000 iteration）：終えた。先に決めた基準は全部満たしたが、引きすぎた。
- 引きすぎの出どころの点検（solveなし）：終えた。平均を取るrangeは原因ではなかった。
- 利用者の選択で、原因の確認までで区切った（2026-11-21、[判断「3人以上のleafの引きすぎの扱い」](../decisions.md#判断の記録)）。製品の3人以上のflopをcheckdownで終える決まりはそのままである。3人用のleafの作り直しは、組の決め方の比べ直しの後に設計の話として扱う。

## 入力と環境

- source revision：`c9202fcd`（mode、test、点検3の道具、cloud用のjob）。結果の記録は`5cea8007`。branch `p2-verify-2026-11`、pushしていない。
- 条件・木・外部の解：[6人の決勝卓での外部の解との比べ](../w-wizard-icm-20261119/README.md)と同じ。local-only。
- 始点：6人の決勝卓での外部の解との比べの1回目のpassのprofile（`A.profile.json`）と、最後の解（点検3・4）。
- 手元の機械：Windows 11、Intel Core i7-10700KF、RAM 31.9 GB（実装、cargoの検査、照合）。
- cloud：AWS us-east-2c、`c7a.8xlarge`、Spot、$0.417〜0.423/時。binaryはjobが機械の上でbuildする。binaryのhashとtoolchainの版は未取得である。

## 方法

### 採点（外部の解を読むだけ）

- 的は、callすると必ず3人のflopに進むBBの6 node（open、callが1人、SBがfoldした後）である。外部の解のcallのEV（169 class）で、候補の「BBのcallの値」を採点する。
- 物差しは3つである。偏り（候補 − 外部の解の平均）、符号の一致（callがfoldより良いかどうかが外部の解と同じになるrangeの割合）、損（callかfoldかを候補の符号で決めたときに、外部の解のEVで失う量）。
- 候補：今のcheckdown、いつもfold、1つのstreetだけbetを許す形、2人のnodeでの「checkdown − flopの近似」を引く形。
- scriptは外部の解のJSONを読むので、commitしていない。主worktreeの`.cache\p2-verify-handoff\scripts\leaf3\`にある（`score.py`、`hu_calls.py`、`hu_street.py`、`l1_check.py`、`calling_weight.py`）。

### 読み替えのmode

flag `--l1-leaf3-transfer true|false`（既定は`false`）。実装は`crates/mw-preflop/src/trunk/l0/transfer.rs`にある。

- 3人以上のflopのleafの各席について、相手になる2人のleaf（同じ行動のpathで、ほかの席がfoldしたもの）を探す。
- 2人のleafでの「flopの近似の値 − checkdownの値」を、そのleafの重みで平均した量を、3人以上のleafのcheckdownの値に足す。その量は、2人のleafと席ごとに1つの数である。
- 相手のleafが無い3人以上のleafには、何も足さない。
- `--l1-leaf3-log`で、転送した量を50 iterationごとにJSON linesで書く。`node_ev_cards`の出力にも転送した量の一覧を足した。
- modeを入れた状態は、modeの無い設定では読めない（identityの不一致で拒む）。

### 解き直し

6人の決勝卓での外部の解との比べの2回目のpassと同じ設定で、modeだけを入れ、0 iterationから1000 iteration解いた。flopの群は1回目のprofileのもの（`own:49:A.profile.json`）である。500 iterationでprofileを書く。jobは[`../w-wizard-icm-20261119/scripts/job_leaf3.sh`](../w-wizard-icm-20261119/scripts/job_leaf3.sh)、転送した量の表は[`../w-wizard-icm-20261119/scripts/leaf3_g.py`](../w-wizard-icm-20261119/scripts/leaf3_g.py)で作る。

## 点検（解き直しの前）

| 点検 | 内容 | 結果 |
|---|---|---|
| 1 | modeがoffのとき、既存のtestと出力が変わらない | 通過。`cargo fmt --all --check`、`cargo build -p cli`、`cargo clippy --workspace --all-targets -- -D warnings`は通った。`cargo test --workspace -j 4`は失敗0（mw-preflopは384通過、12は元からignored）。modeがoffのsolveをstateから読み直すと、profileとPostflopの平均がbyte単位で同じ |
| 2 | chip EVの3席の木で、両席の転送した量の和が0 | 通過。合成の表では、全ての2人のleafで和が1e-7未満。1 threadと4 threadで平均のprofileも一致 |
| 3 | 6-max Tournament ICM Preflop Asymmetric General で、読み替えが付くleafの割合 | 通過。下の表 |
| 4 | 6人の決勝卓での外部の解との比べの最後の解にmodeを付けたときの、BBのcallの値の動き | 通過。下の表 |

点検2の注意：実物の表を使った規模の小さな木（3席、各席9種類の手、stack 6 bb）では、和は−0.09〜+0.02 bb（potの2%以内）で、厳密な0にならない。相手の手との重なりをclassの単位で近似しているためと見ている（推測）。6-max Tournament ICM Preflop Asymmetric General のような広いrangeでの大きさは測っていない。

点検3（6-max Tournament ICM Preflop Asymmetric General、6人の決勝卓での外部の解との比べの最後のprofile）。3人以上のflopのleafは1,013個で、reachの合計は全handの13.5%である。

| 読み替えの付き方 | leafの数 | 3人以上のleafのreachに占める割合 |
|---|---:|---:|
| 全部の組に付く | 60 | 99.71% |
| 一部の組だけ | 148 | 0.05% |
| 付かない | 805 | 0.24% |

付かない原因は、ほぼ全部「同じ行動のpathが無い」で、3-bet以上のpotに集まる。

点検4（on − off。単位は賞金総額の%）。動きはclassによらず一定だった。modeがoffの出力は、6人の決勝卓での外部の解との比べの出力と全5,142 nodeで一致した。

| openの席 | BBのcallの値の動き | 転送した量（BB） | 転送した量（openの席） | 2つの転送した量の和 |
|---|---:|---:|---:|---:|
| LJ | −0.1290 | −0.1290 | −0.0040 | −0.1330 |
| HJ | −0.1442 | −0.1442 | +0.0117 | −0.1325 |
| CO | −0.1316 | −0.1316 | +0.0004 | −0.1312 |
| BTN | — | −0.1426 | +0.0089 | −0.1337 |

- BTNがopenするlineは、点検4の6 nodeに入っていない。
- 2つの転送した量の和は、どのleafでも約−0.13で、0ではない。6-max Tournament ICM Preflop Asymmetric General はICMの条件なので、値の和が0になる決まりは無い。原因は確かめていない。
- 点検4の見込みの値は外部の解のrangeから出したので、ここには書かない。

## 実行

| 段 | instance | thread | iteration | 時間 | 記憶の山（GiB） |
|---|---|---:|---:|---:|---:|
| 前半 | c7a.8xlarge | 32 | 0 → 500 | 53:56 | 20.8 |
| 後半 | c7a.8xlarge | 32 | 500 → 1000 | 53:59 | 20.5 |
| 行動の値（`node_ev_cards`） | c7a.8xlarge | 32 | — | 7:12 | 5.8 |
| 評価（1024 board） | c7a.8xlarge | 32 | — | 2:40 | 8.1 |

- Spotの回収は無かった。
- 1回目の起動（12時47分）は、点検4を照合して合図を返すPC側のscriptの誤りで、solveを始めずに終わった。点検4そのものは、同じ出力を正しく照合して合格だった。点検の部分を省いた設定で起動し直した（13時17分）。
- 費用は合わせて約$1.15である（1回目 約$0.21、2回目 約$0.92、disk 約$0.02。上限$2.5）。終わった後、instance、volume、launch templateが残っていないことを確かめた。

## 結果（私たちのsolverの数値）

**評価**（`--evaluate-profile`、modeを入れたまま、1024 board）：NashConv 0.00321、held 0.00227（単位は条件の`payouts`と同じ。6席のgainの和。席ごとのgainは0.0002〜0.0009）。転送を最後のprofileに固定して測った値で、転送なしの6人の決勝卓での外部の解との比べのNashConv（0.00205）と並べて比べる値ではない。`auxiliary_nash_conv`は0.905である。

**転送した量**（2人のleaf「open、ほかは全員fold、BBがcall」。BBの側。単位は賞金総額の%）：

| openの席 | 50 | 250 | 500 | 550 | 750 | 1000 | 1000のraiserの側 |
|---|---:|---:|---:|---:|---:|---:|---:|
| LJ | −0.251 | −0.146 | −0.131 | −0.151 | −0.151 | −0.146 | −0.010 |
| HJ | −0.215 | −0.168 | −0.138 | −0.156 | −0.158 | −0.152 | −0.000 |
| CO | −0.235 | −0.157 | −0.132 | −0.152 | −0.158 | −0.145 | −0.012 |
| BTN | −0.259 | −0.173 | −0.156 | −0.170 | −0.180 | −0.170 | +0.014 |

- 50 iterationから500 iterationで、絶対値が減った。500 iterationのprofileを書いた直後に0.02ほど戻り、そこから1000 iterationまではほぼ横ばいである。
- raiserの側はほぼ0である。2席の和は、500 iterationで−0.144〜−0.153、1000 iterationで−0.153〜−0.157だった。

**Preflopの終わり方**（私たちの解のlineの確率）：

| 終わり方 | 6人の決勝卓での外部の解との比べの解 | modeあり、500 | modeあり、1000 |
|---|---:|---:|---:|
| 3人以上のflop | 13.468% | 0.193% | 0.241% |
| 2人のflop | 12.056% | 17.160% | 18.809% |
| all-inのshowdown | 14.120% | 15.031% | 15.034% |
| 争いなし | 60.356% | 67.615% | 65.916% |

**外部の解と比べた結果**（向きだけ。数値はlocal-only）：

- 先に決めた主の基準は、3つとも満たした。守りの4群（open、vs open、vs 3-bet+、vs all-in）の距離は、どれも小さくなった。
- 500 iterationから先で、外部の解との距離はほとんど動かなかった。
- callの値の差（私たち − 外部の解）は、符号が逆になった。6人の決勝卓での外部の解との比べの解はcallが多すぎ、今回は少なすぎる。3人以上でflopに進むlineは、外部の解より少なくなった。
- 席ごとに見ると、BBは差の絶対値が減り、SBの2群は増えた。読み替えはSBには強すぎる。

## 引きすぎの出どころの点検（solveなし、外部の解も使わない）

平均を取るrangeの違いが原因かを確かめた。2人のleafでのclassごとの差（flopの近似 − checkdown）を、3人以上のleafに届くBBの重みで平均し直した量を、今の読み替えの量と比べた。

確かめ：同じ計算で「SBがall-in、BBがcall」のshowdownの値を出すと、169 classすべてでexportと小数5桁まで一致した。差を2人のleafの重みで平均すると、exportの転送した量と4本の2人のleafすべてで小数4桁まで一致した。

| 3人以上のleafに届くrange | 差の元 | leafの数 | 今の読み替えの量 | 平均し直した量 | 差 |
|---|---|---:|---:|---:|---:|
| 1000 iterationの解（BBのcallは狭い） | 1000 iterationの解 | 5 | −0.143 | −0.150 | −0.007 |
| 6人の決勝卓での外部の解との比べの解（BBのcallは広い） | 1000 iterationの解 | 11 | −0.144 | −0.133 | +0.012 |
| 6人の決勝卓での外部の解との比べの解 | 同じ解にmodeを入れたexport | 11 | −0.138 | −0.128 | +0.010 |

- BBの側では、平均を取るrangeを替えても、転送の量は0.01前後しか変わらない。向きもrangeで変わる。この疑いは引きすぎを説明しない。
- raiserと、最後でないcaller（SB、cold callした席）の平均し直した量は、手元の出力からは計算できない。今の読み替えの量は、cold callしたBTNで−0.02〜−0.03、cold callしたCOで−0.05〜−0.07、callしたSBで−0.16〜−0.20、raiser（open、cold call、BBのcallのline）で−0.05〜−0.13である。
- open、cold call、BBのcallのleafでは、3席の転送の和が−0.24〜−0.29になる。相手のleafが2つあり、それぞれで2席の和が−0.11〜−0.19だからである。引きすぎの元としては、平均のrangeより、2人のleafの差を2回分足すことを先に疑う（推測）。

## 限界

- 外部の解のPostflopのmodelと精度は見えない。言えるのは「外部の解のEVと比べて」の差である。
- 採点の的はBBの席だけである。raiserとcallerの側のleafの値は、外部の解から直接は取り出せない。raiserの側の読み替えが妥当かは、確かめていない。
- 読み替えに理論の裏づけは無い。外部の解に合わせずに引きすぎを埋める決め方は、見つかっていない。
- 評価のNashConvは、転送を固定した目安である。
- 変種（classごとの差を持ち、3人以上のleafの重みで平均する形）は、実装も起動もしていない。

## 保持

| もの | 場所 | 大きさ | 利用できるか |
|---|---|---:|---|
| 解き直しの最後の学習状態`L.state` | S3（keyは下のfolderの記録にある） | 7.9 GB | 残している。iterationの追加ができる唯一の点。消してよいかを利用者に尋ねている |
| cloudの出力、比較の表、報告 | `E:\solvers-data\p2-verify\leaf3\cloud\w-leaf3b\`（`report.md`、`compare-500.md`、`by-seat-500.md`、`tau-range-a.md`〜`c.md`、`pair-sums.md`） | 未取得 | local-only。外部の解と比べた数値を含む |
| 設計の控えと、rangeを替えた平均のscript | `E:\solvers-data\p2-verify\leaf3\`（`DESIGN.md`、`tau_range.py`） | 未取得 | local-only |
| 採点、点検、結果、出どころの報告の写し | 主worktreeの`.cache\p2-verify-handoff\reports\`（`2026-11-19-leaf3-scoring-1.md`、`2026-11-21-leaf3-transfer-checks.md`、`2026-11-21-leaf3-transfer-result.md`、`2026-11-21-leaf3-transfer-tau-range.md`） | 各7〜17 KB | local-only。外部の解と比べた数値を含む |
| 指示書 | 主worktreeの`.cache\p2-verify-handoff\STEP-LEAF3-TRANSFER.md` | 12 KB | local-only |

hashは取っていない。local-onlyの結果は、今のところ手元のPCにだけある歴史的な記録で、外部の解の入力が無い環境では再計算できない。
