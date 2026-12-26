# 1.0の設定の整理：残すkeyと外すkey

状態：採用（2026-12-26）。`solvers.nlh/v1`は1.xの間、keyを削除・改名しない（[配布計画](release-preflop.jp.md)のRP15）。そのため、1.0を出す前に、整理前の全keyを仕分けた。整理前の状態はtag `archive/pre-1.0-cleanup`にある。

keyの意味、型、既定値は[入力規範](../nlh-input-v1.jp.md)が正本である。この文書は、残した理由と外した理由だけを記録する。

## 分け方

利用者の決定（2026-12-26）：明らかに使わないものは消す。使う場面が少なくても使われる可能性があるものは、既定値を決めて残す。研究にしか使わないものは、製品の入力から外す。

| 分類 | 扱い |
|---|---|
| 残す | 製品の入力。省略すると既定値になる |
| 統一 | PostflopとPreflopで同じ意味のkeyを、同じ名前と型にそろえた |
| 研究用へ | 配布するbuildでは入力するとerror。`research` featureを付けてbuildした`solvers`だけが受け付ける |
| 削除 | どのbuildでも入力するとerror |

外したkeyは、配布するbuildでは固定値で動く。固定値は、どれも整理前の既定値である。既定値、解き方、解いた結果は変えていない。

保存済みのrun（`run.toml`、checkpoint、`.sol`、`.mwsol`に埋め込んだconfig）は、外したkeyを含んでいても読める。書かれている値で、再開、閲覧、再評価、relock、deriveを行う。新しく書くconfigには、固定値と違う場合だけ、外したkeyを書く。

## 両製品に共通のkey

| key | 分類 | 理由 |
|---|---|---|
| `schema` | 残す | 入力形式の版 |
| `[meta] name`、`description`、`derived_from.*` | 残す | runの名前と、Preflopの解から作ったspotの来歴 |
| `[table] players`、`stack`、`stacks`、`sb`、`ante`、`bb_ante`、`straddles`、`bb_chips`、`chip_rounding` | 残す | 卓の条件 |
| `[economics] kind`、`payouts`、`outside_field` | 残す | cashとtournament（ICM） |
| `[economics.rake] rate`、`cap` | 残す | 部屋ごとのrake |
| `[economics.rake] when`、`allocation`、`rounding`、`rounding_unit` | 残す | 使う場面は少ないが、部屋のrakeの規則に合わせるときに要る |
| `[spot] line`、`board` | 残す | 解く局面。Preflopでは空 |
| `[ranges] <席>` | 残す | 開始range |
| `[tree] script`、`source`、`params` | 残す | bet・raiseの選択肢 |
| `[run] threads`、`memory`、`max_time`、`checkpoint_interval` | 残す | 計算機に合わせる設定 |
| `[run] final_checkpoint` | 統一 | Postflopだけのkeyだった。Preflopでも同じ意味で受け付ける |
| `[solver.stop] target`、`max_iterations`、`check_every` | 残す | 停止の条件。整理前から、名前と型は両製品で同じ |

## Postflop

| key | 分類 | 固定値 | 理由 |
|---|---|---|---|
| `[solver] storage` | 残す | — | memoryに合わせて選ぶ。`auto`が既定 |
| `[output] solution_streets` | 残す | — | 解のfileの大きさを選ぶ |
| `[profile]`の`lock`、`incentive`、`frequency`、`freeze_upstream`の全key | 残す | — | nodelockと相手profile |
| `[solver] iso_merging` | 研究用へ | `true` | suitの対称性をまとめない計算は、まとめた計算の検算にだけ使う |
| `[solver] cfr_precision` | 研究用へ | `"f32"` | 古いbuildとbit単位で合わせる確認にだけ使う |
| `[solver.algorithm] schedule`、`alpha`、`beta`、`gamma`、`gamma0` | 研究用へ | `"dcfr"`、1.25、0.5、4.0 | 比較実験で既定を決めた。ほかの更新式と係数は、その比較と独立実装との差分試験に使う |
| `[solver.algorithm] pow4_reset` | 研究用へ | `storage = "i16"`のときだけ`true` | 保存形式ごとに決まる補助の設定 |
| `[solver.parallel] chance_depth`、`min_children` | 研究用へ | 2、12 | 並列化の粒度。結果の意味は変わらず、変えて速くなる場面の記録が無い |

## Preflop

| key | 分類 | 固定値 | 理由 |
|---|---|---|---|
| `[solver] bunching` = `true`、`false` | 残す | — | foldした席のcardを数えるか。速さとの引き換えで選ぶ |
| `[solver] bunching = "ordered"` | 研究用へ | — | 計算時間とmemoryが大きく増え、精度が上がる証拠が無い。GUIにも選択肢が無い |
| `[solver.leaves] buckets`、`levels`、`boards`、`eval_boards`、`first_pass_iterations` | 残す | — | 精度と、時間・memoryとの引き換え |
| `[solver.values] three_way` | 残す | — | 3人でflopへ進む先を解くか、賭けないとみなすか |
| `[output] action_ev` | 残す | — | actionごとのEVを省いて、時間とfileを小さくする |
| `[solver] kind` | 削除 | `"trunk"` | 受け付ける値が1つだけ |
| `[solver.values] two_way`、`four_plus` | 削除 | `"joint"`、`"checkdown"` | 受け付ける値が1つだけ |
| `[solver.leaves] low_spr_levels` | 研究用へ | `"2.5:2"` | 手のまとめ方の内部の設定 |
| `[solver.leaves] prior`、`reach`、`opponent_levels` | 研究用へ | 10.0、`"current"`、`"flop,turn,river"` | 手のまとめ方を比べる実験のために作った |
| `[solver.leaves] flop_groups`、`hand` | 研究用へ | `"recommended"`、`"draws,pairs"` | 同上 |
| `[solver.leaves] leaf_groups` | 研究用へ | `"own"` | 1 passで解く形は、比較と試験に使う |
| `[solver.values.solve] flops`、`training_deals`、`value_deals`、`refresh_every`、`refresh_until`、`seed` | 研究用へ | 128、2000000、4000、100、1000、0 | 3人の値の内部の標本数と更新の間隔 |
| `[output] probability_encoding` | 研究用へ | `"u16"` | `f32`は丸めの影響を調べるときにだけ使う |

`low_spr_levels`を固定したので、配布するbuildでは`levels`は2の倍数である必要がある。

## コマンドラインの変更

`config new --product`の値は、`p1`、`p2`から`postflop`、`preflop`に変えた。
