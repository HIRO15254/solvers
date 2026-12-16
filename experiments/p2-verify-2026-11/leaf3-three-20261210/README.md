# 3人以上のflopの直し：削った形で測る

配布計画の手順3（3人以上のflopの直し。期限は2026-12-24）の測定の記録である。測る形は、判断「3人以上のflopの直しで測る形」で決まった。形の理由と、測る前に決めた完了の基準は、[案](../../../docs/research/2026-12-10-p2-multiway-flop-fix.jp.md)にある。

- 状態：手元の準備が済んだ（12-10、$0）。cloudでの解き直しは、見積りを利用者に出して、承認を待っている。
- 製品の決まり（3人以上のflopを、誰もbetしない値で終える）は、変えていない。

## 測る形

- 3人でflopへ進む終わり方ごとに、小さい3人のPostflop（betはpotの50%の1種類、raiseなし、手は強さで16の組、flopは128枚）を、学習の途中で、そのときのrangeで解く。席と手ごとの値を表にして、誰もbetしない値の代わりに使う。100 iterationごとに解き直す。
- 表に値が無い手、4人以上でflopへ進む終わり方、手を配れない終わり方は、今の決まり（誰もbetしない値）のままである。
- 2つの値を混ぜる形は、入れない。
- 札の配り方の補正は、既定（on）のまま組み合わせる。表の値に掛ける「相手がそこへ来る重み」は、補正を入れたmodelの重みである。表の中の3人のPostflopは、補正なしのrangeで解く（foldした席の札は、表の中には入らない）。

12-16から、3人のPostflopの木（betとraiseの大きさ、回数、betのあるstreet）は、入力の`[tree] script`から作る（[下](#木をscriptで書く形12-16)）。上の「betはpotの50%の1種類、raiseなし」は、scriptに書く既定の木である。

## 作ったもの

実験用のmodeである（`--l1-leaf3-transfer three`、既定はoff）。今までの形（`b0`、`b`、`c`、`d`）の動きと、offのときの出力は、変えていない。

- `crates/mw-preflop/src/trunk/l0/transfer.rs`：形`three`。3人の表の値で置き換えるだけで、2人のleafの差は使わない。2人のleafの差のための計算（席ごとに、誰もbetしない値をもう1回出すこと）も省く。
- 補正と一緒に使えるようにした。今までの形は、補正と一緒には使えない（そのままである）。
- 学習の状態は、形`d`のものと混ざらないように、別の名前で見分ける。表は、形`d`と同じ場所（学習の状態と、profileの横のfile）に入る。

unit test（`crates/mw-preflop/src/trunk/l1/tests.rs`）：

| test | 確かめること |
|---|---|
| `leaf3_three_missing_values_match_checkdown_and_present_values_match_d` | 4人の終わり方と、表に値が無い手は、offとbit単位で同じである。補正なしでは、表に値がある手は形`d`と同じである |
| `leaf3_three_fold_cards_active_constant_payoff` | 補正ありで、表の値がどの手でも同じ定数のとき、残った3席の値は、modelがその終わり方に同じ定数を払うとして出す値と一致する（補正なしの重みとは違うことも確かめる） |
| `leaf3_three_fold_cards_prizes_constant_payoff` | 同じことを、賞金のある木で、残った3席と降りた席について確かめる |
| `leaf3_three_fold_cards_chip_solve_resumes`、`leaf3_three_fold_cards_icm_solve_resumes` | 補正ありの短いsolveが、表を作り直し、途中から再開しても、続けて解いた結果と一致する |

## 木をscriptで書く形（12-16）

判断「3人のflopの木をscriptで書く」による。実験用のmodeの中だけを変えた。製品の決まりと、modeがoffのときの動きは、変えていない。

- 3人の表の木は、2人でflopへ行くleafと同じく、`[tree] script`のflop・turn・riverのruleから作る。専用の作り（betは2種類まで、raiseはpot sizeを1回）は削除した。実験用の指定`--l1-leaf3-d-bet`、`--l1-leaf3-d-bet2`、`--l1-leaf3-d-raise`、`--l1-leaf3-d-streets`も削除した。
- scriptの条件に、変数`flop_players`を足した（[入力規範](../../../docs/nlh-input-v1.jp.md)の条件変数の表）。flopが配られたときにfoldしていなかった人数で、その後に誰かがfoldしても変わらない。Preflopでは0、HU Postflop solverでは常に2である。
- 今まで測った木と同じ意味の行は、次のとおりである。ほかのruleの後に書く。

  ```text
  flop, turn, river when flop_players == 3 { replace bet [50%] remove raise }
  ```

- この行が無い入力では、flop・turn・riverのruleが、そのまま3人のflopにも当たる。2人用のruleのままだと、3人の木が大きくなる。8人の決勝卓の木（local-only）には、この行は入っていない。同じ形で解き直すときは、足す。
- scriptで3人の手番が全部`checkdown`になる入力では、表を作らず、誰もbetしない値を使う。
- 4人以上でflopへ進む終わり方は、今までどおり、scriptを見ない。
- 資源を守る上限を2つ置いた：1つの手番の行動は8つまで。1つの終わり方の木は20万nodeまで。超えると、明示のerrorで止まる。
- 学習の状態の識別には、scriptが既に入っている。scriptを変えた入力は、前の状態から再開できない。

unit test：`flop_players`が、3人のflopで1人がfoldした後も3のままであること。scriptのbetとraiseが木に出ること。chipの総量が、どの道でも保たれること。1人がall-inの終わり方。上限のerror。全部`checkdown`のときに、表を作らないこと。

手元の確かめ（12-16、$0）：

- 6-max Tournament ICM Preflop Asymmetric General を、補正ありで2 iteration解いた（4 thread。表は小さい設定：学習2万回、評価100回、2 iterationごとに解き直す）。上の行を足した入力を新しい作りで解いた表は、行の無い入力を前の作りで解いた表と、byte単位で同じだった（3人の終わり方564か所、値285,948個）。profileも、byte単位で同じだった。
- 同じ木をmodeをoffで解いたprofileは、変更の前と後で、byte単位で同じだった。
- 表の解き直しの時間は、この設定で、1回 約50秒が約23〜25秒になった。木を先に作ってからたどるためである。
- 必須の検査（`cargo fmt --all --check`、`cargo clippy --workspace --all-targets -- -D warnings`、`cargo test --workspace`）と、画面の語彙の試験（`web`の`vocabulary.test.ts`）は通った。

## 手元の確かめ（12-10）

- 必須の検査（`cargo fmt --all --check`、`cargo clippy --workspace --all-targets -- -D warnings`、`cargo test --workspace`）は通った。
- 6人の決勝卓の木（6-max Tournament ICM Preflop Asymmetric General）を、補正ありで2 iteration解いた（4 thread。表は小さい設定：学習2万回、評価100回、2 iterationごとに解き直す）。終わりまで動いた。3人の終わり方564か所の表を作り、4人以上の449か所は今の決まりのままだった。memoryの最大は10.8 GiBだった。これは動くことの確かめで、解の良し悪しは読めない。
- 初めの2回は、学習の状態とflop以降の戦略も書き出す指定で、手元のPCのmemoryが足りずに止まった。書き出しを外すと、offも`three`も動いた。

## cloudでの測定の案（未承認）

基準は[案](../../../docs/research/2026-12-10-p2-multiway-flop-fix.jp.md)の第3節のとおりである。2段に分ける。

| 段 | 解くもの | 見る基準 | 見積り（推測） |
|---|---|---|---|
| 1 | 6人の決勝卓の木を`three`で解く（2回目のpassだけ。1,000 iteration。offは、段3の補正ありの解を使う）。cold callのある100bb cashの木を、offと`three`で解く（各1,000 iteration） | 1（戦略）、2（3人以上でflopに進む割合）、3（callの値）、7（資源） | 約$8〜9 |
| 2（段1で基準1〜3を満たしたときだけ） | 6人の決勝卓の木を、表のseedを替えて解く。cashの木の`three`を2,000 iterationまで続ける | 4（収束）、5（表の標本のゆれ） | 約$6 |

見積りの元：段3の補正ありの2回目のpassは1時間57分だった。学習の中で3人のflopを解く形の表の作り直しは、11回で約1.4時間だった。cashの木は、補正なしでoffが2時間26分、学習の中で3人のflopを解く形が4時間1分だった。補正ありの時間は、この木では測っていない。

## flopの値の出し方を選ぶ形（12-16）

判断「Postflopの値を境界で切る計画」の、flopの境界を切る手順と、片付けの手順による。動きは変えていない。製品の決まりも、まだ変えていない。

- flopへ進む終わり方の1つ1つに、値の出し方の札を付けた。札は3種類：2人の「一緒に学習する形」、3人の「小さい3人のPostflopを解き直す形」、「誰もbetしない値」。札は、木を作るときに、flopに残る人数ごとの選び方から決まる。今まで、人数や設定を所々で見て分けていた所は、札を見る。
- 3人の表を解き直す所、表の値をPreflopの学習の値に直す所、表を保存する所を、1か所にまとめた（`crates/mw-preflop/src/trunk/l0/values.rs`）。学習と、2つの評価が、同じものを使う。評価の側にあった写しは削除した。
- 表の中身を返す口を、人数を3人に決めない形にした：flopへ進む終わり方と、残る人それぞれのrangeを受け取り、人と手の組ごとの値を返す。今の中身は、小さい3人のPostflopの解き直しの1つだけである。
- 実験用の形`b0`、`b`、`c`、`d`を削除した。`--l1-leaf3-transfer`は、`off`と`three`だけを受ける。道具`leaf3_transfer_report`も削除した。これらの形を使った過去の記録を再現するときは、そのときのcommitを使う。
- 削除しなかったもの：3人のPostflopの解き方の中の、確かめ用の設定（`--l1-leaf3-d-own`など）。来ない手の値を直す部品が、modelの教師を作るときに要るかもしれないためである（推測）。計画の片付けの手順では削除するとしていた。製品の設定には出さない。
- 表の横に書き出すfile（`.leaf3.json`）は、`three`だけになった。削除した形の欄（`differences`、`means`）は無い。
- 学習の状態の識別が変わった。この変更の前に保存した状態からは、再開できない。

手元の確かめ（12-16、$0）：

- 6-max Tournament ICM Preflop Asymmetric General の木を小さくしたもの（flop・turn・riverのraiseを無くした。手元のmemoryが足りなかったため）を、2 iteration解いた（4 thread）。変更の前と後で、modeがoffのprofileは、byte単位で同じだった。削った形のprofileも、byte単位で同じだった。表（1,013か所のうち、3人の564か所）は、値がすべて同じだった。
- 必須の検査（`cargo fmt --all --check`、`cargo clippy --workspace --all-targets -- -D warnings`、`cargo test --workspace`）は通った。

## 製品へつなぐ（12-16）

判断「Postflopの値を境界で切る計画」の、製品へつなぐ手順による。製品の決まりが変わった（[方式の再設計計画](../../../docs/plans/p2-method-redesign.jp.md)の決定の表）。

- 入力に、2つの表を足した。名前は仮で、配布までは変えられる。

  ```toml
  [solver.values]
  two_way = "joint"        # 2人。今は "joint" だけ
  three_way = "solve"      # 3人。"solve"（既定）か "checkdown"
  four_plus = "checkdown"  # 4人以上。今は "checkdown" だけ

  [solver.values.solve]
  flops = 128
  training_deals = 2000000
  value_deals = 4000
  refresh_every = 100
  refresh_until = 1000
  seed = 0
  ```

- 3人の表を解くのは、2回目のpassだけである。1回目のpassは、誰もbetしない値を使う。今まで測った形（2回目のpassだけで表を使う）に合わせた。2回目のpassでは、iteration 1と、`refresh_every`の倍数のiterationで、`refresh_until`まで解き直す。その後は、表を固定する。
- 3人の木は、`[tree] script`の`flop_players == 3`に当たるruleで決まる。木が上限（1つの手番の行動は8つまで、1つの終わり方の木は20万nodeまで）を超える入力は、`validate`と`solve`が、解く前にerrorで止める。errorは、足す行の例を示す。templateと、同梱の例（3人以上でflop以降のruleがあるもの）には、その行を足した。
- 注意：flop以降のruleが2人用のままで、3人用の行が無い入力は、既定の設定では、このerrorで止まることがある。行を足すか、`three_way = "checkdown"`を指定する。
- 表の解き直しの間も、中断と時間の上限を、終わり方1つごとに見る。解き直しのたびに、iteration、解いた数、誰もbetしない値に戻した数、秒数を、進み具合の記録（`events.jsonl`）に出す。
- 学習の状態（`.mwckpt`）の版を、8から9に上げた。表と、解き直しの設定を保存する。版8は、errorで止めて、解き直しを案内する。再開は、保存した表から続ける。評価のやり直しは、保存した表を使い、解き直さない。
- 解（`.mwsol`）の版を、6から7に上げた。値の出し方の名前（flopの人数ごと、turn、river）を記録する。版6は、3人が`checkdown`の解として読む。値の出し方が違う解どうしの比べは、拒否する。
- 仕様（`docs/mw-preflop.jp.md`）、入力規範（`docs/nlh-input-v1.jp.md`）、CLI reference、手引き、変更履歴、template、画面の入力の語彙を、そろえた。NashConvは、境界の値を固定して、Preflopの逸脱を測るものと書いた。

手元の確かめ（12-16、$0）：

- 3人の小さい卓（stack 12bb、BB ante、1回目のpass 3 iteration、2回目のpass 4 iteration）を、変更の前の製品のCLIと、変更の後の製品のCLIで`three_way = "checkdown"`を指定して解いた。書き出した戦略とEV（全node）は、byte単位で同じだった。
- 同じ卓を、既定（`solve`。表は小さい設定）で解いた。3人の終わり方17か所の表を2回解き直し、最後まで動いた。保存した状態からの評価のやり直しも動いた。
- 必須の検査（`cargo fmt --all --check`、`cargo clippy --workspace --all-targets -- -D warnings`、`cargo test --workspace`）と、画面の語彙の試験は通った。
- 測っていないもの：製品の既定の設定での、精度と時間。受け入れの手順（製品のCLIで約16bbの卓を解く）で測る予定だったが、12-17に、利用者の判断で、受け入れは行わずに通過とみなした（判断「受け入れを、実験なしで通過とみなす」）。測っていないままである。memoryの見積り（`memory`の上限の検査）に、3人の解き直しの分は入れていない。

## streetの境界を切る（12-16）

判断「Postflopの値を境界で切る計画」の、streetの境界を切る手順による。製品の動きは変えていない。

- 2人の側（一緒に学習する形）の木に、streetが変わる所（flopからturn、turnからriver）ごとの、値の出し方の選び方を持たせた。既定は、今までどおり、続きをたどる。
- 5つのたどり方（学習と評価、foldした席の値、boardを知っている最善の応手、戦略の書き出し、実際の配りでの採点）は、後のstreetの最初の手番に入る所で、この選び方を見る。既定のときは、今までと同じ計算を、同じ順で行う。
- 確かめ用に、2つ目の中身を作った：境界から先は、誰もbetしない値。試験の中だけで使え、製品の入力や実験用の指定からは選べない。
- 値を返す口の約束（何に何を掛けた値か）を、codeの説明に書いた（`crates/mw-preflop/src/trunk/l1/pass.rs`の`StreetValues`）。手の組ごとに、続きの利得に、相手の手の組のreachを掛けて足した値である。自分のreachや、boardの確率は掛けない。
- 学習の状態の識別は、既定のときは変わらない。既定でない選び方は、識別に入る。

試験（unit test）：

- 2つ目の中身をflopからturnの境界に置いた木の値は、scriptでturnとriverを`checkdown`にした木の値と、bit単位で同じ（学習、評価、補助の最善の応手、foldした席の値）。boardを知っている最善の応手は、相対1e-12以内。turnからriverの境界でも同じ。
- 既定の選び方で数iteration解いた戦略の累積は、変更の前と同じ。
- 境界から先の戦略の場所は、学習の後も0のままである。

手元の確かめ（12-16、$0）：

- 6-max Tournament ICM Preflop Asymmetric General の木を小さくしたものを、削った形で2 iteration解いた。profileは、変更の前とbyte単位で同じだった。
- 時間：同じ木を、modeをoffで8 iteration解き、2〜8 iteration目の、2人の側の計算の時間を足した（4 thread。前、後、前、後の順に1回ずつ）。前は120.9秒と115.7秒、後は119.4秒と116.7秒。後の平均は、前の平均の99.8%で、先に決めた上限（102%）の中である。
- 必須の検査（`cargo fmt --all --check`、`cargo clippy --workspace --all-targets -- -D warnings`、`cargo test --workspace`）は通った。

残っていること：

- foldした席の値と、実際の配りでの採点は、値を返す口を通らず、確かめ用の中身の終わり方を直接見ている。modelをつなぐときは、口の返す値に、この2つを足す必要がある。boardを知っている最善の応手は、自分のreachを渡さない。
- 境界から先の戦略の場所は、今は確保したままである。境界の先を別の中身にする入力では、その分のmemoryが無駄になる。
- 上の時間の確かめで、別のことが分かった。実験用の道具でこの木を8 iteration解くと、同じ道具を2回動かしても、profileが同じにならない（2 iterationでは同じ）。今回の変更の前の道具でも、同じだった。原因は調べていない。byte単位の比べは、2 iterationで行った。製品のCLIでは、2回動かした結果は同じだった：3人の小さい卓（60 iteration）は、書き出した戦略がbyte単位で同じ。5人の小さい卓（18 iteration）は、1回目のpassのprofileがbyte単位で同じで、最後のNashConvの3つの値が全桁で同じ（戦略の書き出しは、時間がかかりすぎて比べていない）。

## fileと再現

- 手元の確かめの出力：`E:\solvers-data\p2-verify\leaf3-three\smoke\`（local-only）。
- 木：`E:\solvers-data\p2-verify\w\tree\tree.toml`（local-only）。flopの組は、段3の補正ありの解の1回目のpassのprofileから作った（`own:49:`）。
