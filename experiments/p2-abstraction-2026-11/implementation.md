# 実装と測定

組の決め方、木、並列化、ICMの実装と測定をまとめる。入口は[README](README.md)、言葉の説明は[用語](glossary.md)。

## 実装の一覧

実装項目の状態と測定を示す。多人数preflopソルバー（Preflop solver）のpreflop部分をPreflopの部分、flop以降を近似する部分をflopの近似と呼ぶ。2人用の正確なソルバーはHU Postflop solver。組の決め方は、入口rangeを使う入口rangeの固定の組と、固定参照の各地点のrangeを使う固定の組がある。[用語](glossary.md)を参照する。

次の表は項目の規模、状態、測定結果を示す。時間・記憶・誤差は小さいほど良い。

| 項目 | 内容 | 規模 | 状態と測定 | 根拠 |
|---|---|---|---|---|
| 固定の組の実装 | 入口rangeの固定の組と固定の組で学習・診断・評価に同じ組を使う。全体の解では入口rangeを固定参照から取る | 中 | 済み。thread数に依らないことと、一様な参照で今の作りと一致することをテスト。[その記録の13本目のline](results/phase1a/phase1a.sh)の200 iterationの簡易確認で3方式とも学習・診断が通った | `abs2/l1-reach`、`ab009cf7`、`--l1-relative-reach`の`entry`・`reference` |
| 入れ子のflopの群 | leafごとのflopの群を階層的に作り、群数 = 25・49・98・196…を入れ子にする | 中 | 済み、作業branchへ統合。群数 = 25は従来の層別k-medoidsで作り、2分割で群内の距離が最も減る群を順に分ける。群数 ≥ 25では群数が1増えた場合は元の群を細かくしたもの。従来との差は群数 = 49で+2.4〜3.4%、98で+3.0〜6.2%、196で+3.1〜5.1%、392で−0.7〜+1.1%（3 leaf）。距離は小さいほど良い。181 leaf・群数 = 196の作成は約3秒 | `6150bbb2` |
| 条件に依らないlineの選択と評価 | 条件に依らないline選択、flop抽出、HU Postflop solver設定、ICMのpot換算% | 中 | 済み、テスト17件。基準条件100bb cashの卓で36本を選択できた。potの種類ごとに到達確率 × potの上位を選び、raiserのposition内外とSPR両端を含める。到達確率が小さすぎるlineは除き、limpのpotも含める。HU Postflop solverには席別stack・ante・tournamentを設定する | `bench/` |
| trunkのICM実装 | trunkのICM | 大 | 作業branchへ統合。6人の決勝卓（自前の条件）の1 iterationはchip EVの1.59倍。修正前の2.45〜2.93倍から改善したが、目標1.5倍にはわずかに届かない | `febc7af3`、`aa9429c8`。詳しくは[ICM](#icm) |
| 組番号の拡張 | 組番号をu32にする | 小 | 済み。今の作りの診断結果は変更前後でbitまで同じ | `abs2/l1-reach`、`9df62838` |
| 計算資源の使用と並列化 | 1回の解で手元16 thread・cloud 32 vCPUを使い切り、余分な記憶も減らす | 中〜大 | 一部済み。flopの近似集計をslotごとに並列化し、結果はthread数に依らず同一。詳しい測定は表の後に記す | `fb24a11f` |
| 条件の木の生成 | stack・経済・sizeの仕様から100bb cashの卓から全員200bbのcashの卓までの木を同じ作り方で生成する | 中 | 済み。各地点でpotを合わせる規則は使わず、position・攻撃回数・SPRなどの一般条件を使う。GTO Wizardの木から規則を作り、8つともPreflop solverとして検証した。effective stackとSPRだけでは覆う関係やICMのstack全体を表せない。深いstackのjamでない5betは記憶上限のため省き、tournamentのopenへのcallはblindだけに許した | `bench/build_tree.py`、`conditions/`、`bench/parse_gtow_trees.py`。値は`sizing/`、木は`trees/` |
| 製品の切替 | 製品の切替（製品経路の切替、利用者の前提判断「ICMと製品の範囲」）。Preflop solverのCLIと成果物をtrunkで解く経路にし、HU Postflop solverと揃える | 大 | 作業branchへ統合。run directory、manifest、停止目標と単位、checkpoint・再開、inspect・export・compareと、規範・CLI reference・user guide・architectureを揃える。fmt・clippy・workspace test・Postflopだけの配布の検証が通った。残りは参照の解の実測に合わせた記憶見積り | `5dc55fed`、daemon testの代役修正と検証は`7d6c1d1b`、`solvers`、`cargo test --workspace` |
| leafへの群の配分 | 参照の解のlineの確率 × flopのpotに比例してleafへ群を配る | 小 | 済み。既定の下限9・上限392。群の総数は均等配分と同じでも、stackが不揃いのchip EVの卓の平均49群ではslotが1.75倍、2.63億対1.50億。確率 × potの大きいleafほど後ろの木も大きいため。中央値15.5群、88 leaf中33が下限9、2が上限392。資源の段を作る作業では群数ではなくslotで比較する。同じslotになるのは平均28群前後と見込み、確認してから使う | `fde692fa`、`--l1-leaf-flop-groups alloc:MEAN[:MIN:MAX]:PROFILE`、`alloc:49`、`own:MEAN`、`own:49`、`alloc:28` |
| 学習の作業領域の再利用 | 学習時の大きな作業領域の取り直しを解消する | 小〜中 | 済み。全員50bbのcashの卓の参照の1回目、32 thread・2,000 iterationで軽いpage faultが39.6億回、1 iteration約8 GBの新しいpage。system時間はuser時間の4.4%。flopの近似の塊ごとの更新配列が別workerで解放され、再利用されなかった。共有して上限を4 × thread + 2にした。手元のstackが不揃いのchip EVの卓は共有機のため時間が粗い。8 threadで518 → 455秒（−12%）、kernel時間−31%、記憶の山+3.8%。16 threadで284 → 189秒、記憶の山−1.4%。無制限の再利用はpage faultが97%減る一方、記憶の山が+32%なので採らない。1・8・16 threadで結果はbitまで同じ | `7c11bc41`、`1a02817d` |

計算資源の使用と並列化の測定は空いた16 core・32 vCPUの機械で、全体の解を5 iteration動かしたもの。次の表は時間と速度を示す。時間は小さく、速度比は大きいほど良い。

| thread | 時間 | 比較 | 根拠 |
|---:|---:|---|---|
| 8 | 127.9秒 | 基準 | `c6i.8xlarge`、`examples/bench/6max_20bb.toml` |
| 16 | 67.3秒 | 8 threadの1.9倍 | 同上 |
| 32 | 54.4秒 | 16 threadのさらに1.24倍。物理coreは16で残りはhyper-threadingによる | 同上 |

32 threadでは平均約28 vCPUを使った。ただし木の6,131終端のうち1,503が4人以上で終わり、その終端の評価を既定の1終端2048 sampleで毎iteration行った。時間の約8割はその評価だった。製品の既定と参照の解では標本を最大256、到達確率に応じ最小16にする。4人以上の終端が97のstackが不揃いのchip EVの卓の木ではその評価は1 iterationの約2%で、大半はflopの近似のPostflop。flopの近似が主の場合の使用率は参照の解の計算時間 ÷ 経過時間で確かめる（判断「参照の解のcloud作成」）。上記の木では変更前後に差がなかった。flopの近似が小さいためである。固定lineの手元の学習は23.2 → 17.7秒。多人数の終端の評価の内部と細かい塊の並列化は遅くなり採らなかった。

次の表は条件の木の生成の木の大きさを示す。最後の列は今の暫定方式の見積りで、小さいほど必要な記憶が少ない。flopの近似を含む新しい全体の解の記憶ではない。新方式はflopの近似の組数で決まり、100bb cashの卓の推奨の組では約16 GiB。条件ごとは参照の解で測る。

| 条件 | 判断のnode | 2人のflopのleaf | 3人以上のflopのleaf | all-inの終端 | 暫定方式の見積り |
|---|---:|---:|---:|---:|---:|
| 100bb cashの卓 | 815,881 | 115 | 70 | 689 | 1.93 GB |
| 全員50bbのcashの卓 | 238,144 | 115 | 70 | 687 | 0.55 GB |
| stackが不揃いのcashの卓 | 566,341 | 115 | 170 | 1,086 | 1.39 GB |
| 全員25bbのchip EVの卓 | 147,489 | 142 | 150 | 1,032 | 0.35 GB |
| stackが不揃いのchip EVの卓 | 86,319 | 88 | 134 | 764 | 0.21 GB |
| 6人の決勝卓（自前の条件） | 128,862 | 94 | 142 | 844 | 0.32 GB |
| 全員25bbのICMの卓 | 224,658 | 141 | 150 | 1,031 | 0.54 GB |
| 全員200bbのcashの卓 | 1,624,282 | 115 | 70 | 687 | 3.87 GB |

旧項目「leafの記憶の確保」は学習するleafの分だけ記憶を確保する項目だった。既にそうなっていたため外した（背景「計算資源の使用不足」）。

測定の道具の注意：資源の段を作る作業と条件を替える作業で`--ehs2-cache`に渡したファイル`v2-f32-t32-r32.postcard`は、名前と違い、中身は128区分の表である。`runs/abs2/after-k1.sh`が、stackが不揃いのchip EVの卓の128区分の表を両方の名前で置いたためである。100bb cashの卓から6人の決勝卓（自前の条件）までの木は既定の128区分を使い、読み込み時に区分数が検査されるので、どの条件の測定も128区分の表で正しく行われている。誤っているのは名前だけである。

## ICM

ICMはchipを賞金の期待値に直す方式。実装項目trunkのICM実装と前提判断「ICMと製品の範囲」の範囲は、trunkのPreflopの部分・flopの近似で非対称stack、side pot、降りた席と卓外のfieldを含むtournament ICMを正しく解くこと。

chip EVだけを許す検査を外す。判断「ICMで降りた席とbunching」による近似では降りた席の値をその席の手札で条件付けず、終端ごとに1回求める。Preflopの部分は終端のorderingで重み付け、flopの近似は学習した平均戦略でsubtreeの終端を集計する。4人以上の終端もICMの効用で計算する。単位はprizeで、chip EVの結果は変えない。

次の表は近似誤差と速度を示す。誤差と所要時間は小さいほど良い。

| 測定 | 結果 | 根拠 |
|---|---|---|
| 近似の誤差 | 6max・ICM・1 iterationで厳密計算と比較。各席のroot値の差は賞金総額の最大0.023%・平均0.006%。NashConvの差は0.019%。元の手札で条件付ける計算は1 iteration約1時間 | `febc7af3` |
| 速度 | 6人の決勝卓（自前の条件）の木、手元8 thread、2 iteration目を同じ時間帯に交互に測定。近似だけではchip EVの2.45〜2.93倍。降りた席同士で終端集計を共有し、手番の人の戦略が変わるまで再利用して1.59倍。chip 3.57秒、ICM 5.68秒、結果差1e-16。目標1.5倍にはわずかに届かない | `febc7af3`、`aa9429c8` |

検算は、2人のICMとchip EVが同じ戦略になること、3人のjam/foldと独立した厳密計算の比較、flopの近似の降りた席の値と総当たりの比較、非対称stackのside pot、6人の決勝卓（自前の条件）の小さな木を解き切ること。HU Postflop solverをflopの近似の正解に使う。

文書は計画書とarchitectureを揃える。計画書の「flopの近似はchip EVだけ」とICMに関する記述の食い違いも対象。製品経路の切替は製品の切替で行う。根拠は`docs/plans/p2-method-redesign.jp.md`。
