# Preflop solver（P2）の棚卸し：仕様、推奨、不要なのに残っているもの

状態：調べた結果と案（2026-12-17）。本文と表は、決まる前のcodeと文書の状態を書いたものである。

同じ日に決まったこと：

- 旧方式を削除する条件の読み方（第3.2節）。
- 第4節の「決めてもらうこと」の3つ。どれも、案のとおりに決まった。
- 受け入れは、行わずに通過とみなす（配布計画のRP8）。

その後の変更（2026-12-17）：

- 第3.1節で「keyを消す」とした入力は、消した。
- 第3.2節の旧方式は、削除した。同じ節の表にある部品、入力key、成果物の形式、CLIのflagは無くなった。古い入力と成果物は、errorで断って再solveを案内する。
- 第3.4節の「直していない古い記述」の1つ目（P2規範の成果物と照会の節）は、codeと照らして書き直した。
- 第3.3節で「消す」とした実験用の部品は、削除した。残したものが2つある。flopごとの強さの表を書き出す道具（`flop_features`）は、製品に同梱するflopの群（49群）の元の入力を作る道具でもあるので、残した。重み付きのflopの一覧を読む部品は、戦略を固定して解く形（残した）が使うので、その形の中に残した。
- 実験用の道具は、19本から18本になった（旧方式の削除で、`mwsol_rewrite_bench`を消した）。
- 消した部品を使う過去の実験は、当時のcommitでしか再現できない。

Preflop solverの設定と部品を、次の3つに分けて並べた。受け入れ（[Postflopの値を境界で切る計画](2026-12-16-p2-value-boundaries.jp.md)の手順E）の前に、仕様書を今のcodeに合わせ、短く保つための材料である。

- **仕様**：製品の決まり。利用者は設定で変えられない。
- **推奨**：設定keyがあり、既定の値が推奨値であるもの。
- **不要なのに残っているもの**：製品の既定の解き方には要らないが、入力、code、文書に残っているもの。

調べ方：commit `a13ebdbe`のcodeと文書を読んだ。動かしてはいない。行数は概数である。

## 1. 仕様（設定で変えられない決まり）

| 項目 | 中身 | 書いてある所 |
|---|---|---|
| 解く対象 | 2〜9人のPreflopの木。Preflopの平均戦略を169 classで出す。3人以上のPostflopの戦略は出さない | [P2規範](../mw-preflop.jp.md) |
| Preflopの解き方 | DCFR。係数はalpha 1.5、beta 1.0、gamma 2.0で固定 | 今回、P2規範に足した |
| 2人でflopへ進む所 | 続きの戦略をPreflopと一緒に学習する（`two_way = "joint"`のみ） | P2規範、入力規範 |
| 4人以上でflopへ進む所 | 誰もそれ以上賭けないときの値（`four_plus = "checkdown"`のみ） | P2規範、入力規範 |
| turnとriverの境界 | 続きをたどる。入力keyは無い | 入力規範 |
| 3人の解き直しの木の上限 | 1手番8 action、1地点200,000 node。超えると計算前にerror | 入力規範 |
| 解く順 | `leaf_groups = "own"`では2回のpass。3人の表は最後のpassだけで作る | P2規範、入力規範 |
| 手のまとめ方の土台 | flopとturnの組は、配られたcardと重ならないcomboの中で数える。強さの表（EHS²）は各street 128 | P2規範 |
| 内部の標本の数 | 4人以上のshowdownは学習256（最小16）・評価2048、3人の順位表は4096。学習のboardは等間隔、評価のboardは無作為。乱数のseedは0 | 今回、P2規範に足した（一部は入力規範にもある） |
| 評価 | 収束の目安として、境界の値を固定したPreflopの逸脱利得とNashConvを出す。停止は`NashConv / 2 <= target`。精度の証拠ではない | P2規範 |
| 成果物 | `.mwsol` v7（Preflopだけ）、`.mwckpt` v9。v6の`.mwsol`は読める。v8以前のcheckpointは再開できない | P2規範 |
| memoryの`auto` | 物理RAMの80% | P2規範、入力規範 |

## 2. 推奨（設定keyがあり、既定が推奨値）

keyの意味と受け付ける値は、[入力規範](../nlh-input-v1.jp.md#p2multiway-preflop)の表に書いた（今回、表にまとめ直した）。

| keyの組 | 既定（推奨値） | 状態 |
|---|---|---|
| `solver.bunching` | `true` | 決定済み |
| `solver.stop` | `max_iterations = 6000`、`check_every = "auto"`（100）、`target`は無し | 決定済み |
| `solver.leaves`の手のまとめ方 | `buckets = 16`、`levels = 4`、`low_spr_levels = "2.5:2"`、`prior = 10.0`、`reach = "current"`、`flop_groups = "recommended"`、`hand = "draws,pairs"`、`opponent_levels = "flop,turn,river"`、`leaf_groups = "own"`、`first_pass_iterations = 1000` | 暫定の値を含む（方式の再設計計画のP2D11・P2D12・P2D14。配布計画の手順7で決める） |
| `solver.leaves`のboard数 | `boards = 32`、`eval_boards = 1024` | `boards`は32か64かが未決（配布計画の手順7） |
| `solver.values.three_way` | `"solve"` | 決定済み（P2D16）。製品の既定での精度と時間は未測定（手順E） |
| `solver.values.solve` | `flops = 128`、`training_deals = 2000000`、`value_deals = 4000`、`refresh_every = 100`、`refresh_until = 1000`、`seed = 0` | keyの形は暫定 |
| `[run]`、`[output]` | `threads = "auto"`、`memory = "auto"`、`checkpoint_interval = "15m"`、`probability_encoding = "u16"` | 決定済み |

## 3. 不要なのに残っているもの

### 3.1 製品の入力に残っているもの

| もの | 今の状態 | 案 |
|---|---|---|
| `solver.leaves.preset` | 受け付ける値は`"recommended"`だけ。値を検査するだけで、計算には使っていない | keyを消す |
| `solver.leaves.runout` | 既定は`"none"`。codeの説明は「実験用」。推奨設定では使わない | keyを消す |
| `solver.leaves.hand`の、既定でない値 | `made:N`、`potential:N`、`category`、`flop-draws`、`backdoor`、`gutshot`を受け付ける。どれも実験用で、文書に無かった | 製品の入力では`"none"`と`draws`・`pairs`の組合せだけにする |
| `solver.leaves.reach = "average"`、`prior`、`opponent_levels` | 実験で比べるために作ったkey。推奨値の外を製品で使う場面は、記録に無い | 配布計画の手順7（推奨設定を決める）で、残すkeyを決める |
| `two_way`、`four_plus` | 受け付ける値が1つだけ | 残す（中身を増やすときの入口。決定済み） |
| `first_pass_iterations` | `leaf_groups = "none"`では使わないのに、正の数かを検査する | そのまま（害は無い） |

### 3.2 旧方式

旧方式（External-Sampling MCCFR。`solver.kind = "range-vector"`と`"single-hand"`）は、明示すれば今も製品で動く。削除は決定済みで（配布計画の手順5）、条件は「全benchmarkで、同じ評価器で測った新方式のNashConvが旧方式以下」である。

この条件の今の状態：

- Postflopに判断の無い木（6人、20bb）では、2026-10-06に確かめてある。入力のゲーム（実際の配り）で測ったNashConvは、新方式の解が旧方式の解の約1/3〜1/5だった（[記録](../../experiments/p2-method-2026-10/trunk-solver/README.md)）。
- Postflopに判断のある木では、確かめていない。2つの方式は別のmodelを解くので、「同じ評価器」は新方式のmodelになる。新方式の解は、そのmodelに合わせて学習しているので、この比べは新方式に有利で、証拠として弱い（推測）。
- NashConvは、記録の中で「収束」の物差しに分けてあり、精度は測らない（[物差しの一覧](../../experiments/p2-method-2026-10/metrics.md)）。

この条件の読み方は、2026-12-17に決まった（利用者の決定。[判断の記録](../../experiments/p2-verify-2026-11/decisions.md#判断の記録)の判断「旧方式の削除の条件の読み替え」、配布計画のRP6）。条件は、Postflopに判断の無い木での比べで満たしたと読む。Postflopに判断のある木でのNashConvの比べは、行わない。新方式の精度は、配布計画の手順6（外部の解との比べ、実際の配りでの採点）で確かめる。削除そのものは、受け入れの後に行う。

| 残っているもの | 大きさ |
|---|---|
| 解く部品（`crates/mw-preflop/src/solver/`） | 約5,400行と、試験 約5,600行 |
| 旧方式だけが使う木、標本、実行の部品（`tree.rs`、`sampler.rs`、`run.rs`の一部、`session.rs`の一部） | 約4,000行（推測） |
| 入力key | `seed`、`opponent_exploration`、`batch_sweeps`、`[solver.abstraction]`、`[solver.discount]`、`[solver.pruning]`、`[solver.stop]`の6つ |
| 成果物の形式 | `.mwsol` v2〜v5の読み書き、`.mwckpt` v5〜v7 |
| CLIのflag | `resume`の`--max-sweeps`・`--evaluation-samples`・`--evaluation-cadence`、`inspect`と`evaluate`の`--samples`・`--br-traversals` |
| 例 | `examples/mw-preflop/`の6つのうち3つ（`tournament_icm.toml`、`selectors_checkdown.toml`、`3max_smoke.toml`）。CIの試しと、手引きの再開の例も旧方式を使う |
| 仕様書 | [P2規範](../mw-preflop.jp.md)の約220行（全体の約7割。第6節と第7節は、trunkにも当てはまる文を含む）、入力規範の約55行 |

仕様書を短くする効果は、ここが一番大きい。

### 3.3 製品から届かない実験用の部品

製品の入口（`trunk_run.rs`）からは選べず、実験用の道具（`crates/mw-preflop/examples/`）からだけ使える。

| もの | 場所 | 案 |
|---|---|---|
| QRE prior | `trunk/l1/qre.rs` | 消す（採らなかった実験） |
| flopを一部だけ使う学習、途中でboard数を変える学習 | `trunk/l1/cards.rs`、`trunk/l1/solve.rs` | 消す |
| 自分のreachで重みを付けるregret、学習と評価のleafの差し替え | `trunk/l1/pass.rs`、`trunk/l1/eval.rs` | 消す |
| 手のまとめ方の実験用の形（textureとrecall、`prior_fraction`、reachの`entry`・`reference`、2026-11-28より前の数え方、leafごとのflopの組の`alloc`とfile指定、古い低SPRの形） | `trunk/l1/refine.rs`、`trunk/l1/spec.rs` | 消す。ただし、過去の実験の再現は、当時のcommitでしかできなくなる |
| 戦略を固定して解く形 | `trunk/l1/solve.rs` | 消すかは要相談（外部の解のrangeを固定する確かめに使った） |
| 実際の配りでの採点 | `trunk/l0/real.rs`、`trunk/l1/real.rs` | 残す（配布計画の手順6で、採点のやり直しに使う） |
| Postflopに判断の無い木だけを解く形 | `trunk/l0/solve.rs` | 残す（小さい卓の厳密な確かめと試験に使う） |
| 3人の解き直しの確かめ用の設定（2つの値を混ぜる部品、flopを配り直す形、応手と搾取の診断） | `trunk/l0/three.rs` | 残す（modelの教師を作るときに要るかもしれない。推測） |
| 実験用の道具19本 | `crates/mw-preflop/examples/`、計 約6,800行 | どれも実験の記録から参照されている。製品の配布物には入らない。上の部品を消すときに、合わせて削る |

### 3.4 古い記述（今回直したもの）

| 所 | 古かった点 | 直し |
|---|---|---|
| [P2規範](../mw-preflop.jp.md)のtrunk方式の節 | 決まり、設定、経緯が、長い段落に混ざっていた | 決まり、設定、評価、成果物、資源に分けた。経緯（決定の日付と番号）は計画の文書に任せた |
| 同、旧方式の節 | 削除の予定が書かれていなかった | 削除の予定と、節ごとの適用範囲を足した |
| [入力規範](../nlh-input-v1.jp.md#p2multiway-preflop)の`[solver.leaves]` | `levels`、`prior`、`reach`、`hand`、`runout`、`opponent_levels`の意味と値が無かった | keyの表を足した。実験用の値には印を付けた |
| `docs/architecture.md` | trunkを「実験中、製品契約の外」と書いていた | 製品の既定の方式と書き直した |
| codeの説明（`trunk/mod.rs`、`trunk/l0/mod.rs`、`three.rs`、`fold_cards.rs`、`joint.rs`、`eval.rs`） | 製品の既定で使う部品に「Experimental」と書いていた | 外した |
| `solve --memory`のhelp | 「preflop auto: 6GiB」（旧方式の値） | 新方式は物理RAMの80%と書いた |

直していない古い記述：

- P2規範の第6節（checkpointと`.mwsol`）と第7節（照会と単位）は、旧方式の節の下にあるが、trunkの成果物にも当てはまる文と、旧方式だけの文が混ざっている。1文ずつcodeと照らす必要がある。旧方式を削除するときに、合わせて直すのが安い。
- 4人以上のshowdownの標本の数（256と16）が、codeの5か所に別々に書かれている。

## 4. 決めてもらうこと

| # | 問い | 案 |
|---|---|---|
| 1 | 第3.1節の入力key（`preset`、`runout`、`hand`の実験用の値）を、今、製品の入力から消すか | 消す。受け入れの前に消せば、受け入れで解く入力が、配布する形と同じになる。checkpointの版が1つ上がる（推測） |
| 2 | 第3.3節の実験用の部品を消すか | 「消す」とした行を、受け入れの後に消す。過去の実験の再現は当時のcommitで行う、と記録に書く |
| 3 | P2規範の第6節・第7節の書き直しを、今行うか | 旧方式の削除と一緒に行う |

答え（2026-12-17、利用者の決定）：3つとも、案のとおりにする。受け入れは行わないので、1は今行い、2と3は続けて行う。学習のboard数の既定（第2節の表）は、32のままと決まった（配布計画のRP9）。

## 5. 棚卸しで見つかった、足りないもの

nodeごと・classごとの値（EV）を出す計算が、製品に無い。

- 解のfile（`.mwsol`）にあるのは、Preflopの戦略、木、rootでの席ごとの値だけである。`export ev`は、値の欄を常に空で返す（`crates/cli/src/multiway_artifact.rs`）。`inspect --view ev`は、rootだけを受ける。
- nodeごとの値には、Postflopの平均戦略と3人の値の表が要る。これは学習の状態（checkpoint）にだけある。
- 計算そのものは、実験用の道具（`crates/mw-preflop/examples/node_ev_cards.rs`）にだけある。8人の決勝卓では、32 coreの計算機で4分〜1時間50分掛かった（[記録](../../experiments/p2-verify-2026-11/icm8-20261210/README.md)）。
- 配布計画の手順9（GUIで、nodeごとの戦略と値を見る）は、この値を前提にしている。

2026-12-17に、値を出す手順を配布計画に足した（手順7.5、RP7。利用者の決定）。solveの最後に計算して解のfileに保存し、省ける設定を付ける。
