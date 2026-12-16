# 3人のflopを学習の中で解く方策：再開

3人のflopを学習の中で解く方策（[計画](../plan.md#方策)）である。[学習の中で3人のflopを解く形](../leaf3-d-20261123/README.md)は、3人でflopへ行くleafを学習の中で解くと、戦略は外部の解に近づくが、値が低く出ることを示して閉じた（判断「学習の中で3人のflopを解く形の閉じ方」）。残った候補は、範囲の外の手の値の出し方と、収束の遅さだった。ここでは、その2つを、まず手元で1本のleafごとに測る。

- 決めたこと：判断「次に進める方策」（測る道具をそろえる方策のcloudの部分が終わったら3人のflopを学習の中で解く方策を進める）。[判断の記録](../decisions.md#判断の記録)にある。
- 製品の動きは変えない。3人以上のflopをcheckdownで終える決まりはそのままである。足すのは、実験用の道具（`three_leaf`のexampleと、既定がoffの学習の中で3人のflopを解く形）の診断だけである。
- 手元の段はcloudを使わない。cloudの段は判断「物差しの整理の後の手」で上限$5まで承認された。

## 言葉

| 言葉 | 意味 |
|---|---|
| 3人の道具 | 3人のflop以降を粗く解く実験用の道具（`crates/mw-preflop/src/trunk/l0/three.rs`）。betは1 size（potの50%）、raiseなし、streetごとに手を16の組に分ける。128枚のflopを使う |
| 共有の戦略 | 3人の道具が学ぶ戦略。同じ組に入った手は、どのclassの手でも同じ打ち方をする |
| classの値 | ある席が、あるclass（AKsなど）の手を持ってそのleafに来たときの値。学習の中で3人のflopを解く形は、これを表にしてPreflopの学習に使う |
| 範囲の中・外 | その席が、そのclassの手でこのleafまで来る確率（解の中の頻度）が、50%以上なら中、1%未満なら外、その間は境とする |
| 自分だけの応じ方 | ある席だけが、相手2人の共有の戦略に対して、打ち方を得なほうへ変えたもの。classごと（そのclassの手を持つときだけ）と、席ごと（組の単位で、range全体）の2通りを作る |
| check・foldの値 | ある席が、flop以降は全部checkし、betにはfoldしたときの値。誰でも取れる打ち方なので、classの値の下の目安になる |
| 得 | 自分だけの応じ方の値 − 共有の戦略の値。作るのに使わなかった配りで測る |

## 何を確かめるか

学習の中で3人のflopを解く形の終わりの見立ては、次の2つだった。

- 範囲の外の手は、範囲の中の手だけで学んだ共有の戦略をそのまま使うので、自分には損な打ち方をする。その結果、classの値が低く出る。
- 学習の中で3人のflopを解く形のNashConvはoffの1.5〜2倍で、収束が遅い。

1本のleafを取り出して、次の5つを測る。

| 番号 | 確かめること | 測り方 |
|---|---|---|
| 1 | 見直しで確かめた指摘（配れないclassがあると、その席の残りのclassも飛ばす）の直しと、過去の結果への影響 | 直して、回帰testを足す。保存してある学習の中で3人のflopを解く形の表（100bb cashの卓、6-max Cash Preflop Symmetric 100bb General、6-max Tournament ICM Preflop Asymmetric General）で、classだけが値を持たない所を数える |
| 2 | flopの重み | 学習は128枚のflopを同じ回数ずつ使う。実際には、rangeの手とぶつかりやすいflop（高い札の多いflop）は出にくい。flopごとに、配った手がぶつからずに通った割合を出す |
| 3 | 範囲の外の手の値 | classごとに、共有の戦略の値、classごとの自分だけの応じ方の得、check・foldの値を出す |
| 4 | 組の粗さ | flopを1枚に固定し、betをflopだけにした小さなgameを、16の組と、手を1つずつ分けた組（1,176組。まとめない）で直接解いて、classの値を比べる |
| 5 | leafの収束 | 席ごとの自分だけの応じ方の得を、学習200万回（既定）と1,000万回で出す |

### 自分だけの応じ方の作り方

共有の戦略から始めて、少しずつ良くする。

- 配りを決まった回数だけ行う（1巡）。応じる席は、自分の判断点ごとに全部のactionを試し、今の打ち方の値との差を記録する。相手2人は、共有の戦略でactionを引く。
- 1巡が終わったら、差の平均が正で、SEの2倍以上あり、8回以上通った判断点だけ、そのactionに切り替える。これを4巡くり返す。
- 得は、作るのに使わなかった配りで測る。切り替えを確かな所に限っているので、得は「その席が実際に取れる量」の下限である。最善応答そのものではない。
- 判断点は、3人の道具と同じ組の単位である。classごとの応じ方は、そのclassの手を持つ配りだけで作るので、同じ組でもほかのclassとは別の打ち方になる。

### 測るleaf

解の中で3人のflopに届く確率が大きい順に並べ（`three_leaf --list`。席を独立とした近似）、順位で選ぶ。順位は、結果を見る前に決めた。

| 木 | 解 | 選ぶ順位 | 中身 |
|---|---|---|---|
| 6-max Cash Preflop Symmetric 20bb Bench（公開の木） | 測る道具をそろえる方策の解（mode off、1000 iteration） | 1、4、5、7、11 | 1と4はopenにSBとBBがcall、5と7は後ろの席のcold callを含む、11は3-betのpot |
| 6-max Cash Preflop Symmetric 100bb General（6人、100bb、rakeあり。木はlocal-only） | 学習の中で3人のflopを解く形の`g-d`の解 | 1、2、7、9、19 | 1はopenにSBとBBがcall、2はBTNのcold callとBB、7と9は3-bet以上のpot、19は後ろの2人のcall |
| 6-max Tournament ICM Preflop Asymmetric General（6人、ICM。木はlocal-only） | 学習の中で3人のflopを解く形の`self3-d2`の解 | 1、4、7、12 | 1と4はcold callとBB、7と12はSBのcallを含む |

- 設定は、学習の中で3人のflopを解く形をcloudで回したときと同じにする：128 flop、16の組、betはpotの50%、学習200万回、classと席ごとの評価4,000回。
- 自分だけの応じ方：classごとは1巡2,000回、席ごとは1巡40万回。
- 確かめ4のflopは、`AsKd7h`、`9h8h4c`、`QsQd5c`、`7c4d2s`の4枚にする。leafは、3つの木の順位1のleafにする。16の組は200万回、1,176組は2,000万回で解く。

## 先に決めた読み方

この節は、まとめて測る前に書いた。ただし道具を作る途中で、6-max Cash Preflop Symmetric 20bb Benchの順位1のleafを小さい設定（評価1,000回）で2回動かしており、その出力は見ている。1回目は、自分だけの応じ方を別の方法（regret matchingを0から学ぶ）で作り、得が負に出た（学習が足りず、共有の戦略より悪い）。そこで上の作り方に替えた。2回目では、席ごとの得は0.1 bbより小さく、classごとの得は一部のclassで正だった。

値の単位は、cashの木ではbb、6-max Tournament ICM Preflop Asymmetric Generalでは賞金の単位（学習の中で3人のflopを解く形のcallの値の基準と同じ）である。cashの木では、leafのpot（3人がそこまでに入れた額の和）に対する割合でも出す。

- 確かめ2（flopの重み）：値への効き方は、「range全体から配って出した席の平均（flopは同じ回数ずつ）」と、「classの値をrangeの重みで平均したもの（flopはぶつからない割合の重み）」の差で見る。どのleafのどの席でも、差がpotの1%未満（6-max Tournament ICM Preflop Asymmetric Generalでは0.005未満）なら、重みはそのままにする。超える席があれば、学習の配りを直す候補にする。
  - 測り方の替え（2026-11-29、14本のうち6本の結果を見た後）：この差は、flopの重みだけを測っていなかった。classの値をrangeの重みで平均すると、3人の手が互いにぶつかる分（狭いrange同士で大きい）も一緒に入る。SEも出していなかった。見た6本では、差はpotの0.2〜8%だった。そこで、同じ配りの上で「flopを同じ回数ずつ使った席の平均」と「flopを通る割合で重みづけした席の平均」の差を、SEつきで出すように替えた（学習1,000万回の解で測る）。基準（potの1%、6-max Tournament ICM Preflop Asymmetric Generalでは0.005）は変えない。替えた後の数値は、基準を決め直す前には見ていない。先に決めた測り方の数値も、表に残す。
- 確かめ3（範囲の外の手）：
  - leafの席ごとに、範囲の外のclassを手の数（pairは6、suitedは4、offsuitは12）の重みで平均する。classごとの得の平均がpotの2%以上（6-max Tournament ICM Preflop Asymmetric Generalでは0.02以上）か、共有の戦略の値がcheck・foldの値より低いclass（差がSEの2倍以上）が手の数で10%以上あれば、その席で「範囲の外の手の値が低すぎる」とみなす。
  - 範囲の中のclassは、rangeの重みで平均する。得の平均がpotの2%以上（6-max Tournament ICM Preflop Asymmetric Generalでは0.02以上）なら、範囲の中の手にも共有の戦略は粗すぎるとみなす。
  - 測った席（14本 × 3席）の半分以上で範囲の外の手の値が低すぎ、範囲の中の得の平均が範囲の外の3分の1以下なら、次の段に進む：classの値を「classごとの自分だけの応じ方の値」に替えた表を作り、保存してある学習の中で3人のflopを解く形の解のまま、その物差し（6-max Cash Preflop Symmetric 100bb Generalと6-max Tournament ICM Preflop Asymmetric Generalのcallの値の基準）を測り直す。その読み方は、測り直す前に書く。
  - 半分に届かなければ、範囲の外の手の見立ては、leafの値からは裏づけられない。そこで報告する。
  - 2,000回が足りているかは、順位1の3本で1巡500回と8,000回も測って見る。8,000回の得が2,000回の1.5倍を超えたら、得は下限としてだけ読む。
- 確かめ4（組の粗さ）：範囲の中のclassについて、16の組の値と1,176組の値の差の大きさを、rangeの重みで出す。potの2%未満（6-max Tournament ICM Preflop Asymmetric Generalでは0.02未満）なら、flopの組の粗さは値の主な誤差ではないとみなす。範囲の外のclassは、両方とも「classごとの自分だけの応じ方の値」で比べる。1,176組の解は、席ごとの得がpotの1%未満（同じ木では0.01未満）のときだけ比較の基準として使う。
  - 差の大きさは、差の2乗の平均から、評価の標本の揺れ（SEの2乗）を引いて平方根を取ったもの（揺れを除いたRMS）にする。classごとの値のSEは、評価4,000回でpotの2〜3%あり、差の絶対値をそのまま平均すると、揺れだけで基準を超えるからである。この決め方は、確かめ4を動かす前に替えた。差の符号つきの平均も出す。
  - 足した比べ（確かめ3の結果を見た後、確かめ4の結果を見る前）：確かめ3で、範囲の中の手でも得が小さくなかった。そこで、表に入れる値の候補を2つ（16の組の共有の戦略の値と、16の組のclassごとの自分だけの応じ方の値）とも、1,176組の値（共有の戦略の値 + classごとの得）と比べる。範囲の中と外のどちらでも、差の大きさが小さいほうを、表に入れる値として良いとみなす。範囲の中で自分だけの応じ方の値のほうが悪ければ、その値を表にそのまま使うことは勧めない。
  - 足した対照（6-max Cash Preflop Symmetric 20bb Benchと6-max Cash Preflop Symmetric 100bb Generalの確かめ4の結果を見た後、対照の結果を見る前）：3人のgameは均衡が1つとは限らないので、同じ1,176組のgameをseedだけ替えて解き直し、classの値がどれだけ違うかを同じ測り方で出す。16の組との差がこの対照と同じ程度なら、その差は組の粗さのせいだとは言えない。対照の2倍以上あるときだけ、組の粗さの誤差として読む。
  - 足した候補と、別のleafでの確かめ（確かめ4と対照の結果を見た後、別のleafの結果を見る前）：確かめ4では、自分だけの応じ方の値は、範囲の外の手では1,176組の値に近く、範囲の中の手では高すぎた（結果の節）。そこで3つめの候補「2つを混ぜた値」を作った。classの値を、「共有の戦略の値 ×（そのclassの重み ÷ その席のrangeで最も重いclassの重み）＋ 自分だけの応じ方の値 × 残り」にする。この候補は確かめ4の同じ結果を見て作ったので、同じ結果では確かめにならない。別のleaf（6-max Cash Preflop Symmetric 20bb Benchの順位4、6-max Cash Preflop Symmetric 100bb Generalの順位2、6-max Tournament ICM Preflop Asymmetric Generalの順位4）と別のflop（`KhQh9d`、`8s5d3c`、`JcJs7d`、`Ac6c2h`）で、同じ比べをもう一度行う。読み方は次のとおりに決めておく。
    - 範囲の外：3つの木のどれでも、混ぜた値の「どのflopにも共通の部分」が、共有の戦略の値の半分以下なら、範囲の外の手の直しとして確かめられたとみなす。
    - 範囲の中：3つの木のどれでも、混ぜた値の差の平均が、自分だけの応じ方の値の差の平均より0に近く、混ぜた値の「どのflopにも共通の部分」が共有の戦略の値のそれを対照の大きさ（cashでpotの0.9%、6-max Tournament ICM Preflop Asymmetric Generalで0.005）より大きくは上回らないなら、範囲の中の手を悪くしないとみなす。
    - どちらかを満たさない木があれば、混ぜた値は確かめられなかったと書く。
  - 足した比べ（組の数。別のleafでの確かめの結果と、組を細かくしたときの得（順位1のleaf、6-max Cash Preflop Symmetric 20bb Benchと6-max Cash Preflop Symmetric 100bb Generalの一部）を見た後、この比べの結果を見る前）：組を64と256に増やした共有の戦略の値も、同じleafとflop（確かめ4の12組と、別のleafの12組）で1,176組の値と比べる。範囲の外の「どのflopにも共通の部分」が、64の組で、16の組の混ぜた値と同じか小さければ、「組を増やす」を範囲の外の手の直し方の候補に加える。大きければ、混ぜた値のほうを勧める。学習の回数は、64の組で500万回、256の組で1,000万回にする。
- 確かめ5（leafの収束）：200万回で、席ごとの得がどの席でもpotの1%未満（6-max Tournament ICM Preflop Asymmetric Generalでは0.01未満）なら、leafの解は足りているとみなし、学習の中で3人のflopを解く形の収束の遅さの原因はleafの解の外にあるとする。1%以上の席があり、1,000万回で半分以下になれば、leafの学習の不足を原因の候補にする。

## 結果（手元、2026-11-29）

出力は手元の`E:\solvers-data\p2-verify\m3\`にある。表は`scripts/m3_table.py`で作った。全部の行は[results](results/)にある。動かし方は`scripts/run_leaves.sh`である。

### 確かめ1：指摘の直し

- 直した。配れないclassは、そのclassだけ値を持たない。回帰testを足した（flopが`7s7h7d`の1枚だけのとき、値を持たないのは77だけになる。直す前の形に戻すとtestは落ちる）。
- 過去の結果への影響：保存してある学習の中で3人のflopを解く形の表（100bb cashの卓の`k1-d2`、6-max Cash Preflop Symmetric 100bb Generalの`g-d`、6-max Tournament ICM Preflop Asymmetric Generalの`self3-d2`の最後と500 iteration）には、classだけが値を持たない所が1つも無かった。leaf全体が配れずcheckdownの形に戻った所（それぞれ10本、78本、451本。4人以上のleafを含む）は、この指摘とは別の決まりである。つまり、保存した表には影響していない。途中の作り直しの表は残っていないので、そこでは確かめられない。

### 確かめ3：範囲の外の手と、範囲の中の手

| 木 | 測った席 | 範囲の外の手の値が低すぎる席 | うち、得の平均が基準以上 | うち、check・foldより低い手が10%以上 | 範囲の外：得の平均（席の最小〜最大） | 範囲の中：得の平均（席の最小〜最大） | 範囲の中も粗い席 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 6-max Cash Preflop Symmetric 20bb Bench | 15 | 12 | 12 | 2 | potの0.6〜9.9% | −0.3〜8.1% | 2 |
| 6-max Cash Preflop Symmetric 100bb General | 15 | 9 | 9 | 6 | potの0.3〜8.2% | 0.4〜2.7% | 2 |
| 6-max Tournament ICM Preflop Asymmetric General | 12 | 9 | 9 | 4 | 0.007〜0.069 | 0.001〜0.018 | 0 |

- **範囲の外の手の値は、42席のうち30席で低すぎた。** 学習の中で3人のflopを解く形の見立て（範囲の外の手は、範囲の中の手だけで学んだ共有の戦略を使うので損をする）は、leafの値で裏づけられた。6-max Tournament ICM Preflop Asymmetric Generalでは、得の平均が0.03〜0.07の席が多く、学習の中で3人のflopを解く形でcallの値の基準を外した大きさ（0.02を超える）と同じ程度である。
- check・foldより低い手が多いのは、3-bet以上のpotにcallで入る席である（6-max Cash Preflop Symmetric 100bb Generalの順位7で、手の数の29〜44%）。学習の中で3人のflopを解く形の調べ（判断「callの値の外れの続き」）と合う。
- **範囲の中の手でも、得は小さくなかった。** 30席のうち、範囲の中の得が範囲の外の3分の1以下だったのは15席である。6-max Cash Preflop Symmetric 20bb Benchの順位5と7では、openした席（UTG）の範囲の中の得がpotの約8%あった。相手のcold callのrangeが3つのclassしか無く、自分の手が何かを知っていると大きく得をする（例：AJoの値は、共有の戦略では+0.34 bbで、自分だけの応じ方に替えると、そこから2.25 bb増える。potは8 bb）。
- 1巡の回数を増やすと、得はまだ増えた（下の表。順位1の3本）。8,000回の得は、多くの席で2,000回の1.5倍を超えた。先に決めたとおり、得は下限としてだけ読む。8,000回では、範囲の中の得はcashでpotの1.2〜2.8%、6-max Tournament ICM Preflop Asymmetric Generalで0.012〜0.019である。
- 読み：先に決めた条件の前半（半分以上の席で、範囲の外の手の値が低すぎる）は満たした。後半（範囲の中の得が、範囲の外の3分の1以下）は満たさなかった。そのため、「classの値を、classごとの自分だけの応じ方の値に替えて、保存した解で測り直す」段には、そのままは進まない。値が低いのは範囲の外の手だけではなく、16の組でまとめた共有の戦略が、classの単位では範囲の中の手にも粗い。

| 木 | 席 | 範囲 | 1巡500回 | 2,000回 | 8,000回 |
|---|---|---|---:|---:|---:|
| 6-max Cash Preflop Symmetric 20bb Bench | SB | 外 | +2.70% | +4.55% | +5.77% |
| 6-max Cash Preflop Symmetric 20bb Bench | SB | 中 | +0.49% | +1.04% | +2.60% |
| 6-max Cash Preflop Symmetric 20bb Bench | BB | 外 | +1.09% | +2.76% | +5.96% |
| 6-max Cash Preflop Symmetric 20bb Bench | BB | 中 | −0.04% | +0.29% | +1.16% |
| 6-max Cash Preflop Symmetric 20bb Bench | HJ | 外 | +0.81% | +2.50% | +3.65% |
| 6-max Cash Preflop Symmetric 20bb Bench | HJ | 中 | −0.02% | +0.60% | +1.62% |
| 6-max Cash Preflop Symmetric 100bb General | SB | 外 | +2.45% | +5.91% | +8.64% |
| 6-max Cash Preflop Symmetric 100bb General | SB | 中 | +0.20% | +0.93% | +2.79% |
| 6-max Cash Preflop Symmetric 100bb General | BB | 外 | −0.21% | +0.32% | +1.43% |
| 6-max Cash Preflop Symmetric 100bb General | BB | 中 | −0.13% | +0.36% | +1.28% |
| 6-max Cash Preflop Symmetric 100bb General | HJ | 外 | +0.04% | +0.44% | +1.62% |
| 6-max Cash Preflop Symmetric 100bb General | HJ | 中 | +0.04% | +0.48% | +1.86% |
| 6-max Tournament ICM Preflop Asymmetric General | BTN | 外 | +0.0013 | +0.0080 | +0.0188 |
| 6-max Tournament ICM Preflop Asymmetric General | BTN | 中 | +0.0013 | +0.0049 | +0.0116 |
| 6-max Tournament ICM Preflop Asymmetric General | BB | 外 | +0.0127 | +0.0341 | +0.0556 |
| 6-max Tournament ICM Preflop Asymmetric General | BB | 中 | +0.0010 | +0.0069 | +0.0152 |
| 6-max Tournament ICM Preflop Asymmetric General | HJ | 外 | +0.0105 | +0.0290 | +0.0452 |
| 6-max Tournament ICM Preflop Asymmetric General | HJ | 中 | +0.0037 | +0.0098 | +0.0193 |

SEは、cashでpotの0.03〜0.25%、6-max Tournament ICM Preflop Asymmetric Generalで0.0003〜0.0017である。

### 確かめ5：leafの収束

- 200万回では、席ごとの得は42席のうち37席でpotの1%未満（6-max Tournament ICM Preflop Asymmetric Generalでは12席とも0.01未満）だった。1%以上は5席（6-max Cash Preflop Symmetric 20bb Benchの順位7のCOが1.15 ± 0.42%、6-max Cash Preflop Symmetric 100bb Generalの順位2のUTGが1.09 ± 0.71%、順位7のHJが1.59 ± 0.61%、順位19のUTGが1.02 ± 0.65%、COが1.18 ± 0.29%）である。
- 1,000万回では、その5席は−0.35〜+0.30%になり、42席のどれもpotの1%未満（6-max Tournament ICM Preflop Asymmetric Generalでは0.01未満）になった。
- 読み：組（16の組）の単位では、200万回のleafの解はほぼ足りている。1%以上の5席は1,000万回で半分以下になったので、先に決めたとおり、leafの学習の不足は原因の候補に残る。ただし大きさはpotの1〜1.6%で、SEの2〜4倍にとどまる。学習の中で3人のflopを解く形の収束が遅い主な原因だとは言えない。
- 学習だけなら、1,000万回でも1本あたり1 threadで約100〜350秒である（200万回の5倍の回数）。

### 確かめ2：flopの重み

- 学習は、128枚のflopを同じ回数ずつ配る。3人の手がflopとも互いともぶつからない割合は、flopごとに0.13〜0.67だった。rangeが当たりやすいflopは、実際にはその分だけ出にくい。
- 効き方（同じ戦略で、flopを同じ回数ずつ配ったときの席の平均 − 通る割合で重みをつけたときの席の平均。1,000万回の解、評価40万回）：
  - 6-max Cash Preflop Symmetric 20bb Bench：5本のうち3本で、potの1%を超えた。順位5でBTNが+4.76 ± 0.44%、BBが−1.93%、UTGが−2.83%。順位7でCOが+3.40%、BBが−1.82%、UTGが−1.58%。順位11でBBが+2.41%、HJが−2.43%。どれも、cold callや3-betのrangeが狭いleafである。
  - 6-max Cash Preflop Symmetric 100bb General：5本とも1%未満だった（最大は順位7のBTNの−0.99 ± 0.37%）。
  - 6-max Tournament ICM Preflop Asymmetric General：4本のうち順位7で、0.005を超えた（SBが+0.0386 ± 0.0044、BTNが−0.0237、COが−0.0078）。順位12のHJは−0.0053 ± 0.0022で、基準の近くである。残りは0.005未満だった。
- 読み：先に決めた基準（potの1%、6-max Tournament ICM Preflop Asymmetric Generalで0.005）を超える席があった。学習の配りを直す候補にする。
- 何に効くか：表のclassの値は、classを決めてからflopと相手の手を配り直すので、評価の重みは正しい。ずれるのは、(a) 学習でflopごとの局面が混ざる割合（共有の戦略が、出にくいflopに合わせすぎる）と、(b) foldした席の値と席の平均（flopを同じ回数ずつ配る）である。
- 直し方を足した：`--l1-leaf3-d-dealt-flops true`で、range全体から配るときも、flopを無作為に選び、ぶつかったらflopごと配り直す。既定はfalseで、今までの結果は変わらない。
- 直したときの効き方（足した調べ。14本を、flopの配り直しをonにして200万回で解き直し、範囲の中のclassの値を元の解と比べた）：範囲の中の値の差の平均は、39席のうち35席で、基準（potの1%、6-max Tournament ICM Preflop Asymmetric Generalで0.005）未満か、SEの2倍未満だった。超えたのは4席（6-max Cash Preflop Symmetric 20bb Benchの順位11のHJが−1.27 ± 0.56%、6-max Tournament ICM Preflop Asymmetric Generalの順位1のBTNが−0.0109 ± 0.0025、順位7のCOが+0.0051 ± 0.0019、順位12のUTGが+0.0064 ± 0.0021）である。2つの解は乱数の使い方も違うので、この差には、解き直しただけで出る違い（確かめ4の対照）も入っている。
- つまり、flopの重みは、flopを同じ回数ずつ配って出す席の平均を大きくずらすが、範囲の中のclassの値への効き方は小さい。6-max Tournament ICM Preflop Asymmetric Generalでは0.01程度まで動く席がある。foldした席の値（ICMの木でだけ意味がある）も同じ配りで出しているが、どれだけ動くかは測っていない。

### 確かめ4：16の組の値と、まとめない組（1,176組）の値

- 測ったもの：順位1のleaf 3本 × flop 4枚。bettingはflopだけで、その後はcheckで進む。1,176組の解（2,000万回）は、席ごとの得がどれもpotの0.25%以下（6-max Tournament ICM Preflop Asymmetric Generalで0.0012以下）で、比較の基準として使う条件を満たした。
- flop 1枚ごとの、1,176組の値との差の大きさ（flopと席でまとめた、揺れを除いたRMS）：

| 木 | 範囲 | 共有の戦略の値 | 自分だけの応じ方の値 | 2つを混ぜた値 | 対照：1,176組をseedを替えて解いた値 |
|---|---|---:|---:|---:|---:|
| 6-max Cash Preflop Symmetric 20bb Bench | 中 | 4.22% | 3.33% | 4.14% | 0.68% |
| 6-max Cash Preflop Symmetric 20bb Bench | 外 | 7.51% | 4.33% | 4.33% | 0.88% |
| 6-max Cash Preflop Symmetric 100bb General | 中 | 4.64% | 3.49% | 4.47% | 0.66% |
| 6-max Cash Preflop Symmetric 100bb General | 外 | 7.43% | 2.94% | 2.94% | 0.72% |
| 6-max Tournament ICM Preflop Asymmetric General | 中 | 0.0438 | 0.0292 | 0.0429 | 0.0047 |
| 6-max Tournament ICM Preflop Asymmetric General | 外 | 0.0844 | 0.0230 | 0.0230 | 0.0040 |

- 読み（範囲の中、flop 1枚）：共有の戦略の値の差は、potの4.2〜4.6%（6-max Tournament ICM Preflop Asymmetric Generalで0.044）だった。基準（potの2%、同じ木で0.02）を超え、対照の2倍以上ある。flop 1枚で見ると、16の組の粗さは、classの値の主な誤差である。
- ただし、表はclassの値を128枚のflopで平均する。classごとに4枚のflopで平均すると、差は約半分になった。flopごとに向きの違う誤差が多く、平均で打ち消し合う。どのflopにも共通の部分（flopで平均しても残る部分）を見積もると、次のとおりである。

| 木 | 範囲 | 候補 | 差の平均 | 大きさ：flop 1枚 | 大きさ：4枚の平均 | 大きさ：どのflopにも共通の部分（見積り） |
|---|---|---|---:|---:|---:|---:|
| 6-max Cash Preflop Symmetric 20bb Bench | 中 | 共有の戦略の値 | +0.43% | 4.22% | 2.22% | 0.79% |
| 6-max Cash Preflop Symmetric 20bb Bench | 中 | 自分だけの応じ方の値 | +1.21% | 3.32% | 1.91% | 1.09% |
| 6-max Cash Preflop Symmetric 20bb Bench | 中 | 2つを混ぜた値 | +0.38% | 4.14% | 2.13% | 0.59% |
| 6-max Cash Preflop Symmetric 20bb Bench | 外 | 共有の戦略の値 | −2.04% | 7.51% | 4.21% | 2.20% |
| 6-max Cash Preflop Symmetric 20bb Bench | 外 | 自分だけの応じ方の値 | +1.31% | 4.32% | 2.36% | 1.10% |
| 6-max Cash Preflop Symmetric 100bb General | 中 | 共有の戦略の値 | +0.22% | 4.64% | 2.35% | 0.42% |
| 6-max Cash Preflop Symmetric 100bb General | 中 | 自分だけの応じ方の値 | +1.43% | 3.47% | 1.90% | 0.91% |
| 6-max Cash Preflop Symmetric 100bb General | 中 | 2つを混ぜた値 | +0.35% | 4.46% | 2.24% | 0.29% |
| 6-max Cash Preflop Symmetric 100bb General | 外 | 共有の戦略の値 | −2.69% | 7.43% | 4.39% | 2.69% |
| 6-max Cash Preflop Symmetric 100bb General | 外 | 自分だけの応じ方の値 | +0.73% | 2.94% | 1.67% | 0.92% |
| 6-max Tournament ICM Preflop Asymmetric General | 中 | 共有の戦略の値 | −0.0014 | 0.0438 | 0.0254 | 0.0150 |
| 6-max Tournament ICM Preflop Asymmetric General | 中 | 自分だけの応じ方の値 | +0.0115 | 0.0292 | 0.0183 | 0.0128 |
| 6-max Tournament ICM Preflop Asymmetric General | 中 | 2つを混ぜた値 | −0.0013 | 0.0429 | 0.0252 | 0.0153 |
| 6-max Tournament ICM Preflop Asymmetric General | 外 | 共有の戦略の値 | −0.0401 | 0.0844 | 0.0584 | 0.0467 |
| 6-max Tournament ICM Preflop Asymmetric General | 外 | 自分だけの応じ方の値 | +0.0058 | 0.0230 | 0.0136 | 0.0084 |

範囲の外では、2つを混ぜた値は自分だけの応じ方の値と同じになる。「共通の部分」は、4枚の平均の2乗の平均を4倍し、flop 1枚の2乗の平均を引いて3で割った値の平方根で見積もった。この平均の表は、結果を見てから足した。

- 範囲の外の手：共有の戦略の値は、どの木でも低い（差の平均は、potの−2.0%、−2.7%、6-max Tournament ICM Preflop Asymmetric Generalで−0.040）。共通の部分はpotの2.2〜2.7%、同じ木で0.047で、callの値の基準（0.02）の2倍を超える。自分だけの応じ方の値にすると、共通の部分はpotの0.9〜1.1%、同じ木で0.008に下がる。
- 範囲の中の手：共通の部分は、共有の戦略の値でpotの0.4〜0.8%（6-max Tournament ICM Preflop Asymmetric Generalで0.015）で、cashでは対照と同じ程度である。自分だけの応じ方の値は、flop 1枚ごとの差は小さくなるが、差の平均が高いほうへずれる（potの+1.2%、+1.4%、同じ木で+0.0115）。相手は組でしか応じられないのに、自分だけがclassを知って応じるので、値が高く出る。
- 先に決めた読み方（足した比べ）のとおりに読むと、flop 1枚ごとの差の大きさは、範囲の中でも外でも、自分だけの応じ方の値のほうが小さい。ただし、範囲の中の差の平均のずれは、flopで平均しても消えない。そこで3つめの候補として、2つを混ぜた値を作った（作り方は読み方の節）。同じ結果の上では、範囲の中の差の平均は共有の戦略の値と同じ程度で、範囲の外は自分だけの応じ方の値と同じになる。この候補は結果を見てから作ったので、別のleafとflopで確かめた（次の節）。
- 限り：bettingはflopだけ、leafは木ごとに1本、flopは4枚である。「共通の部分」は4枚からの見積りで、粗い。

### 別のleafとflopでの確かめ（2つを混ぜた値）

- 測ったもの：6-max Cash Preflop Symmetric 20bb Benchの順位4、6-max Cash Preflop Symmetric 100bb Generalの順位2、6-max Tournament ICM Preflop Asymmetric Generalの順位4のleaf × flop 4枚（`KhQh9d`、`8s5d3c`、`JcJs7d`、`Ac6c2h`）。測り方は確かめ4と同じである。1,176組の解は、席ごとの得がpotの0.20%以下（最後の木で0.0020以下）だった。対照は取っていない。

| 木 | 範囲 | 候補 | 差の平均 | 大きさ：flop 1枚 | 大きさ：4枚の平均 | 大きさ：どのflopにも共通の部分（見積り） |
|---|---|---|---:|---:|---:|---:|
| 6-max Cash Preflop Symmetric 20bb Bench | 中 | 共有の戦略の値 | +0.04% | 1.80% | 0.93% | 0.29% |
| 6-max Cash Preflop Symmetric 20bb Bench | 中 | 自分だけの応じ方の値 | +0.54% | 1.15% | 0.70% | 0.47% |
| 6-max Cash Preflop Symmetric 20bb Bench | 中 | 2つを混ぜた値 | −0.03% | 1.59% | 0.83% | 0.28% |
| 6-max Cash Preflop Symmetric 20bb Bench | 外 | 共有の戦略の値 | −3.38% | 7.59% | 4.89% | 3.56% |
| 6-max Cash Preflop Symmetric 20bb Bench | 外 | 2つを混ぜた値 | +1.20% | 2.46% | 1.54% | 1.08% |
| 6-max Cash Preflop Symmetric 100bb General | 中 | 共有の戦略の値 | −0.06% | 2.98% | 1.58% | 0.62% |
| 6-max Cash Preflop Symmetric 100bb General | 中 | 自分だけの応じ方の値 | +0.67% | 2.20% | 1.27% | 0.74% |
| 6-max Cash Preflop Symmetric 100bb General | 中 | 2つを混ぜた値 | −0.01% | 2.73% | 1.41% | 0.41% |
| 6-max Cash Preflop Symmetric 100bb General | 外 | 共有の戦略の値 | −1.27% | 4.61% | 2.63% | 1.47% |
| 6-max Cash Preflop Symmetric 100bb General | 外 | 2つを混ぜた値 | +0.95% | 2.38% | 1.41% | 0.88% |
| 6-max Tournament ICM Preflop Asymmetric General | 中 | 共有の戦略の値 | +0.0006 | 0.0244 | 0.0127 | 0.0040 |
| 6-max Tournament ICM Preflop Asymmetric General | 中 | 自分だけの応じ方の値 | +0.0078 | 0.0186 | 0.0118 | 0.0083 |
| 6-max Tournament ICM Preflop Asymmetric General | 中 | 2つを混ぜた値 | +0.0008 | 0.0226 | 0.0121 | 0.0051 |
| 6-max Tournament ICM Preflop Asymmetric General | 外 | 共有の戦略の値 | −0.0303 | 0.0663 | 0.0497 | 0.0428 |
| 6-max Tournament ICM Preflop Asymmetric General | 外 | 2つを混ぜた値 | +0.0046 | 0.0219 | 0.0121 | 0.0059 |

- 範囲の外（先に決めた条件：どの木でも、混ぜた値の共通の部分が、共有の戦略の値の半分以下）：6-max Cash Preflop Symmetric 20bb Benchは3.56% → 1.08%、6-max Tournament ICM Preflop Asymmetric Generalは0.043 → 0.006で、満たした。6-max Cash Preflop Symmetric 100bb Generalは1.47% → 0.88%（0.60倍）で、満たさなかった。
- 範囲の中（先に決めた条件）：差の平均は、3つの木とも、混ぜた値のほうが自分だけの応じ方の値より0に近かった（−0.03%と+0.54%、−0.01%と+0.67%、+0.0008と+0.0078）。共通の部分は、共有の戦略の値と同じか小さく（6-max Cash Preflop Symmetric 20bb Benchと6-max Cash Preflop Symmetric 100bb General）、6-max Tournament ICM Preflop Asymmetric Generalでは0.0011大きいが、対照の大きさ（0.005）の内である。3つの木とも満たした。
- 読み：先に決めたとおり、条件を満たさない木があるので、**混ぜた値は、3つの木の全部では確かめられなかった**。分けて言うと、次のとおりである。
  - 6-max Tournament ICM Preflop Asymmetric Generalと6-max Cash Preflop Symmetric 20bb Benchでは、範囲の外の手の誤差が3分の1以下に下がり、範囲の中の手は悪くならなかった。
  - 6-max Cash Preflop Symmetric 100bb Generalでは、範囲の外の手の誤差は下がったが、下がり方は4割だった。もとの誤差がpotの1.5%と小さく、残った0.9%は対照（0.7〜0.9%）と同じ程度である。
  - 自分だけの応じ方の値をそのまま表に入れると、範囲の中の手の値が高いほうへずれる（potの+0.5〜0.7%、6-max Tournament ICM Preflop Asymmetric Generalで+0.008）ことは、ここでも出た。
- このleafでは、flop 1枚ごとの差が確かめ4より小さかった（範囲の中で、potの1.8〜3.0%、6-max Tournament ICM Preflop Asymmetric Generalで0.024）。確かめ4の「flop 1枚では16の組の粗さが主な誤差である」は、leafとflopによって基準（2%、0.02）の上にも下にも出る。

### 足した調べ：表の値の標本の揺れ

- 表のclassの値は、classごとに決まった回数だけ配って平均した値である。評価4,000回（学習の中で3人のflopを解く形をcloudで回したときの設定）のSE（classで重みをつけたRMS、範囲の中）は、6-max Cash Preflop Symmetric 20bb Benchでpotの1.75%（leafと席で1.1〜2.2%）、6-max Cash Preflop Symmetric 100bb Generalで1.68%、6-max Tournament ICM Preflop Asymmetric Generalで0.0138だった。道具の既定（2,000回）では、その√2倍で、potの約2.5%、2.4%、最後の木で0.020になる。
- 評価4,000回の揺れは、flopで平均した後に残る組の粗さの誤差（範囲の中で、potの0.3〜0.8%、6-max Tournament ICM Preflop Asymmetric Generalで0.004〜0.015）と比べて、cashの木では2倍以上大きく、同じ木では同じか大きい。callの値の基準（0.02）の約7割にあたる。
- この揺れは、leaf・席・classごとに別々に出る。木の中で多くのleafにまたがる判断では平均されて小さくなるが、1〜2本のleafが大半を占める判断では、そのまま残る。
- 評価の回数を増やすと、時間はほぼ比例して増える。3人の道具の時間の大半は、学習ではなく評価である。6-max Tournament ICM Preflop Asymmetric Generalの順位1のleafを、ほかに何も動かしていないPCで1 threadで解くと、既定（学習200万回、評価2,000回）で68〜70秒、評価8,000回で213秒、学習1,000万回で94秒だった。

### 足した調べ：組を細かくしたときの得

順位1のleaf 3本で、組を64と256に増やして解き（学習は1,000万回と2,000万回）、classごとの得を同じ測り方（1巡2,000回）で出した。全部の行は[results/fine.md](results/fine.md)にある。

| 木 | 席 | 範囲 | 16の組 | 64の組 | 256の組 |
|---|---|---|---:|---:|---:|
| 6-max Cash Preflop Symmetric 20bb Bench | SB | 外 | +4.55% | +3.72% | +2.27% |
| 6-max Cash Preflop Symmetric 20bb Bench | SB | 中 | +1.04% | +0.85% | +0.50% |
| 6-max Cash Preflop Symmetric 20bb Bench | BB | 外 | +2.76% | +1.71% | +0.82% |
| 6-max Cash Preflop Symmetric 20bb Bench | HJ | 外 | +2.50% | +1.26% | +0.14% |
| 6-max Cash Preflop Symmetric 100bb General | SB | 外 | +5.91% | +2.77% | +0.91% |
| 6-max Cash Preflop Symmetric 100bb General | SB | 中 | +0.93% | +0.28% | +0.49% |
| 6-max Tournament ICM Preflop Asymmetric General | BB | 外 | +0.0341 | +0.0171 | +0.0025 |
| 6-max Tournament ICM Preflop Asymmetric General | BB | 中 | +0.0069 | +0.0020 | +0.0030 |
| 6-max Tournament ICM Preflop Asymmetric General | HJ | 外 | +0.0290 | +0.0077 | +0.0028 |
| 6-max Tournament ICM Preflop Asymmetric General | HJ | 中 | +0.0098 | +0.0042 | +0.0024 |

- 組を増やすと、得は範囲の中でも外でも小さくなった。
- ただし、この比べは、組を増やした側に甘い。自分だけの応じ方は組ごとに打ち方を変えるので、組が増えると1つの組に来る配りが減り、確かな得を拾いにくくなる。得が減ったことだけからは、共有の戦略の値が正しくなったとは言えない。そこで、1,176組の値と直接比べた（次の節）。

### 足した比べ：組の数を増やしたときの、1,176組の値との差

確かめ4の12組と、別のleafの12組で、組を64（学習500万回）と256（1,000万回）に増やして解き、共有の戦略の値を1,176組の値と比べた。全部の行は[results/buckets.md](results/buckets.md)にある。どの解も、席ごとの得はpotの0.35%以下（6-max Tournament ICM Preflop Asymmetric Generalで0.0024以下）だった。

範囲の外の手の、どのflopにも共通の部分：

| leafとflop | 木 | 16の組 | 64の組 | 256の組 | 16の組の、2つを混ぜた値 |
|---|---|---:|---:|---:|---:|
| 確かめ4 | 6-max Cash Preflop Symmetric 20bb Bench | 2.20% | 4.86% | 12.65% | 1.10% |
| 確かめ4 | 6-max Cash Preflop Symmetric 100bb General | 2.69% | 4.55% | 7.30% | 0.92% |
| 確かめ4 | 6-max Tournament ICM Preflop Asymmetric General | 0.0467 | 0.0641 | 0.0787 | 0.0084 |
| 別のleaf | 6-max Cash Preflop Symmetric 20bb Bench | 3.56% | 6.27% | 10.10% | 1.08% |
| 別のleaf | 6-max Cash Preflop Symmetric 100bb General | 1.47% | 3.72% | 6.17% | 0.88% |
| 別のleaf | 6-max Tournament ICM Preflop Asymmetric General | 0.0428 | 0.0592 | 0.0787 | 0.0059 |

範囲の中の手の、flop 1枚の差の大きさと、どのflopにも共通の部分：

| leafとflop | 木 | flop 1枚：16 | 64 | 256 | 共通の部分：16 | 64 | 256 |
|---|---|---:|---:|---:|---:|---:|---:|
| 確かめ4 | 6-max Cash Preflop Symmetric 20bb Bench | 4.22% | 2.87% | 1.36% | 0.79% | 0.82% | 0.15% |
| 確かめ4 | 6-max Cash Preflop Symmetric 100bb General | 4.64% | 2.82% | 1.45% | 0.42% | 0.79% | 0.40% |
| 確かめ4 | 6-max Tournament ICM Preflop Asymmetric General | 0.0438 | 0.0209 | 0.0081 | 0.0150 | 0.0102 | 0.0053 |
| 別のleaf | 6-max Cash Preflop Symmetric 20bb Bench | 1.80% | 1.26% | 0.10% | 0.29% | 0.00% | 0.17% |
| 別のleaf | 6-max Cash Preflop Symmetric 100bb General | 2.98% | 1.81% | 0.48% | 0.62% | 0.54% | 0.19% |
| 別のleaf | 6-max Tournament ICM Preflop Asymmetric General | 0.0244 | 0.0145 | 0.0000 | 0.0040 | 0.0044 | 0.0021 |

- **組を増やすと、範囲の外の手の値はかえって悪くなった。** 差の平均は、6-max Cash Preflop Symmetric 20bb Benchの確かめ4で−2.0% → −5.8% → −11.8%、6-max Tournament ICM Preflop Asymmetric Generalで−0.040 → −0.054 → −0.069である。先に決めた読み方では、64の組の共通の部分が、16の組の混ぜた値より大きいので、「組を増やす」は範囲の外の手の直し方の候補にしない。混ぜた値のほうを勧める。
- 理由：3人の道具は、flopと重ならない手の全部を、強さの順に同じ数ずつ組に分ける（rangeには依らない）。学習の配りはrangeから出すので、範囲の中の手が1つも入らない組は、一度も学習されず、どのactionも同じ確率のままになる。組を増やすと、そういう組が増える。1,176組（範囲の外の手が全部この状態になる）では、差の平均は6-max Cash Preflop Symmetric 20bb Benchで−13.3%、6-max Cash Preflop Symmetric 100bb Generalで−9.6%、6-max Tournament ICM Preflop Asymmetric Generalで−0.083で、256の組の値はこれに近づいている。
- 範囲の中の手は、flop 1枚ごとの差が、組を増やすほど小さくなった。flopで平均した後に残る共通の部分は、64の組では16の組と変わらず（seedを替えた対照の大きさの中）、256の組では6組のうち5組で小さくなった。
- 読み：範囲の外の手には、混ぜた値が要る。組を増やすことは、その代わりにならない。範囲の中の手の共通の部分は、16の組でもすでに標本の揺れより小さいので、組を増やす得は小さい。

## 読んだ結果

1. 見直しの指摘（配れないclassがあると、残りのclassも飛ばす）は直した。保存した学習の中で3人のflopを解く形の結果には影響が無い。
2. leafの解は足りている。学習の中で3人のflopを解く形でNashConvが大きかった原因は、leafの学習の不足ではない。
3. 範囲の外の手の値は、低すぎる。学習の中で3人のflopを解く形の見立ては、leafの値で裏づけられた。手をまとめずに直接解いた値との、どのflopにも共通の差は、potの1.5〜3.6%（6-max Tournament ICM Preflop Asymmetric Generalで0.04〜0.05）である。
4. 範囲の中の手は、flop 1枚ごとにはpotの2〜5%ずれるが、flopで平均した後に残る共通の差は、potの0.3〜0.8%（6-max Tournament ICM Preflop Asymmetric Generalで0.004〜0.015）である。
5. classごとの自分だけの応じ方の値をそのまま表に使うと、範囲の中の手が高く出る。2つを混ぜた値は、範囲の中を悪くせずに、範囲の外の差を減らした。ただし先に決めた条件（3つの木のどれでも半分以下）は、6-max Cash Preflop Symmetric 100bb Generalで満たさなかった（0.60倍）。先に決めたとおり、「3つの木の全部では確かめられなかった」と書く。6-max Cash Preflop Symmetric 20bb Benchと6-max Tournament ICM Preflop Asymmetric Generalでは、3分の1以下になった。
6. 組を増やすことは、範囲の外の手の直しにならない。かえって悪くなる。
7. flopを同じ回数ずつ使うことは、席の平均を最大でpotの4.8%動かすが、classごとの値はほとんど動かさない。
8. 表の値の標本の揺れ（評価4,000回でpotの約1.7%、6-max Tournament ICM Preflop Asymmetric Generalで0.014）は、範囲の中の手の共通の差より大きいか、同じ程度である。

## 限界

- leafを1本ずつ、保存した解のrangeのまま測った。Preflopの戦略と、学習の中で3人のflopを解く形の基準（6-max Tournament ICM Preflop Asymmetric Generalと6-max Cash Preflop Symmetric 100bb Generalのcallの値の基準）への効き方は、測っていない。
- 自分だけの応じ方の得は下限である。1巡の配りを増やすと、得はまだ増えた。
- 直接解いた値との比べは、flopを1枚に固定し、betをflopだけにした小さいgameで行った。turnとriverのbetがある本来のleafとは違う。flopは4枚を2組、leafは木ごとに2本だけである。
- 3人のgameは均衡が1つとは限らない。同じ1,176組のgameをseedだけ替えて解くと、classの値はpotの0.7〜0.9%（6-max Tournament ICM Preflop Asymmetric Generalで0.004〜0.005）違った。これより小さい差は読めない。
- 2つを混ぜた値は、確かめ4の結果を見てから作った。別のleafとflopでの確かめは1回だけである。
- 学習の中で3人のflopを解く形の調べ（判断「callの値の外れの続き」）では、callの値の外れの約4割は、Preflopの続きの分（Preflopで打たない手は、その後の判断を学ばない）だった。ここで扱ったのは、3人のPostflopの中の分だけである。

## cloudの段（6-max Cash Preflop Symmetric 100bb General の解き直し）

手元ではleaf 1本の値までしか測れない。判断「物差しの整理の後の手」により、6-max Cash Preflop Symmetric 100bb Generalで値の表を直して解き直した。上限は$5である。2026-12-04に済んだ。結果は[結果](#結果)にある。以下は起動の前に書いた計画である。

- 動かすもの：学習の中で3人のflopを解く形の`g-d`のうち、同じ形の解を0から1000 iterationで解き直し、`--l1-leaf3-d-own 2000`だけを足す。表の作り直しは100 iterationごと、3人の道具は128 flop、16の組、学習200万回、classと席ごとの評価4,000回。学習のboardは32、評価のboardは1,024、seedは0。flopの配り直しと組や評価回数の増加は入れない。行動の値も出す。
- 比べる相手：同じ木・同じ回数の`g-d`の学習の中で3人のflopを解く形。木、解と行動の値は手元の`E:\solvers-data\p2-verify\leaf3\cloud\g-d\`、採点は`E:\solvers-data\p2-verify\leaf3d\k1ref\`にある。木は外部の解に由来するのでlocal-onlyである。
- 前の組の決め方を再現するため、今のcodeでは`--l1-relative-population board`を明示する。foldした席の札の模型も、`--fold-cards false --disjoint-hands false --board-cards false`で前と同じoffにする。行動の値を出すときも`board`を指定する。これらは変わった既定を戻す指定であり、意図した模型の差は混ぜた値だけである。
- 計算機：AWS Spotのみ。`aws_run.sh`のcreate-fleetで、us-east-2の全ての使用可能な既定subnetと、32 vCPUの`c7a.8xlarge`を候補にする。回収時は保存した状態から再開する。
- 見込み：以前の`c7a.8xlarge`の結果と手元の1本の時間から、約5.8時間、約$3.2（推測）。
- 止め方：起動直前に全zoneの`c7a.8xlarge`のSpot価格の最大を取り、停止までの秒数を「切り捨て（(5 − disk・IP addressの見込み0.2) ÷（最大価格 × 1.15）× 3,600）」で決める。launcherの`timeout`から`aws_run.sh`に直接停止のsignalを送り、回収と再起動を含む時間を制限する。2026-12-03の最大$0.6633/時間では22,653秒（約6.29時間）、余裕を含む計算は$5以下であり、見込みの5.8時間が入る。価格が15%を超えて上がった場合はこの見込みの保証の外である。後片付けや通信の失敗も別に確認する。時間切れでも学習の状態はS3に残り、続きを動かすかは改めて伺う。見込み時間が入らなければ起動せず報告する。

### 先に決めた読み方

結果を見る前に、`g-d`の同じ木・同じ132 nodeと同じ採点方法で比べる。外部の解の数値と採点の詳細はlocal-onlyに置く。
計算機を`c7a.8xlarge`だけにするのは、この木の時間の見込みがその型でしか立たないためである。別の木では`c6i.8xlarge`の1 iterationは`c7a.8xlarge`の約1.8倍だった（[記録](../simple-cash-20261202/README.md)）。この比を全時間に当てると約10.4時間になり（推測）、上限内に入らない。


- callの値の基準：外部の解との差の符号付き加重平均の絶対値が、`g-d`より0.05 bb以上小さければ改善、0.05 bb以上大きければ悪化、その間は明確な変化なしとする。打たれる手だけに重みを掛けた見方も参考にする。
- 3人以上のflopの割合：外部の解との差の絶対値が`g-d`より0.1 percentage point以上小さければ改善、0.1 point以上大きければ悪化、その間は明確な変化なしとする。外部の解の側で数えられる終わりだけを使う。
- NashConv：1000 iterationの値が有限で、`g-d`の0.135 chipの1.5倍以下なら収束の守りを満たす。1.5倍を超えれば守りを外す。
- 外部の解との戦略の距離：`g-d`より0.005以上小さければ改善、0.005以上大きければ悪化、その間は明確な変化なしとする。nodeの重みと距離は元のcashの確かめと同じにする。
- callの値が改善し、残る3つが悪化または守りの外にならなければ、この木では混ぜた値が有望と読む。それ以外は各物差しの向きと限界を分けて報告する。1 seedだけなので、差を一般化しない。

### 読めないこと

- 古いbuildと今のcodeは同一ではない。配れないclassだけを飛ばす修正がある。保存した`g-d`の表にはclassだけが値を持たない所がなかったが、途中の表は残っていない。差への効きは小さいと見る（推測）。新しい解は直したcodeで表を作り直す。
- 3人の道具に診断、混ぜた値、flopの配り直しが足された。診断と配り直しはこの解では使わない。組の決め方の既定とfoldした席の札の模型の変更は上の引数で戻す。codeとbuildは古い解と異なるため、混ぜた値だけの完全な対照と断言はできない。

### 経過

- 2026-12-03 14時6分（UTC）に`c7a.8xlarge`（us-east-2c、1時間約$0.51）で起動し、14時11分に学習に入った。100 iterationごとに、3人のflopの解き直しに約810秒、100 iterationに約800秒かかった。
- 15時46分、300 iterationを過ぎたところでSpotとして回収された。学習の状態は900秒ごとに保存していて、回収の知らせのときにS3へ写した（13.1 GiB）。起動する側の再起動は、us-east-2の全部のzoneで空きが無く失敗した。ここまでの費用は約$0.89である。
- 15時52分に`c7a.8xlarge`（us-east-2c）が取れたが、保存した状態を読む所で止まった（`invalid leaf3 state cache`）。原因は道具の不具合である。3人の表の診断の欄（`response`）が空のとき、書き出しで欄ごと省いていた。状態の形式（postcard）は、省いた欄を読めない。この欄は11-29に足したもので、`g-d`のときには無かった。診断を使わない学習の状態は、すべて読めなかった。
- 欄を常に書くように直した（commit `f5d04486`）。省いた形の状態を読み戻すと失敗するtestを足し、直す前の形で失敗することを確かめた。出力のJSONの表には、`"response": null`が入るようになる。解の値は変わらない。
- 直す前に書いた状態は読めないので、S3の状態を消して、初めから解き直す。ここまでの費用は約$0.97である。止めるまでの秒数は、使った約$0.97を引いて、同じ式で18,288秒（約5.1時間）とした。全体の見込みは約4.75時間である（推測）。`m7a.8xlarge`を候補に入れると、秒数が見込みより短くなるので、`c7a.8xlarge`だけにした。もう1度回収されると時間が足りない。そのときは、保存した状態を残して止まるので、続けるかを伺う。
- 16時7分の起動は、空きが無かった。16時23分に`c7a.8xlarge`（us-east-2c）が取れたが、9分で回収された。続けて取れた2台目は、400 iterationまで進んだ所で、19時6分に回収された。3台目は、保存した状態から400 iterationの所で続けた（直した後の状態は読めた）。
- 21時56分に1000 iterationまで解き終え、21時59分に行動の値を出し終えた。計算機は、job自身が30分後に止めた。起動する側（手元）は、終わる前に止まっていた。そのため、後片付けは手で確かめた。計算機、disk、IP addressは残っていない。起動の雛形が1つ残っていたので、消した。
- 費用は約$4.2（推測）である。内訳は、初めの起動と、読めなかった起動で約$0.97、やり直しの3台で約$3.05（3台目の止まった時刻は、終わりの30分後と見た）、diskとIP addressで約$0.1である。上限の$5に収まった。
- S3の`p2v-m3-cloud/`には、解と行動の値（約22 MB）と、学習の状態（13.1 GiB、月に約$0.30）が残っている。

### 結果

`g-d`と、同じ木・同じ132 nodeで、今の採点の道具で比べた（local-onlyの`score_g.py`と`diag_ev.py`。`E:\solvers-data\p2-verify\leaf3d\k1ref\`にあり、出力は`E:\solvers-data\p2-verify\m3-cloud\`に置いた）。今の道具で`g-d`を採点し直しても、戦略の距離とcallの値の差は前の記録とほぼ同じだった。重みの和も、わずかに違うだけだった。採点の道具がその後に変わったためと見る（推測）。2つの解は、同じ道具で採点した。

| 解 | NashConv（chip、1000 iteration） | 解く時間 | 最大のmemory |
|---|---:|---:|---:|
| `g-d`（学習の中で3人のflopを解く形） | 0.135 | 4時間1分 | 36.5 GiB |
| 2つを混ぜた値を足した解 | 0.134 | 約4.5時間（推測） | 35.6 GiB |

- 解く時間は、学習が2台に分かれたので、後の区間（600 iteration、2時間44分）と、100 iterationごとの時間（約1,610秒）から見積った。
- 先に決めた読み方では、次のとおりである。
  - callの値の基準：外部の解に少し近づいた。先に決めた線を超えたので、改善である。
  - 3人以上のflopの割合：外部の解からわずかに離れた。先に決めた線の内なので、明確な変化は無い。
  - NashConv：`g-d`の0.135と同じ程度で、1.5倍の守りの内である。
  - 戦略の距離：外部の解からわずかに離れた。先に決めた線の内なので、明確な変化は無い。
  - 4つを合わせると、先に決めた読み方では「この木では、2つを混ぜた値が有望」になる。
- ただし、callの値の改善は小さく、外部の解より低い値はほとんど残った。参考の見方でも同じである。
  - 行動の種類ごとに来る割合で重みを付けると、raiseとcallは外部の解に少し近づき、all-inは少し離れた。値はどの行動でも、ほぼ同じだけ低いままである。
  - 外部の解でcallが打たれる手だけに重みを掛けた見方では、callの値はわずかに外部の解から離れた。
- 読み：2つを混ぜた値は、callの値を外部の解の側へ少し動かし、戦略、3人以上のflopの割合、NashConvを悪くしなかった。ただし、外部の解との値の差の大半は残った。どの行動もほぼ同じだけ低いので、差の大半は3人のPostflopの中の分ではないと見る（推測）。前の調べでは、callの値の外れの一部は、Preflopで打たない手の続きの分だった（判断「callの値の外れの続き」）。残りの出どころは、この解き直しからは分からない。1 seedだけなので、差を一般化しない。製品の既定は変えていない。製品に入れるかは、別に伺う。

## fileと再現

| file | 中身 |
|---|---|
| `scripts/run_leaves.sh` | 段ごとの`three_leaf`の実行（`main`、`deep`、`sweep`、`direct`、`control`、`holdout`、`buckets`、`fine`、`dealt`）。済んだ出力は残し、無いものだけを動かす |
| `scripts/m3_table.py` | 出力のJSONから表を作る |
| `scripts/job_m3.sh` | cloudの段で、計算機の上で走らせる中身。[学習の中で3人のflopを解く形](../leaf3-d-20261123/README.md)の`job_k1.sh`の写しに、`--l1-leaf3-d-own`と、前の組の決め方・foldした席の札の模型をoffにする指定を足した |
| `results/main.md`、`deep.md`、`sweep.md` | 確かめ2、3、5の表 |
| `results/direct.md`、`holdout.md`、`buckets.md` | 1,176組の値との比べ（確かめ4、別のleafとflop、組の数） |
| `results/fine.md`、`dealt.md` | 組を細かくしたときの得、flopを配り直したときの値の変わり方 |

```bash
export CARGO_TARGET_DIR=E:/solvers-data/p2-verify/target
cargo build --release -p mw-preflop --example three_leaf
S=experiments/p2-verify-2026-11/leaf3-m3-20261129/scripts
TOOL=$CARGO_TARGET_DIR/release/examples/three_leaf.exe TABLES=E:/solvers-data/p2-verify/tables \
  OUT=E:/solvers-data/p2-verify/m3 JOBS=4 \
  B7="B7.toml b7-s1.profile.json" G="G.toml d.profile.json" W="W.toml L.profile.json" \
  bash $S/run_leaves.sh main deep sweep direct control holdout buckets fine dealt
python $S/m3_table.py --dir E:/solvers-data/p2-verify/m3 --stage main
```

- 6-max Cash Preflop Symmetric 20bb Benchの木は`examples/bench/6max_20bb.toml`で、解は測る道具をそろえる方策の`b7-s1`である。6-max Cash Preflop Symmetric 100bb Generalと6-max Tournament ICM Preflop Asymmetric General、その解はlocal-onlyである（木が外部の解に由来するため）。
- 出力のJSON（162本）はgit管理外である。表だけを`results/`に置いた。
- 1本の実行は、1 threadで19秒〜16分（中央は約90秒）、記憶は0.7〜1.2 GBだった。時間は、ほかの実行と同時に動かしたときの値である。手元のPC（記憶32 GB）では、同時に4〜6本までにした。
- 途中で道具を直したので、段によって使ったbuildが違う。`buckets`は今のcodeのbuildで、ほかの段は途中のbuildである。後のbuildで変わったのは、表に入れる値（2つを混ぜた値）とflopの配り直しだけで、どちらも既定はoffである。表の「2つを混ぜた値」は、どの段でも、出力の共有の戦略の値と得から`m3_table.py`で計算している。

## 状態

- 2026-11-29：計画と読み方を書いた。指摘を直し、診断を足した。
- 2026-11-29：手元の段（確かめ1〜5、別のleafとflopでの確かめ、組の数の比べ）を終えた。
- 2026-12-03：判断「物差しの整理の後の手」でcloudの段が承認された。起動前の計画と読み方を書いた。
- 2026-12-03：起動し、300 iterationの後でSpotとして回収された。保存した状態を読めない不具合を直し、初めから解き直した（[経過](#経過)）。
- 2026-12-04：解き終え、`g-d`と比べた（[結果](#結果)）。callの値の基準は改善し、残りの3つは変わらなかった。値の差の大半は残った。
