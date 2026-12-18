# 始める前の背景

組の決め方を見直すきっかけになった結果をまとめる。入口は[README](README.md)。言葉の説明は[用語](glossary.md)を参照する。

## 始める前に分かっていたこと

今の組は学習を増やすと崩れる。一方、カードだけで決める組は精度が足りない。条件を変えた測定も不足していたため、決め方と測り方を見直す。

次の表は、分かったことと根拠を示す。誤差や費用は小さいほど良い。

| 名前 | 分かったこと | 根拠 |
|---|---|---|
| 製品の組の標本による崩れ | 今の推奨の組（olh）は、学習中の戦略に合わせて地点・board・passごとに決め直す。学習を増やすと崩れる。[旧記録の13番のline](../p2-method-2026-10/gtow-fixed/results/abs-level/fine/eval-fine.md)を1 flopずつ学習した誤差は、1回に1 boardで7.12、32 boardで12.07 % pot。群ごとに8,000〜16,000 boardを超えると崩れる。今の推奨は群あたり平均約1,300 boardで止まる。 | `gtow-fixed/notes/30-abs-level.md` §10・§11、[細かい測定](../p2-method-2026-10/gtow-fixed/results/abs-level/fine/eval-fine.md)、`trunk/l1/pass.rs`の`relative_leaf_buckets` |
| 手札だけの組の標本による改善 | カードだけで組を決めると、標本を増やすにつれて良くなり、ほぼ止まる。1・32・128 boardの誤差は7.00 → 5.68 → 5.71。 | 製品の組の標本による崩れと同じ |
| 組と標本の細かさ | 標本を増やさず組だけ細かくしても良くならない。32 boardでは128 × 8が6.89、16 × 4が5.68。組を増やすなら標本も必要と考えられる。 | 製品の組の標本による崩れと同じ |
| 相手のrangeを使うlevelの効果 | 相手のrangeに対する勝率でlevelを決めると、36本の手のまとめ方の誤差（組の誤差）は2.67 → 2.02（ola）、level 4とSPRの規則を使うolhでは1.56 % potに下がる。最終の物差しKPIも3.77 → 1.92 % potに下がる。ただし製品の組の標本による崩れのcall側の崩れはこのlevelから来る。 | `notes/30` §4・§11 |
| 標本を4倍にしたときの結果 | 標本を4倍の128 boardにすると、15本の平均は手のまとめ方の誤差が−0.15 ± 0.10、KPIが−0.27 ± 0.12 % potと改善する。差はいずれもばらつきの2倍を超えない。一方、4betの[旧記録の15番のline](../p2-method-2026-10/gtow-fixed/results/abs-level/eval-samples.md)は2.76 → 5.33と悪化する。製品の組の標本による崩れの始まりかもしれない。 | [標本の測定](../p2-method-2026-10/gtow-fixed/results/abs-level/eval-samples.md) |
| 条件依存の規則 | 規則は条件に依存する。SPR 2.5でlevel数を替え、帯ごとの最良の順位 × levelも違う。高SPRでは8 × 4でも同等、低SPRでは16 × 2で、priorは10。すべて100bbの1つの木で決めた。 | `notes/30` §6・§7 |
| 条件を替えた測定の不足 | stackや賞金の期待値に直す方式（ICM）を替えた組の測定はない。組は100bbだけで選び、HU Cash Preflop Symmetric 20bb Benchと6-max Cash Preflop Symmetric 20bb Benchは収束の確認だけに使った。 | `notes/30` |
| 残る誤差の傾向 | 残る誤差には席の偏りと、rangeに少ししか入らない手を低く見る傾きがある。flopの群とturn・riverのカード間で戦略を共有する影響もある。 | `notes/30` §3・§4、`notes/26-sc-strategy.md` |
| 以前の物差しの違い | 物差しはGTO Wizardとの損失、`m-class`（bb）、`m-kpi`（bb）、% pot、flopごとの誤差と変わった。rangeの出所もGTO Wizard・別の参照戦略・`r16g49q`と変わった。本数も36・15・23本、8 flopと変わり、表どうしで比べられない値が多い。 | [物差し](../p2-method-2026-10/metrics.md) |
| 組番号の上限 | 組番号は各streetでu16の65,535まで。16 × 4・49群・turnの`draws,pairs`にturn・riverの4分割や196群を足すと上限を超える。 | `trunk/l1/solve.rs`のbucket数の検査 |
| 以前のcloud費用 | AWS Spotの実績では、36本の再学習と診断は1案$0.55〜1.05、1台で約3時間。2人用の正解は1 sizeが一式$1.5〜1.6、複数sizeが$4.5。SRPの複数sizeは1 flopに34〜58 GB必要で未測定。2000回学習の全体の解は$0.5〜0.8、2回に分けると+$0.8。 | `gtow-fixed/results/replan/cost.txt`、`notes/30` §5・§8 |
| 手札だけの組の不足 | 手札だけの組の確かめでは、カードだけの組は全flopの学習でも不足した。[旧記録の13番のline](results/phase1a/eval.md)の32 → 128 boardの手のまとめ方の誤差は4.11 → 4.06 % potで、olhは2.03。薄いrangeの傾きはreach 0で−7.58対−3.51、position外のraiserの偏りは−2.16対−0.17。rangeに合わせる部分が精度を担う。 | `results/phase1a/eval.md` |
| 計算資源の使用不足 | 1回の解は計算資源を使い切っていない。[旧記録の13番のline](results/phase1a/eval.md)・128 boardは12 threadで平均4.8 core、4 threadの4本並行では1本約2.1 core。cloudの32 vCPUでも1本6.6〜9.1 core。boardを8枚ずつ並列にするため32 boardでは単位が4つ。1本の専用記憶は約2 GB。 | 2026-11-06の手元の測定、`abs-level/aws-sb-*/step-*.log`、`pass.rs`の`CHUNK` |
| 外部資料の取得範囲 | GTO Wizardから取得済みなのは100bbの6max cash（NL50、rake 5%・cap 4bb）だけ。他の深さ・tournament・ICMはない。以前は利用者がログインしたタブから内部の通信口を呼び、1日約1,275 requestの上限を利用者と共有した。古い手順書は手での閲覧だけを認めた。50bbの木は古い書式で、100bb固有のpot・額の規則を含むため使えない。 | `b4s-8h/README.md`、`gtow-fixed/notes/29-gtow-preflop-vs-flop.md`、`experiments/hu-postflop-reference/procedure-2026-07.md` §0・§3、`fixtures-2026-10/tools/acquire.js` |
| trunkのICM対応の不足 | ICMは共通入力・HU Postflop solver・Preflop solverの暫定方式で使えるが、実験用のtrunkだけが拒否する。trunkはまだ製品の契約の外。降りた席の値、4人以上の終端、chip EV前提の検査を直す必要がある。flopの近似の2人の学習方法は変えず、終端の値を替えればよい。HU Postflop solverは降りた席のstackを固定して正解を作れるが、その席の値は出せない。 | `holdem.rs:270`の`require_l0_chip_ev`、`trunk/l0/{tree,leaves,real}.rs`、`trunk/l1/{tree,eval}.rs`、`docs/hu-postflop.jp.md`。降りた席はPreflopの部分の`payoffs[0][p]`、flopの近似はPreflopの部分の行を流用 |
| 非対称stackの実験不足 | 席ごとに異なるstackは入力・trunk・HU Postflop solverで扱える。side potも含むが、非対称stackでの実験とflopの近似のテストはない。 | `docs/nlh-input-v1.jp.md` §5、`trunk/l0/tests.rs` |
