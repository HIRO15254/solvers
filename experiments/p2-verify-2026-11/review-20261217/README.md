# 配布の前のreview：codeと、日本語の文章

2026-12-17に行った4つの変更を、利用者の許しを受けて、別の2つのmodelに見せた記録である。1つはcodeを、もう1つは日本語の文章を見た。4つの変更は、入力の整理、旧方式の削除、採らなかった実験用の部品の削除、[Preflopの各判断の値を、解のfileに入れる](../node-values-20261217/README.md)変更である。指摘は、同じ日に、手元のPCで直した（$0）。

- 状態：指摘を直し、必須の検査を通した。直さずに今の動きを文書に書いたものが2つ、足していない試験が5種類ある（[下](#直していないもの)）。
- code reviewで、不具合が1つ見つかった。賞金の値（ICM）のgameを、札の配り方の補正なしで、4人以上の卓で解き、3人でflopへ行く所を解き直すときに、foldした席の値の重みが違っていた。製品の既定（補正あり）は、当たらない。11月の記録の1つが当たる（[下](#foldした席の賞金の重み)）。
- 既定の設定の結果は、直す前と変わらない（製品の小さい解5つで、一致した）。

## reviewの形

| | code review | 日本語のreview |
|---|---|---|
| 見せたもの | 4つの変更の差分と、今の実装、試験、仕様、手順の記録 | 4つの変更で書き換えた文書（仕様、CLI reference、入力の規範、手引き、製品の説明、計画、この検証の記録） |
| やり方 | 読むだけである。試験もsolveも、動かしていない | 読むだけである |
| 指摘の数 | 直すべき点9（重さは、高が1、中が6、低が2）、文書とcodeの食い違い12、不要な残り3、試験の不足6 | 直したほうがよい所42、言葉の不ぞろい12、内容が怪しい所5 |

指摘は、1つずつcodeと記録に照らして確かめてから、直した。reviewの文面は、Gitには入れていない（場所は[下](#fileと再現)）。

## code reviewの指摘と扱い

| 指摘 | 重さ | 扱い |
|---|---|---|
| 賞金の値のgameで、札の配り方の補正を切ると、3人でflopへ行く所で、foldした席の値に、残った3席がそこへ来る重みが掛からない | 高 | 直した。[下](#foldした席の賞金の重み) |
| 開始rangeに無いclassの行が、均等な戦略で保存され、照会では、学習した行と同じ`visited`と出る | 中 | 直していない。今の動きを、仕様とCLI referenceに書いた |
| 最後のpassの初めの評価で時間の上限を使い切っても、1 iterationは進む | 中 | 直していない。今の動きを、仕様に書いた |
| 解のfileで、「行動ごとの値を保存したか」の印、値の行、最後の評価が食い違っていても、読み書きできた | 中 | 直した。書くときと読むときに断る |
| 解のfileに、同じ判断と同じclassの行を、2つ入れられた。照会によって、返る行が違った | 中 | 直した。書くときと読むときに断る |
| `validate`を通った設定が、solveの中で断られた（評価のboardの数が奇数のとき。`opponent_levels`のstreetが3つより少なく、`low_spr_levels`が既定のままのとき） | 中 | 直した。`validate`が、keyの名前を付けて断る。`opponent_levels`の`none`は、単独でだけ書ける |
| 大きい木で、行動ごとの値の保持と、全部のnodeの照会に要るmemoryが膨らむ | 中 | 一部を直した。前の評価の値は、次の評価の前に放す。memoryの見積りに、値の分を足した。照会の側（解の全部の行を読み込む。全部のnodeを出すときに、nodeごとに木をたどり直す）は、直していない |
| 評価し直さない`inspect`が、`--seed`を黙って受け付けた | 低 | 直した。`--eval-boards`と同じく断る（exit 2） |
| run directoryに古い版の解のfileがあると、学習の状態のfileが読めても、`evaluate`が失敗した | 低 | 直した。`evaluate`は、run directoryでは、学習の状態のfileだけを読む |
| 文書とcodeの食い違い（12件） | | どれも、文書かcodeを直した。codeを直したのは、もう一方のsolverのkeyを書いたときの案内である（HU Postflop solverの入力に`output.action_ev`などを書くと、Preflop solverのkeyだと案内する。逆も同じ） |
| 不要な残り（3件） | | 直した。solverがもう書かない止まり方の名前を、解のfileで受け付けない。消した上限の文を自作していた試験は、名前と中身を直した。使われていない出力の部品は、消した |
| 試験の不足（6件） | | 一部を足した（[下](#足した試験)） |

指摘のうち、reviewが「問題が無い」と確かめた所も5つ挙がっていた（行動ごとの値の集め方、解のfileへの入れ方、中止や再開のときの値の扱い、解のfileの版の検査、消したkeyの断り方）。

## foldした席の賞金の重み

### 中身

3人でflopへ行く終わり方では、残った3席の値を、小さい3人のPostflopを解いた表から取る。賞金の値のgameでは、foldした席にも値がある。残った席のchipの動きで、foldした席の賞金の見込みが変わるためである。表は、foldした席の値を、3席の手を配った標本の平均で持つ。札の配り方の補正なしのmodelは、この平均に、残った3席がそこへ来る重みを掛けずに足していた。補正ありのmodelは、掛けていた。

- 当たるのは、次の4つが全部そろうときである。
  - 賞金の値（ICM）のgameである。
  - 札の配り方の補正なしで解く（`[solver] bunching = false`）。
  - 3人でflopへ行く所を解き直す（`[solver.values] three_way = "solve"`。製品の既定）。
  - 4人以上の卓である。
- 製品の既定は、補正ありなので、当たらない。chip EV（cashと、chip EVのtournament）も、当たらない。
- 学習、最後の評価、解のfileに入れる行動ごとの値の3つに効いていた。
- 2026-11-23に、学習の中で3人のflopを解く形を初めて入れたときから、あった。
- 直した。補正なしでも、ほかの全席（残った3席を含む）がそこへ来る重みを掛ける。試験を2つ足した。表の値を、どの手でも同じ定数にしたとき、残った3席の値とfoldした席の値が、modelがその終わり方に同じ定数を払うとして出す値と一致することを見る。
- 学習の状態のfileの形は、変わらない。直す前に作ったrunは再開できるが、直す前の重みで学習した分が残る。当たる設定のrunは、再開せずに、設定から解き直す。

### 小さい卓での影響

4人の決勝卓（[`scripts/g4ip.toml`](scripts/g4ip.toml)）を、直す前のsolverと、直した後のsolverで解いて比べた（[`scripts/compare.py`](scripts/compare.py)）。賞金は50・30・20・0、stackは6〜14bb、補正なし、passは2つで、1つ目が20 iteration、2つ目が60 iterationである。値の単位は賞金で、賞金の合計は100である。

| 解 | 直す前のmodelで測ったNashConv | 直した後のmodelで測ったNashConv |
|---|---:|---:|
| 直す前のsolverの解 | 0.01769 | 0.01782 |
| 直した後のsolverの解 | 測っていない | 0.01516 |

- 直す前の解を2つのmodelで評価すると、席ごとの値の違いは、最大0.0005だった（COで、1.10906と1.10955）。
- 2つの解の戦略の違いは、平均で0.0106だった。違いは、判断ごとに、classごとの確率の差の絶対値の和の半分を取り、handがその判断へ来る割合で重みを付けて平均した量である。
- 1%以上のhandが来る判断は18個あり、その中では、classごとの違いが最大0.068、行動の頻度の違いが最大0.060だった。COの最初の判断の頻度は、foldが15.1%から15.5%、all-inが77.9%から78.3%になった。
- 比べる基準として、直した後のsolverで、3人の表の乱数のseedだけを変えて解いた（`[solver.values.solve]`に`seed = 1`を足した）。seedを変えた解との違いは、同じ測り方で、平均0.0124、classごとの最大0.057、頻度の最大0.048だった。NashConvは0.01507だった。

読み：この卓のこの短いsolveでは、直した影響は、3人の表のseedを変えた影響と同じくらいで、区別できない。値のずれは、賞金の合計の0.0005%以下である。6人の卓や、長いsolveでは、測っていない。

### 当たる記録と、当たらない記録

- 当たる：[学習の中で3人のflopを解く形](../leaf3-d-20261123/README.md)の、6-max Tournament ICM Preflop Asymmetric General の解き直し（11-23から11-27）。札の配り方の補正が、まだ無かった頃の、6人の卓である。その記録の結論は、この不具合が入ったsolverで出した。その卓での影響の大きさは、確かめていない。確かめるには、同じ卓を、補正なしで、直したsolverで解き直す。当時の実験用の形は消したので、今の製品の形（`three_way = "solve"`）で解くことになる。
- 当たらない：cashの記録の全部（chip EV）。[3人以上のflopの直し](../leaf3-three-20261210/README.md)と[8人の決勝卓](../icm8-20261210/README.md)（補正ありで解いた）。[flopのある決勝卓を、製品の既定の補正で解く](../icm-flop-20261210/README.md)（3人でflopへ行く所を、解き直していない）。[自前の3人の解](../leaf3-self3-20261122/README.md)（3人でflopへ行く所の表を、学習の中で使っていない）。

## 日本語のreviewの指摘と扱い

- 直したほうがよい所の42件は、どれも文書を直した。提案の文は、そのまま写さず、codeと記録に照らして確かめた中身で書いた。
- 1件だけ、提案と違う直し方をした。[Preflop solverの仕様](../../../docs/mw-preflop.jp.md)の、pairの注意点である。提案の文は、記録に無い中身（どの向きに外れるか）を足すものだった。この注意点の元になった測定は、記録の中に見つからなかったので、意味を足さずに、言い回しだけを直した。
- 内容が怪しいと挙がった5件は、どれも当たっていた。`CHANGELOG.md`に残っていた「行動ごとの値は保存しない」という古い文、計画に残っていた解のfileの古い版の番号、`action_ev`を変えても識別の値が同じだという文（設定の識別は変わる）、[値の記録](../node-values-20261217/README.md)の表の列の名前、製品の説明の「全部の席の値の和」の文である。
- 言葉の不ぞろいの12件のうち、仕様、CLI reference、入力の規範、手引きの中のものは、1つの呼び方にそろえた。[方式の再設計計画](../../../docs/plans/p2-method-redesign.jp.md)の「暫定方式」は、その文書が初めに決めた呼び方なので、そのままにして、今回足した文に「旧方式」との対応を書いた。
- [値の記録](../node-values-20261217/README.md)では、3つの意味で使っていた「係数」を分けた。実験用の道具の値のずれは「道具の倍率」と呼ぶ。表の「重みの合計の外れ」が何を測った数かも、書き足した。

## 足した試験

| 試験 | 確かめること |
|---|---|
| `leaf3_three_plain_active_constant_payoff`、`leaf3_three_plain_prizes_constant_payoff` | 補正なしで、表の値を同じ定数にしたとき、残った席の値と、foldした席の賞金の値が、その定数を払うmodelの値と一致する |
| `the_memory_estimate_counts_stored_action_values` | memoryの見積りが、行動ごとの値を入れる設定で、値の分だけ増える |
| `writer_rejects_inconsistent_action_ev_metadata`、`reader_rejects_action_ev_flag_without_stored_evaluation_at_open`、`reader_rejects_undeclared_action_ev_only_when_reading_its_page` | 解のfileで、値の印、値の行、最後の評価が食い違うものを、書くときと読むときに断る |
| `inconsistent_opponent_counts_are_rejected_by_writer_and_reader`、`public_state_actor_must_index_a_stack`、`u16_rows_require_the_exact_integer_denominator`、`removed_stop_statuses_are_rejected_by_writer_and_reader` | 同じ判断の行の重なり、卓に無い席の手番、合計が合わない確率の行、solverがもう書かない止まり方を断る |
| `evaluation_boards_must_be_positive_and_even`、`fewer_opponent_streets_require_disabling_low_spr_levels`、`opponent_levels_rejects_none_in_a_street_list`、`parse_streets_allows_none_only_by_itself` | `validate`が、solveで断られる設定を、先に断る |
| `cfr_precision_is_a_postflop_key`、`preflop_only_keys_get_the_other_product_error` | もう一方のsolverのkeyを書くと、そのsolverのkeyだと案内する |
| `inspect_evaluation_overrides_require_the_root_ev_view`、`evaluate_directory_uses_the_checkpoint_even_with_an_unreadable_solution`（`crates/cli`） | `inspect`が、評価し直さない照会で`--seed`と`--eval-boards`を断る。`evaluate`が、解のfileが読めないrun directoryでも、学習の状態のfileから評価する |
| `trunk_mwsol_browses_without_cache_with_stored_evaluation`、`trunk_mwsol_browses_without_evaluation_or_action_values`（`crates/cli`） | 試験用の解のfileを、最後の評価と値があるものと、どちらも無いものに分けた |

## 直していないもの

今の動きを文書に書いて、codeは変えなかったもの：

- 開始rangeに無いclassの行。均等な戦略、重み0、値なしで保存され、照会では`visited`と出る。学習した行と見分けるには、重みが0かどうかを見る。
- 時間の上限の数え方。最後のpassは、初めの評価が上限を越えても、1 iterationは進む。

足していない試験：

- 補正ありで、行動ごとに割る数が違う例を、終わり方を1つずつ数えて突き合わせる試験。今の試験は、補正なしの例と、補正ありのfoldの値を見ている。
- solveの側で、途中の評価の後の中止、最後の評価の途中の中止、時間切れ、iterationを増やさない再開の4つを通し、古い値が混ざらないことを見る試験。
- 前の版のsolverで作った学習の状態のfileを、小さいfileとして置いておき、今のsolverで再開する試験。製品の小さい解5つでは、前のsolverのrunを再開できることを、手で確かめた。
- 賞金の値のgameの、照会の試験（単位の表示、符号の違う複数のclass、手番でない席の空の欄、`browse`の数値）。
- 大きい木での、値の有無ごとのmemoryの最大と、照会の時間の測定。

この2種類は、Linearに課題として積んだ（題は「Preflop solver: 開始rangeに無いclassの表示と、大きい解の照会（reviewの残り）」）。[配布計画](../../../docs/plans/release-preflop.jp.md)の手順「製品のCLIの通し」で片付ける案である。

## 確かめ

- 既定の設定の結果は、直す前と一致した。製品の小さい解5つ（[値の記録](../node-values-20261217/README.md#製品の小さい解での確かめ)と同じ5つ）で、解の全部の行、評価の値、解のfileに入る識別の値が同じだった。直す前のsolverで作った5つのrunは、直した後のsolverで再開できた。
- 必須の検査は通った（formatの検査、lintの検査が2通り、試験）。試験の数は、下の表にある。

| 検査 | 結果 |
|---|---|
| 試験の全体 | 1,210個が通り、失敗は0（68の組。普段は動かさない試験が、ほかに47個ある）。reviewの前は1,191個だった |
| 実際に解く試験（普段は動かさないもの） | 12個が通り、失敗は0。そのうち1つ（学習の表のcacheを、2回のsolveで使い回す試験）は、約25分掛かる |

## fileと再現

- [`scripts/g4ip.toml`](scripts/g4ip.toml)：小さい卓の設定。
- [`scripts/compare.py`](scripts/compare.py)：`python compare.py SOLVERS 直す前のrun 直した後のrun`。2つの解の戦略の違いを出す。
- 直す前のsolverは、手元の履歴のcommit `f483f792`をbuildしたものである（pushした形は、履歴をまとめてあるので、このcommitは手元にだけある）。直す前の解を、直した後のmodelで測るには、直した後のsolverで`evaluate 直す前のrun`を呼ぶ。
- 解いた出力と、2つのreviewの文面は、手元の`E:\solvers-data\p2-verify\review-20261217\`にあり、Gitには入れていない。

## 2026-12-26：大きい解の照会（SOL-79）

手元にある現行形式（`.mwsol` v10）の中で大きい、8人のcashの解2つを使った。同じ木（77,106 node、うち判断34,574）で、それぞれ2,500・1,000 iteration。どちらも行動ごとの値を持たない。解き直しはせず、解に埋め込まれた設定を使った。

| 解（`E:\solvers-data\p2-verify\`以下） | byte | SHA-256 |
|---|---:|---|
| `cash8-a2500-mxs7b5xc\run\solution.mwsol` | 834,819,025 | `d6e0b570ea3f1e309f788406f5719c21d30e51886aa24f7c2fe899f1161ff7a1` |
| `cash8-a1000-mxrp58h3\run\solution.mwsol` | 834,577,328 | `b4c8c1fbc054252e1c0a548f9a11685a673423f76793c10817d58784c545454f` |

Windows 10.0.26300.10251 x64、Core i7-10700KF、RAM 32 GiB。rustc 1.97.0の`cargo build --release -p cli --bin solvers`で、変更前（`af79b1b5`、実行file SHA-256 `51613acaf11d4c2e734023188af24728d26fda987a8e06252d0d524be37d2c9d`）とこの照会変更入り（同じbaseと作業中の差分、`b0c83f673a9e1f6b21e5bc0a4ce2683ccecaa67a7f46112673763e3a5e8a2fdc`）を測った。各条件1回で、共有PCでの参考値である。子processを起動してから終了するまでの秒数と、10 msおきにWindowsの`GetProcessMemoryInfo`で読んだ`PeakWorkingSetSize`の最大（MiB）を記録した。標準出力は`NUL`で、整形・書出しの時間は含むが、出力fileのdisk書込みは含まない。

| iteration | 引数（`FILE`は上の解） | 変更前 秒 / MiB | 変更後 秒 / MiB |
|---:|---|---:|---:|
| 2,500 | `inspect FILE --view ev` | 1.633 / 48.08 | 1.294 / 37.59 |
| 2,500 | `export FILE ev --node root --format csv` | 1.195 / 37.57 | 1.303 / 37.65 |
| 2,500 | `export FILE ev --node all --format csv` | 23.850 / 7,618.36 | 19.698 / 1,473.25 |
| 1,000 | `inspect FILE --view ev` | 3.454 / 37.55 | 1.214 / 37.55 |
| 1,000 | `export FILE ev --node root --format csv` | 2.604 / 37.58 | 1.211 / 37.62 |
| 1,000 | `export FILE ev --node all --format csv` | 19.278 / 4,546.48（メモリ確保失敗） | 26.393 / 1,473.10 |

現行形式の単一nodeの照会は、変更前から対象と祖先の戦略行だけを読む。すべてのnodeを選ぶ経路でも、木全体は各nodeのたびには走査しない。判断nodeを木の順に選び、各nodeでは履歴indexを使い、前のnodeと共有する祖先の到達量を使い回す。一方、`export ev --node all`は全戦略行を読み、さらに出力用の46,744,048行をためていた。CSV・JSONとも、出力行は作った順に書く形に替えた。戦略行は引き続き全部読む。2,500 iterationの解では最大使用量が約81%減り、1,000 iterationの解でも最後まで書き出せた。利用者の端末やdiskへの出力時間は別である。

### 値を保存した解と、省いた解

同じ設定で値の有無だけを変えた大きい解は、[8人の決勝卓の記録](../node-values-20261217/README.md#8人の決勝卓での時間と大きさ)の旧形式（`.mwsol` v9）だった。現行readerでは読めないため、`a03cfc838cfbcde701280d68eaa005af2a7c8f55`を別の場所で同じrelease手順でbuildして測った（実行file SHA-256 `0a98f79a0afc162c28578e2bf6240c5aee38b74be3480becd0c2f4622f4511ca`）。旧readerはrootでも全戦略行を読み、全部のnodeを指定すると各nodeで戦略の全行を走査し直す。この比較はrootに絞った。上の現行形式の数字との直接比較はしない。

| 旧形式の解（`E:\solvers-data\p2-verify\node-values\final-table\`以下） | byte | SHA-256 | `inspect FILE --view ev` 秒 / MiB | `export FILE ev --node root --format csv` 秒 / MiB |
|---|---:|---|---:|---:|
| `run-on\solution.mwsol` | 175,301,152 | `31b2e9313d6628da293c87faec0aa36a2468dc4527d944d878ef1cc2b2df9afd` | 9.309 / 346.36 | 8.830 / 337.00 |
| `run-off\solution.mwsol` | 165,748,011 | `55284e42bee45e6e904b9af2535fd2830980a004784a71eca428fea074fa75a4` | 9.041 / 316.45 | 8.779 / 316.70 |

この旧形式の組では、値を保存すると最大使用量は20〜30 MiB増えた。時間差は各1回の測定では判断しない。現行形式については、大きい値あり・なしの組を新たに解いて比べてはいない。
