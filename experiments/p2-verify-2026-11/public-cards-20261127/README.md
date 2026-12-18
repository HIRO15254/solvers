# 組を決めるときに、まだ配られていない札を使わない

Preflop solverの精度の見直し（2026-11-27）で見つけた点の確かめである。flopの近似は、flopとturnで手を組に分けるとき、その時点では見えていないはずのturnとriverの札の影響を受けていた。ここでは、見えている札だけで組を決める実験用のmodeを足し、製品の組の決め方と比べる。

- 決めたこと：判断「見えている札だけで組を決める修正と、checkdownの木での測定」と判断「見えている札だけで組を決めるmodeを、製品の既定にするか」。[判断の記録](../decisions.md#判断の記録)にある。
- はじめは製品の既定を変えず、実験用のmode（`--l1-relative-population public`、そのときの既定は`board`）として入れて測った。結果を見た利用者の判断「見えている札だけで組を決めるmodeを、製品の既定にするか」（2026-11-28）で、`public`を製品の決め方にした（製品計画の見えている札だけで組を決める決まり）。[既定の切り替え](#既定の切り替え2026-11-28)にある。

## 何が起きていたか

flopの近似は、board（flop・turn・riverの5枚）を1つ引いて、その上でPostflopの木を1回たどる。各地点で、手を「自分のrangeの中での強さの順位」と「相手のrangeに対する勝率」で組に分け、組ごとに1つの戦略を持つ。

今の実装は、順位と勝率を数えるときの母集団を「5枚のどれとも重ならない手」にしている。flopの地点でも、まだ配られていないturnとriverの札と重なる手が、母集団から抜ける。そのため、同じflop・同じ手・同じrangeでも、後から出る札によってflopの組が変わる。

- 例（2026-11-27に手元で確かめた）：flop 9c7d4s、手TcTd、相手のrangeがAAと22だけのとき、flopの組は、runoutがAcAdなら勝率の段3、2c2dなら段0、Kh3hなら段2になった。
- 実際のpokerでは、flopの判断はflopの3枚しか知らない。今の実装は、flopの戦略の選び方を通じて、後の札の情報を少し使っている。

場所は`crates/mw-preflop/src/trunk/l1/cards.rs`の`Board::new`（順位と勝率の並び）と、`pass.rs`のreachの受け渡しである。

## 直し方

`--l1-relative-population public`のとき：

- flopの地点は「flopの3枚と重ならない手」（1,176通り）、turnの地点は「4枚と重ならない手」（1,128通り）で、順位と勝率を数える。riverは今までと同じである（5枚とも見えている）。
- そのために、後の札と重なる手のreachも、その札が出る地点まで運ぶ。値と後悔の計算は、今までどおり、引いたboardと重ならない手だけで行う。
- 組の数、保存する戦略の形、計算量はほぼ変わらない（flopで運ぶ手が9%増えるだけである）。
- 学習状態の識別子は変わる。`board`で作った学習状態を`public`で続けることはできない。

`board`（前の決め方）のときの計算は、手の集合も足す順番も変えていない。

## 確かめ

- 機械的な確かめ（単体test `public_cards_bucket_flop_and_turn_nodes_alike_on_every_runout`）：
  - `public`のpassの値が、別の書き方の計算（地点ごとにrange全体を持ち歩き、札から直接「見えている札と重ならない手」を数える）と一致する。
  - 同じflopを持つ3つのboardで、flopの地点の組がすべての手で一致する。flopとturnが同じ2つのboardで、turnの地点の組が一致する。
  - `board`では、同じflopでもrunoutによって組が変わる手がある。
  - `public`の母集団をわざと元に戻すと、このtestは落ちる（1回確かめた）。
- 既定が変わっていないことの確かめ：6-max Cash Preflop Symmetric 100bb ProductのUTG open・CO 3bet・UTG 4bet・CO callを、既定のまま手元で学習して診断し、記録の診断とbyte単位で比べた。一致した。
- threadの数で結果が変わらないことの確かめ：同じ行動の並びの`public`（基準の段）を、4 threadと12 threadで学習した。診断はbyte単位で一致した。

## 測り方

組の決め方の比べ直しと同じ12本のline、同じ正解（正解の解き直しで0.1% potまで解き直した1 sizeの正解）、同じ手のまとめ方の誤差で、製品の組の決め方の`public`を記録の製品の組の決め方と比べる。

- 段は2つ：基準の段（32 board、2,000 iteration）と、128 boardの段。
- 学習と診断のcommandは、記録の製品の組の決め方に`--l1-relative-population public`を足しただけである。128 boardの段は、記録と同じく`--l1-boards 128`を足す。
- 基準にする製品の組の決め方の診断は、記録のものをそのまま使う（学習し直さない）。
- 差は、flopを対にして出し、jackknifeのSEを付ける。まとめは、lineの数で重み付けたものと、条件の単純平均の2通りを出す（組の決め方の比べ直しと同じ）。
- 手元のPC（16 thread）で走らせる。cloudは使わない。基準の段は4 threadの学習を3本ずつ並べた。
- 128 boardの段は、はじめ3本ずつ並べたが、PCの仮想記憶の上限に当たって学習が起動で落ちた（計算の誤りではない）。6-max Cash Preflop Symmetric 100bb Productの5本は4 threadで走り、残りの7本（同じ木のHJ open・BB callとBTN open・BB 3bet・BTN call、6-max Cash Preflop Asymmetric Product、6-max Tournament ICM Preflop Asymmetric Product）は、1本ずつ12 threadで走らせ直した（`b128t`）。threadの数は結果を変えない（上の確かめ）。

Preflopの戦略への影響は、別にbenchmarkの木で見る（基準の段の採点の後に足した）。

- HU Cash Preflop Symmetric 20bb Bench（2人、20bb、Postflopあり。`examples/bench/hu_20bb_postflop.toml`）を、推奨の手のまとめ方で、PreflopとPostflopを一緒に2,000 iteration解く。`board`と`public`を、boardのseed 1・2・3で解く（6本）。
- Preflopの戦略の違いは、`n6-crossplay-20261119/scripts/l0_distance.py`（変更なし）で測る。判断ごとの確率の違い（total variation）を、その判断に着く頻度で重み付けて平均する。
- 「分け方だけが違う組」の違いを、「seedだけが違う組」の違いと比べる。解の中で測ったNashConvと、席の値も並べる。
- この木は公開のbenchmarkで、正解は使わない。結果は`results/b6-table.json`に置く。

## 先に決めた読み方

基準の段の結果を採点する前に決めた。

1. `public` − 製品の組の決め方が、12本のまとめで、SEの2倍を超えて悪くなければ、「精度を落とさずに誤りを直せる」と読む。SEの2倍を超えて良ければ「精度も上がる」と読む。
2. SEの2倍を超えて悪ければ、「今の実装は、後の札の情報を使うことで、正解に近く見えていた」と読む。その場合も、後の札を使う戦略は実際には打てないので、誤りであることは変わらない。既定を替えるかどうかは利用者に諮る。
3. 崩れない基準（基準の段から128 boardへ標本を4倍にして、手のまとめ方の誤差が「SEの2倍（最小0.1）」を超えて悪化したら不合格）を、`public`と製品の組の決め方の両方で、lineごとに見る。`public`で不合格が減れば、「後の札の漏れが、標本を増やすと悪くなる現象の一因だった」という推測を支持する。減らなければ、その推測は支持されない。
4. 正解との差は、手のまとめ方の誤差だけを測る。Preflopの戦略への影響は、HU Cash Preflop Symmetric 20bb Benchで見る。
5. HU Cash Preflop Symmetric 20bb Benchでは、分け方を替えたときのPreflopの戦略の違いが、seedを替えたときの違いと同じ程度かそれより小さければ、「Preflopの戦略はほとんど動かない」と読む。はっきり大きければ、「既定を替えるとPreflopの解が動く」と読み、どこが動くかを見る。この読み方は走らせる前に決めたが、ここに書いたのは結果を見た後である。

限界：

- 正解は1 sizeの木である。bet sizeを絞った影響は入らない。
- 手のまとめ方の誤差は「flopの近似が出す値」と正解の値の差である。`board`のflopの近似の値は、後の札を使える分だけ、実際に打てる戦略の値より良く出ている可能性がある。`public`の値にはその分が無い。2つの手のまとめ方の誤差は、厳密には同じものを測っていない。
- 手のまとめ方の誤差は、固定したPreflopのrangeでの比較である。Preflopを一緒に学習したときの変化は、HU Cash Preflop Symmetric 20bb Benchでしか見ていない。3人以上の卓では測っていない。
- 学習のseedは1つである。SEはflopのゆれだけを表し、学習のseedのゆれは入っていない（組の決め方の比べ直しと同じ）。

## 結果（2026-11-27）

再現状態は`partial`である（固定したlineの入力と正解、出力はlocal-only。HU Cash Preflop Symmetric 20bb Benchは、公開のconfigとここのscriptで再現できる）。

### 固定したline（12本、正解との差）

学習は24本（基準の段と128 boardで各12本）で、最後まで落ちたものは無い（記憶の不足で起動に落ちた分は走らせ直した）。差は`public` − 製品の組の決め方で、負が「正解に近い」である。

| 段 | lineの数で重み付け | 条件の単純平均 | 読み |
|---|---|---|---|
| 基準の段 | −0.13 ± 0.07 | −0.14 ± 0.10 | 範囲内（悪くない） |
| 128 board | −0.20 ± 0.07 | −0.23 ± 0.09 | 良い |

- 悪くなったlineは、どちらの段にも無い。SEの2倍を超えて良いのは、基準の段で6-max Cash Preflop Symmetric 100bb ProductのUTG open・SB 3bet・UTG call（−0.54 ± 0.17）、128 boardで同じ行動の並び（−0.67 ± 0.23）と6-max Tournament ICM Preflop Asymmetric ProductのHJ open・BB call（−0.56 ± 0.27）である。
- 差が負のlineは、基準の段で12本のうち10本、128 boardで9本である。
- 条件ごとに見ると、128 boardで6-max Cash Preflop Symmetric 100bb Productは良く（−0.12 ± 0.05）、6-max Cash Preflop Asymmetric Product（−0.13 ± 0.12）と6-max Tournament ICM Preflop Asymmetric Product（−0.45 ± 0.23）は範囲内である。基準の段は3条件とも範囲内である。
- 差の大きさは小さい。手のまとめ方の誤差そのもの（lineによって約0.6〜4.0）に比べて、まとめで0.1〜0.2である。

先に決めた読み方の1に当てると、基準の段では「精度を落とさずに誤りを直せる」、128 boardでは「精度も上がる」になる。

### 標本を増やすと悪くなる現象（崩れない基準）

基準の段から128 boardへ標本を4倍にしたときの悪化を、lineごとに見た。

- 製品の組の決め方で不合格なのは6-max Cash Preflop Symmetric 100bb ProductのUTG open・SB 3bet・UTG callの1本（+0.82 ± 0.26）である。`public`でも同じ行動の並びが不合格で（+0.70 ± 0.23）、不合格の数は1本のまま変わらない。
- 12本のまとめは、製品の組の決め方（−0.09 ± 0.11）も`public`（−0.16 ± 0.14）も範囲内である。
- この行動の並びは、どちらの段でも`public`のほうが正解に近い。しかし、標本を増やすと悪くなる動きそのものは残った。

先に決めた読み方の3に当てると、「後の札の漏れが、標本を増やすと悪くなる現象の一因だった」という推測は支持されない。この現象の原因は別にある。

### Preflopの戦略（HU Cash Preflop Symmetric 20bb Bench）

6本とも2,000 iterationまで解いた。数値は`results/b6-table.json`にある。

| 比べた組 | 組の数 | Preflopの戦略の違い（平均、%） | 幅 |
|---|---:|---:|---|
| 分け方は同じ、seedが違う | 6 | 1.97 | 1.69〜2.14 |
| 分け方が違う、seedは同じ | 3 | 1.37 | 1.35〜1.43 |
| 分け方もseedも違う | 6 | 2.20 | 1.93〜2.33 |

- 分け方を替えたときの違い（1.37%）は、seedを替えたときの違い（1.97%）より小さい。分け方もseedも違う組（2.20%）は、seedだけが違う組より少し大きいだけである。読み方の5に当てると、「Preflopの戦略はほとんど動かない」になる。
- 解の中で測ったNashConvは、`public`が0.0126〜0.0137 bb/手、`board`が0.0139〜0.0145 bb/手である。3 seedとも`public`のほうが小さいが、差は約1割である。
- BTNの値は、`board`が+0.0603〜+0.0612 bb/手、`public`が+0.0608〜+0.0610 bb/手で、seedのゆれの中で同じである。
- 学習の時間は、同じ条件で並べて測っていないので比べていない。

### 分かったこと

- 見えている札だけで組を決めても、正解との差は悪くならない。128 boardでは少し良くなる。
- 2人のbenchmarkの木では、Preflopの戦略はseedのゆれより小さくしか動かない。
- 標本を増やすと悪くなる現象は、この修正では直らない。

### まだ分かっていないこと

- 3人以上の卓（製品の主な使い方）で、Preflopの解と時間がどう変わるか。測らないまま既定を替えた。
- 標本を増やすと悪くなる現象の原因。

## 既定の切り替え（2026-11-28）

利用者の判断で、`public`を製品の決め方にした。製品計画では見えている札だけで組を決める決まりである。

替えたもの：

- 製品（`solvers`のPreflop solver trunk）は、常に`public`で解く。入力のkeyは設けない。
- codeでは、決め方を`trunk::l1::Relative`の`population`に持たせた。製品の`CardSpec::source`は`Population::Public`を入れる。11-27に入れた仮の包み（`PublicCards`）は消した。
- 実験CLI（`trunk_solve`、`l1_leaf_diag`）の`--l1-relative-population`は、既定を`public`にした。`board`は、2026-11-27までの記録を再現するためだけに残した。保存したPostflopの平均を読む実験CLI（`node_ev`、`node_ev_all`、`node_ev_cards`）にも同じflagを足した。
- `public`と`board`は、学習状態の識別子が違う。`board`の識別子は今までと同じなので、前の記録は`board`で読める。
- 文書：製品計画（見えている札だけで組を決める決まりと第3.4節の表）、仕様（`docs/mw-preflop.jp.md`）、入力の規範、CLIの手引き、利用の手引き（再開できないときの対処）、CHANGELOG。

確かめ（手元のPC）：

- flagなしで6-max Cash Preflop Symmetric 100bb ProductのUTG open・CO 3bet・UTG 4bet・CO callを学習して診断すると、上の基準の段の`public`の診断とbyte単位で一致した。
- `--l1-relative-population board`を与えると、記録の製品の組の決め方の診断とbyte単位で一致した。
- 製品のCLIで、前の決め方で作ったtrunkのcheckpointを再開すると、exit 3と`L1 state options/source/layout identity mismatch`で止まり、元のcheckpointとsolutionは変わらなかった。同じcheckpointは、前のbinaryでは再開できた（対照）。新しいbinaryのsolveとresumeは通った（2人・20bbの小さいconfig、6 iterationと9 iteration）。
- 学習の時間は、同じ行動の並び（基準の段、4 thread）を2つ同時に走らせて、`public`が4分43秒、`board`が4分41秒だった。差は約1%である。1本だけの測定である。
- `cargo fmt --all --check`、`cargo clippy --workspace --all-targets -- -D warnings`、`cargo test --workspace`は通った。

残る注意：

- 同じconfigでも、製品の解の数値は前と変わる。前のtrunkのcheckpointは再開できない（trunkはまだreleaseしていないので、影響するのは開発中のrunだけである）。
- この検証の記録の製品の組の決め方（`board`で学習したもの）と新しい学習を比べるときは、どちらの決め方かを揃える。

## file

| file | 中身 |
|---|---|
| `scripts/run_local.sh` | 固定したlineの学習と診断を、記録のrunner（`p2-abstraction-2026-11/bench/aws/matrix_run.py`、変更なし）で手元のPCに走らせる |
| `scripts/spec-*.json` | 段と条件ごとのlineとflag（`repro`：11-27の既定（`board`）のままの再現、`d1`、`b128`、`b128t`：1本ずつ走らせた128 board、`threads`：threadの数の確かめ、`p2d15-default`：切り替えの後にflagなしで走らせたもの、`p2d15-board`：切り替えの後に`board`を与えたもの）。`spec-b128-K1.json`の7本のうちHJ open・BB callとBTN open・BB 3bet・BTN callは記憶の不足で落ち、`b128t`で走らせた。`repro`のspecは、切り替えの後に走らせると`public`になる |
| `scripts/score.py` | 組の決め方の比べ直しの採点（`step4-sb-20261121/scripts/b2_score.py`）の部品を使って、`public`と記録の製品の組の決め方を比べる |
| `scripts/run_b6.sh` | HU Cash Preflop Symmetric 20bb Benchを、`board`と`public`、seedごとに解く |
| `scripts/b6_table.py` | HU Cash Preflop Symmetric 20bb Benchの解の組ごとに、Preflopの戦略の違いとNashConvと値を表にする |
| `results/b6-table.json` | HU Cash Preflop Symmetric 20bb Benchの結果（解ごとのNashConvと値、組ごとの違い） |

再現：

```text
cargo build --release -p mw-preflop --example trunk_solve --example l1_leaf_diag
CPUS=12 bash scripts/run_local.sh d1 K1 K3 K6
CPUS=12 bash scripts/run_local.sh b128 K1
CPUS=12 bash scripts/run_local.sh b128t K1 K3 K6
python scripts/score.py PLAN.json E:/solvers-data/p2-verify/public-cards OUT_DIR
THREADS=8 bash scripts/run_b6.sh OUT_DIR 2000 1 2 3
python scripts/b6_table.py OUT_DIR --json results/b6-table.json
```

`PLAN.json`は、組の決め方の比べ直しの128 boardの比べの採点の計画（`E:\solvers-data\p2-verify\step4\b2\score\plan-b2.json`）である。測定のcodeは`ab2ad062`、切り替えの確かめのcodeはその次のcommitのものである。specは`--l1-relative-population public`を明示しているので、どちらのcodeでも同じ学習になる。記憶に余裕のあるPCでは、`b128`の6-max Cash Preflop Symmetric 100bb Productが7本とも走る。そのときは、`b128t`の同じ木は走らせない。

## local-onlyのもの

`E:\solvers-data\p2-verify\public-cards\`：入力（`input-K*`、組の決め方の比べ直しの固定の組の選び直しの入力の写し）、学習と診断の出力（`repro\`、`d1\`、`b128\`、`b128t\`、`threads\`、`p2d15-default\`、`p2d15-board\`）、採点（`score\score.md`、`score\score.json`。lineごとの手のまとめ方の誤差の表はここにある）、HU Cash Preflop Symmetric 20bb Benchの解（`b6\`）、切り替えの確かめに使った製品のrunと前のbinary（`p2d15\`）。
