# P1(HU Postflop)ソルバー改善案の調査

調査日: 2026-11-10。対象は branch `goal/efficiency-2026-10-08` と、未 merge の `hu-postflop-speedup` の記録。採否を決めた計画ではなく、提案の一覧(`docs/research/` の扱い)。

## 要約

改善案を 38 個挙げました。P1 は既に細かく最適化されていて、1 反復の CPU 最適化と DCFR の変種は、記録上ほぼ試し終えています。残る大きな余地は 4 つです。river の平均戦略を持たないことによる記憶の削減、到達しない線の戦略の質、木(bet size)を選ぶ道具、GPU です。

対象は branch `goal/efficiency-2026-10-08` の P1(HU Postflop)です。未 merge の `hu-postflop-speedup`、`p1-iters`、`p1-kernel`、`p1-spill` の記録も読みました。コードは変えていません。

| 順位 | 内容 | 番号 | 理由 |
| --- | --- | --- | --- |
| 1 | 実装の前に測る | B1 の混成 profile の評価、storage の street 別の内訳、A3 の相手 reach の分布、E5 の BR 利得の内訳、A7 の閾値、A2 の予測 1/3 | 使い捨ての計測で済み、下の案の採否が決まる |
| 2 | 記憶を減らす | B1、B3、B4 | river の平均戦略をやめると、f32 で約半分になる見込み(推測)。i16 系の床の問題も一緒に扱える |
| 3 | 到達しない線の質 | E3、E1、E2、E4 | 相手の reach が 0 の部分木は更新を省いていて、そこの戦略は収束していない。Exploitability には現れない |
| 4 | 木を選ぶ道具 | D4、D1、D3、D2 | 木を絞ると時間が 5.4 分の 1 になった実績がある。どの size を残すかを測る手段がまだ無い |
| 5 | 安い算法の実験 | A1、A2、A3 | 未試験で試作が小さい。当たれば反復数が減る |
| 6 | 判断が要る大きい案 | C1(GPU)、E6・E7(bunching)、C2(他の CPU での再測定) | 投資が大きいか、過去の決定や受入条件に触れる |

各案の「見込み」は、リポジトリの記録と文献からの推定です。測っていないものは未測定、私の推定は推測と書きました。既に試した案と、過去の決定に触れる案は、末尾の 2 つの節に分けています。

## 前提: 現在の P1 と測定済みの位置

対象は branch `goal/efficiency-2026-10-08` の P1 と、まだ merge されていない branch `hu-postflop-speedup` の実験記録です。数値はすべて repo の記録から引いています。

### 現在の構成

| 項目 | 現在の実装 |
| --- | --- |
| 計算 | 席ごとに重みが 0 でない手だけを並べた vector CFR。既定は DCFR(α 1.25、β 0.5、γ 4、決定 PF7)で、2 人を交互に更新する。CFR の計算は f32、評価は f64(PF5、PF6) |
| 併合 | turn と river の配り方を suit の同型で併合するだけ。card の抽象化はしない |
| storage | 既定 `auto` は f32 か i16-f32avg を選ぶ。i16 は自動では選ばない(PF11)。1 要素あたり f32 は 8 byte、i16-f32avg は 6 byte、i16 は 4 byte |
| 並列 | Rayon で chance と action を並列に処理する。terminal は 3 段の batch と 8 lane の kernel(T25、T26)。SIMD の命令を直接書いた箇所はなく、自動ベクトル化に任せている |
| 評価 | 全手の best response で exploitability を厳密に出す。間隔は `check_every = "auto"`(PF10)。1 回の評価は約 1.7 iteration 分 |
| 出力 | `.sol` は full と `no-rivers` の 2 種。`no-rivers` は river を開いた時に解き直す |
| 利用者モデル | lock、soft lock、incentive、頻度目標。上流を固定した部分木の solve(`freeze_upstream`、PF12) |

### 測定済みの位置

| 項目 | 測定値 | 出どころ |
| --- | --- | --- |
| 0.1% pot までの時間(32 thread) | flop_srp は 389 iteration で 53.6 秒(f32、3.70 GiB)。flop_3bp は 17.8 秒、flop_4bp は 1.4 秒 | `docs/plans/p1-efficiency.jp.md` |
| 木を絞った効果 | 従来の同梱 flop_srp に比べ、時間が 5.4 倍短く、peak が 6.7 倍小さい | `templates-20261009` |
| postflop-solver との比較(同じ木) | 0.05% pot までの時間が 0.28〜0.48 倍。反復数が 0.36〜0.74 倍、1 反復が 0.61〜0.77 倍 | `pfs-compare-20261009` |
| 時間の内訳(Flop1、32 thread、T26 の後) | terminal の lane kernel 50.5%、`cfr_pass` 19.9%、regret matching 18.2% | `docs/research/2026-10-08-p1-t26-improvements.jp.md` |
| thread の伸び | 16 core の機械で 16 thread が 13.7 倍、SMT を含む 32 thread が 16.4 倍 | `docs/plans/p1-performance.jp.md` |
| 戦略和の更新 | 丸ごと省いても 1 反復は 7〜9% しか縮まない。更新側 node の要素の 58〜81% は自分の手の reach が 0 | `speedup-20261009`、`p1-performance.jp.md` |
| 相手の reach が全部 0 の terminal | 300 iteration の時点で 22%(Flop 1 size)。これを飛ばす T5 で 0.1% まで 5〜8% 速くなった | `dead-subtree-20261007` |
| storage ごとの下限 | i16 は 0.02〜0.09% pot で止まるか悪化する。i16-f32avg は 0.005〜0.03% まで下がる | `storage-floor-20261029` |
| 0.1% で止めた解どうしの差 | root の EV の差は 0.002 BB 以下。到達しない node を含めた手ごとの EV の差は最大で約 196 BB | `storage-floor-20261029` |
| 部分木の solve(PF12) | 深い 1 node の解き直しが 54 秒から 0.057 秒 | `docs/plans/p1-efficiency.jp.md` |
| `.sol` | 値の block が payload の 46%。zstd の level を上げても 1.2% しか縮まない | `speedup-20261009` |

この位置から読めることは 3 つあります。CPU 上の 1 反復の最適化は、試した案の大半が受入機で差なしか悪化で、ほぼ出尽くしています。DCFR の変種の入れ替えも試し済みで、既定が最良でした。一方で、root の値はよく合うのに到達しない線の値は大きくぶれる、river が記憶の大半を占めるはず(未測定)、木の選び方は利用者任せ、という 3 点は手付かずです。

## 改善策 A: 反復数を減らす

DCFR の係数、PDCFR+、PCFR+、手番の入れ替えなどは試し済みで、既定の DCFR が最良でした(「既に試して採らなかった案」を参照)。ここには未試行のものだけを並べます。

| 番号 | 改善策 | 根拠 | 見込みと注意 |
| --- | --- | --- | --- |
| A1 | 更新した直後の戦略で、親へ返す値を計算し直す(Instant update) | Instant CFR の論文。CFR、CFR+、DCFR のどれに足しても収束が速くなり、DeepStack 由来の HUNL subgame で実験している。追加の記憶は要らない | 更新する node で regret matching が 1 回増える。regret matching は 1 反復の 18.2% なので、1 反復が 1 割前後遅くなる見込み(推定)。反復数がそれ以上減るかは未試行。試作は小さい |
| A2 | 予測の重みを 1/3 に縮めた PDCFR+ | APCFR+ の論文。予測をそのまま使う PCFR+ は予測が外れると不安定になる。重みを縮めた APDCFR+ は HUNL subgame で DCFR を上回ったと報告している | T11 の PDCFR+ は Turn で 730 から 1,760 iteration に悪化した。原因が予測の効かせすぎなら直る可能性がある。試作の patch が `dcfr-pdcfr-20261007` に残っているので、係数を変えるだけで試せる。予測用の領域の分だけ記憶が増える |
| A3 | 相手がほとんど来ない部分木の更新を、まとめて後回しにする | Lazy-CFR。到達確率の累積がしきい値を超えるまで部分木を訪れず、まとめて更新しても regret の上界が保てる | T5 は相手の reach が厳密に 0 の時だけ飛ばす(22%)。これを 0 に近い部分木まで広げる案。不採用の RBP(刈れる仕事が最大約 25%)とは別で、行動の regret ではなく到達確率で決める。DCFR の割引と交互更新に合わせた設計が要り、論文の実験は Leduc だけ。先に「相手の reach の合計が小さい terminal の割合」を数えれば見込みが分かる |
| A4 | 解きながら行動(bet size)を足す | SAEF(Brown と Sandholm、IJCAI 2015)。足した行動の regret を補う手順があり、理論の保証がある | 粗い木から始めて細かい木へ進める形になる。この repo では warm start 系がどれも得にならず、粗い木からの warm start は試作していない。論文の実験は連続 Leduc だけ |
| A5 | 前半の反復は runout の一部だけで回す(独自案) | 序盤の反復は割引でほぼ消えるので、粗い近似で足りるという見立て | 見込みは低い。省いた runout の regret をどう埋めるかに保証がない。同じ発想の「平均の最初の 32 反復を捨てる」は変化なしだった |
| A6 | BR の利得が集まる部分木だけ追加で回す | PF12 の部分木 solve が安い(深い 1 node で 0.057 秒)。上流を固定して局所だけ詰める | 上流が変わらないので、全体の exploitability が下がる保証はない。E5 の内訳を先に測り、利得が偏っている時だけ意味がある |
| A7 | 止めた後に小さい頻度を切り捨て、厳密な評価で良い方を採る | Ganzfried と Sandholm の purification と thresholding。切り捨てで exploitability が下がる例がある | 評価が厳密なので、悪化したら捨てられる。評価 1 回は約 1.7 反復分。下がる幅は未測定で、数 % 程度と推測 |
| A8 | 最後の反復がそのまま解になる算法 | RTCFR+、ExRM+、SPRM+。平均戦略の分の記憶が要らなくなる | 見込みは低い。RM+ と交互更新は 3×3 の行列でも最後の反復が収束しないと示されている。収束する変種は CFR への拡張も HUNL の実験もまだない |
| A9 | 一次法(EGT)に替える | Kroer らの EGT。Libratus の endgame で CFR の変種と競る速さと報告 | 見込みは低い。計算の中心を作り直す割に、DCFR を上回る報告はない。GPU 向きなので C1 と一緒に考える話 |

## 改善策 B: 記憶を減らす

| 番号 | 改善策 | 根拠 | 見込みと注意 |
| --- | --- | --- | --- |
| B1 | river の平均戦略を持たない | Pluribus は平均戦略を最初の betting round だけ持ち、後の round は現在の戦略を使った(Science の補足資料)。P1 なら、flop と turn は平均戦略、river は regret から出した現在の戦略という混成の profile を、厳密な BR で評価できる | river の要素が f32 で 8 から 4 byte、regret を i16 にすれば 2 byte になる。river が storage の 9 割以上を占めるなら、記憶がほぼ半分になる(1 つの turn node の下に最大 48 枚の river があることからの推測で、street 別の内訳は未測定)。戦略和の更新が消えるので、1 反復も最大 7〜9% 縮む。分からないのは DCFR の現在の戦略の質で、普通は平均より悪い。使い捨ての評価で混成 profile の exploitability を測れば、実装の前に成否が分かる。報告する exploitability の意味が変わるので、仕様の判断が要る |
| B2 | river の現在の戦略を間隔を空けて disk に書き、その平均を使う | Pluribus は後の round で、200 分ごとの snapshot の平均を使った | B1 の質が足りない時の補強。disk の量と書き出しの時間が増える(gtow_b の `.sol` は 6.4 GB で、書き出しに約 45 秒) |
| B3 | street ごとに精度を変える(river は i16 系、flop と turn は f32) | `storage-floor-20261029` の記録が代案として挙げている。flop と turn の node は数が少なく、f32 にしても記憶はほとんど増えない | 下限が f32 に近づくかは未測定。PF11(auto は i16 を選ばない)には触れず、選択肢を足すだけにできる |
| B4 | 停滞の診断と自動停止 | 同じ記録が挙げている。i16 は下限に達した後に悪化する(river_srp で最小 0.012% から最終 0.081%) | 最良の時点で止めれば、i16 を選んだ利用者が損をしない。評価の間隔に左右される |
| B5 | node の中で、suit が対称な手を併合する | board の suit が 2 種以下なら、board にない suit の入れ替えで手が重なる | 小さい。5 枚の board が 2 suit 以下になる確率は約 14.8% で、flop が rainbow なら効かない。range の重みも対称な時に限る |
| B6 | storage を disk に逃がす(out-of-core) | river の部分木は chance ごとに独立なので、まとめて読み書きできる | 1 反復が 10 倍以上遅くなると推測。記憶に収まらない木を時間をかけて解く用途に限る |
| B7 | `.sol` から値の block を外し、開いた時に計算する | 値の block は payload の 46%。評価は約 1.7 反復分 | 値の block を solve 中に disk へ逃がす案は不採用だったが、これは保存しない案で別のもの。開く時に待ちが出る |
| B8 | 刈った部分木の記憶を解放する | Best-response pruning(Brown と Sandholm)は、刈った枝の記憶を捨てても収束を保つ | 見込みは低い。RBP の調査で刈れる仕事は最大約 25% で、DCFR では刈った行動がすぐ戻る |

## 改善策 C: 1 反復を速くする

CPU 上の細かい最適化は出尽くしています。残るのは GPU と、判定の条件を変えた測り直しです。

| 番号 | 改善策 | 根拠 | 見込みと注意 |
| --- | --- | --- | --- |
| C1 | GPU で terminal の kernel を回す | GPU-CFR(2026)は turn の subgame(83,040 infoset)で 1 反復 0.397 ms、既存の GPU 実装の 29.8〜80.4 倍と報告。DEEPFOLD は RTX 5090 で典型的な flop を約 8 秒と公表。P1 の時間の 50.5% は terminal の lane kernel で、計算の形が規則的 | 公表値は小さい木か、条件の書かれていない宣伝で、P1 の木(数 GiB)での比較はない。VRAM に収まる木が限られる。GPU-CFR は 20 回中 4 回、加算の順序の違いで発散したと報告しており、「thread 数によらず bit 一致」という受入条件と衝突する。まず river の lane kernel だけを GPU で測る小さい試作から。配布の形に関わるので判断が要る |
| C2 | 不採用にした kernel を、SMT のない配布先の CPU で測り直す | T17 と T18 は 1 thread と 16 thread では 5〜6% 速かったが、受入機の 32 thread で差が出ず不採用になった | 利用者の機械は受入機と違う。ただし「速度は受入機の 16 と 32 thread の組で判定する」という 2026-10-08 の決定に触れる |
| C3 | 小さい木を多数解く時に、木ごとに並列にする | 小さい木は thread を増やしても伸びない(Turn の木で 1 反復が 16 thread 0.109 秒、32 thread 0.121 秒) | 木の中の並列ではなく、board や木をまたいだ並列にする。多数の board を集計する用途(F1)で効く |
| C4 | 現在の戦略を cache する | regret matching は 1 反復の 18.2% | 見込みは低い。記憶が増え、memory の帯域が律速の受入機では遅くなる可能性が高い。同じ node で regret matching を複数回計算しているかは、コードで確かめていない |
| C5 | 32 thread を超える機械での調整 | 記録は 32 thread まで。GPU-CFR の論文は、CPU 実装の伸びが 8 thread 前後で頭打ちになると報告 | 未測定。配布先に 64 thread 以上が多いなら測る価値がある |

## 改善策 D: 木と bet size を選ぶ道具

木を絞ると時間が 5.4 倍縮みました。どの size を残すかは今は利用者任せで、ここが一番大きい余地です。

| 番号 | 改善策 | 根拠 | 見込みと注意 |
| --- | --- | --- | --- |
| D1 | 木にない size の得を測る | 上流を固定した部分木の solve(PF12)を使えば、ある node に size を 1 つ足した時の EV の増え方を厳密に出せる | 「この size を足すと何 BB 得か」を数字で出せる。相手の応答も解き直すので、単純な BR より正しい。足す前後で部分木の形が違うので、部分木を差し替える仕組みが要る |
| D2 | node ごとに size を自動で選ぶ | GTO Wizard の Dynamic Sizing 2.0。行動の組ごとに小さい木を解き、EV の損が一番小さい組を選ぶ(最大で bet 3 種、raise 2 種) | GTO Wizard は先の street を NN で近似するが、P1 は ML の近似を製品の範囲外にしている。厳密に解ける river と turn の node に限れば、同じ手順が使える。flop は時間がかかる |
| D3 | 粗い木の解の一部を、細かい木で安全に解き直す | CFR-D と safe subgame solving。保存した手ごとの EV を相手の「降りる値」として使えば、解き直した戦略が元より悪くならない保証がある | `freeze_upstream` は上流を固定するだけで、この保証はない。新しい種類の terminal が要る。粗い木で全体を解き、見たい line だけ細かくする使い方ができる |
| D4 | 使われない size を外した木を提案する | 解いた後に、size の規則ごとの使用頻度を到達確率で重み付けして集計する。外した木を解き直して EV の差を示す | 一番安い。集計は今の出力から作れ、解き直しは既存の機能。木を絞って 5.4 倍縮めた時と同じ作業を、道具にする |
| D5 | size を連続の変数として最適化する | Regret transfer(Brown と Sandholm、AAAI 2014)。size を少し動かした時に regret を引き継ぐ | 研究寄り。D1 と D2 で足りるなら不要 |

## 改善策 E: 解の質と指標

exploitability は root から見た値で、到達しない線の戦略については何も言いません。0.1% で止めた解どうしで、手ごとの EV が最大で約 196 BB 違ったのがその表れです。

| 番号 | 改善策 | 根拠 | 見込みと注意 |
| --- | --- | --- | --- |
| E1 | 全 node で、各行動に小さい最低確率を課す(手の震え) | Behaviorally-constrained CFR(Farina ら)。Nash 均衡は到達しない線で何も保証しないが、最低確率を課すと全ての線が意味を持つ。収束の速さは同程度と報告 | 既存の soft lock を全 node にかければ試作できる。相手の reach が 0 にならなくなるので、T5 の 5〜8% を失う。解くゲームが変わるので仕様の判断が要る。評価は元のゲームで厳密にできる |
| E2 | QRE 型の正則化 | GTO Wizard は 2025 年 4 月に QRE へ切り替え、到達しない線(ghost line)の戦略が良くなったと公表。flop の平均の exploitability は 0.21% から 0.12% pot まで下がったとしている。算法としては RTCFR+ の系統が近い | 公表は紹介記事で、算法の詳細はない。RTCFR+ は HUNL の実験がなく、係数の決め方が未解決。P2 では QRE の prior を試して不採用にしている |
| E3 | 到達しない線を開いた時に、親の行動を取ったと仮定して部分木を解く | PioSOLVER は 3.12 から、ほぼ到達しない線を丸ごと解き直す(公式 FAQ) | 一番安い。lock と `freeze_upstream` で今でも手作業でできるので、viewer から自動で呼ぶだけ。E1 や E2 と違い、元の解は変えない |
| E4 | 到達確率で重み付けした、局所の収束指標 | 戦略の変化量や、行動間の EV の差を node ごとに出す | 「この node の戦略は信用できるか」を示せる。flop と turn の node だけなら安い |
| E5 | BR の利得を street と line ごとに分ける | 厳密な BR は node ごとの値を既に計算している | 実装は集計だけ。A6、B3、E1 の見込みを決める測定になる |
| E6 | bunching の一次の効果を測る(独自案) | fold した人の range から card ごとの残り確率を出し、range の重みと runout の確率に掛ける。反復ごとの費用は増えない | P1 の仕様は bunching を計算しないとしており、P2 の U1 も非考慮。効果の大きさを知るための測定で、P2 の fold range が要る |
| E7 | bunching を厳密に入れる | postflop-solver は fold した 4 人までの bunching を扱うが、大幅に遅くなると README に書いている | terminal の評価が手の数の 2 乗になる。E6 で効果が大きいと分かった時だけ。判断が要る |

## 改善策 F: 機能

| 番号 | 改善策 | 根拠 | 見込みと注意 |
| --- | --- | --- | --- |
| F1 | runout ごとの集計 | PioSOLVER の aggregation report、DEEPFOLD の Runout Report | P1 の `report` は root だけを集計する。turn と river の card ごとの頻度と EV を出すのは、集計だけで済む |
| F2 | 丸めた戦略や簡略化した戦略の厳密な評価 | PioSOLVER は rounding の機能を持つ。P1 の BR は任意の戦略を評価できる | CLI の `evaluate` は P2 専用で、P1 にはない。「頻度を 25% 刻みに丸めたら何 % pot 失うか」を出せる。A7 の土台にもなる |
| F3 | 統計から相手の profile を作る | GTOpen は player model を持つ。P1 には頻度目標がある | 複数の board にまたがる頻度目標が要る。GTOpen は数値を公表していない |
| F4 | trainer | PioSOLVER、GTO Wizard | 計算の改善ではない。製品の範囲の判断 |

## 他ソルバーの実装の比較

AGPL の 2 つ(postflop-solver、TexasSolver)は、README と公開の説明だけを読み、コードは読んでいません。

| ソルバー | 公開情報から分かる実装 | P1 との差 |
| --- | --- | --- |
| PioSOLVER | 小さい save、recalc、rounding、aggregation report、trainer、node lock。3.12 から到達しない線を解き直す | 算法の詳細は非公開。機能の面で F1、F2、E3 が先行している |
| GTO Wizard AI | flop だけを計算し、先の street は NN、river は厳密。Dynamic Sizing 2.0。2025 年 4 月から QRE | NN の近似は P1 の範囲外。D2 と E2 の出どころ |
| postflop-solver | DCFR(γ 3)、定期的な reset、suit 同型、16 bit 圧縮、bunching(4 人まで)。開発は停止 | 同じ木で P1 が 2.1〜3.6 倍速い(測定済み) |
| TexasSolver | README の比較は PioSOLVER 1.0 に対して 6 thread で 172 秒と 242 秒、記憶は 1,600 MB と 492 MB。GPU 版は「PioSolver の 10 倍」とだけ書く | 条件の詳細がなく、P1 とは比べられない |
| DEEPFOLD-SOLVER | CUDA の CFR。RTX 5090 で典型的な flop を約 8 秒(公表の目標は 2% 未満)。Runout Report | 精度の目標が P1 の 0.1% と違うので、そのままは比べられない。C1 の参考 |
| GTOpen | Rust。HU postflop の CFR、CPU と CUDA、player model | license の表記がなく、数値の公表もない |
| GTO+ | 今回は新しく調べていない | `docs/research/2026-10-28-nodelock-survey.jp.md` を参照 |

## 既に試して採らなかった案

同じ案をもう一度出さないための一覧です。結果は repo の記録の値です。

| 分類 | 案 | 結果 |
| --- | --- | --- |
| 算法 | PDCFR+(T11) | 0.1% まで Turn で 730 から 1,760 iteration、3-bet pot の Flop で 210 から 460 に悪化 |
| 算法 | PCFR+ | Turn で 1,770 iteration |
| 算法 | HS-DCFR、linear CFR、CFR+、vanilla | 実装済みで選べる。既定は DCFR(PF7) |
| 算法 | DCFR の係数の探索 | α 1.25、β 0.5、γ 4 を既定に決定(PF7) |
| 算法 | 4 の冪の反復での reset | f32 系では採らない(PF4) |
| 算法 | Regret-based pruning(2 版) | 刈れる仕事は最大約 25%。DCFR では刈った行動がすぐ戻り、どれも遅くなった |
| 算法 | MCCFR からの warm start | MC を 20,000 iteration 回しても 7.4% pot で、DCFR に引き継いでも得にならなかった |
| 算法 | 更新する手番を反復ごとに入れ替える | 0.1% までの反復数が 1.75〜2.5 倍 |
| 算法 | 平均の最初の 32 反復を捨てる | 変化なし |
| 算法 | lock を掛け直す時の warm start | 採らない(NL6) |
| 算法 | 粗い木からの warm start | 試作していない(A4 を参照) |
| 算法 | NormalHedge、Optimistic DCFR、DDCFR | 検討したが試作していない(文献の裏付けが弱いか、学習した係数を使うため) |
| kernel | 同順位 group を 1 回で走査(T8a) | 32 thread で最大 2.5%、1 thread で最大 8% 遅い |
| kernel | 累積器を 4 本に分ける(T17)、相手 reach の 0 の項を飛ばす(T18) | 1 と 16 thread では速いが、32 thread で 0.1% 到達が速くならず不採用(C2 を参照) |
| kernel | 1,326 要素の密配列(T24) | kernel 単体は速いが、実際の木では 1 反復が 32 thread で 1.12〜1.14 倍に遅くなった |
| kernel | storage 順の処理、0 埋めの省略、先読み | 受入機で 0.998〜1.024 倍で、速くならない |
| kernel | 戦略和の重み付け加算(遅延割引の代案) | 受入機で 1 反復が 1.025〜1.049 倍に遅くなった |
| kernel | lane への直接出力、packing の融合 | 速くならない |
| build | PGO | 速くならなかった |
| build | allocator の差し替え(mimalloc、jemalloc、glibc の調整) | 効果なし |
| build | AVX-512 の build | 5% 以上の一貫した改善がない |
| 出力 | 値の block を disk へ逃がす | 不採用 |
| 出力 | zstd の level を上げる | 1.2% しか縮まない |
| storage | 手の列ごとの指数(V2、V3) | 不採用(PF2 で別の方式に決定) |
| nodelock | 出力 block に f32 の正の regret を持つ | 遅くなった |

## 過去の決定と衝突する案

文献や他ソルバーにはありますが、利用者の決定や製品の定義と衝突する案です。決定を見直す時の材料として残します。改善策の表に入れたものは、番号を添えました。

| 案 | 衝突する決定 | 補足 |
| --- | --- | --- |
| i16 の確率的丸め | PF2(i16 の精度の対策は i16 の regret と f32 の戦略累積。確率的丸めは採らない) | 試作 V1 は要素あたり 4 byte で、River の下限が 0.0069%(f32 は 0.0060%)。試作では 1 反復が 1.5 倍。記憶だけ見れば一番小さい |
| 目標の精度に応じて auto が i16 系を選ぶ | PF11(2026-10-29 に維持) | B3 と B4 は選択肢と診断を足すだけで、auto の既定は変えない |
| 評価を f32 にする | PF5(評価は f64) |  |
| 戦略を u8 などに量子化して保存する | `.sol` v3 の決定(精度を落とす符号化は採らない) | 頻度の誤差は最大 0.39%、平均 0.05% |
| lock を掛け直す時の warm start | NL6 |  |
| chance sampling や MCCFR を戻す | 2026-10-13 に HU の chance-sampled driver を削除 |  |
| NN による depth-limited solving、非可逆な card や bet の抽象化 | 製品の定義(D4、D8) | GTO Wizard の方式。D2 は厳密に解ける範囲に限って書いた |
| multiway の postflop、PKO、street の途中からの開始 | 製品の範囲(D4、D8) |  |
| Restricted Nash Response | nodelock の計画の範囲外 |  |
| bit 一致しない並列、GPU の非決定性 | 受入条件(thread 数によらず bit 一致) | C1。この条件の扱いを決めてから |
| 受入機以外の速度で採用を決める | 2026-10-08 の決定(受入機の 16 と 32 thread の組で判定) | C2 |
| bunching | P1 の仕様(計算しない)、P2 の U1 | E6 は測定だけ。E7 は判断が要る |
| 手の震え、QRE | 解くゲームが変わる(仕様の変更) | E1、E2。評価は元のゲームで厳密にできる |
| river の平均戦略を持たない | 報告する exploitability の対象が平均戦略でなくなる(仕様の変更) | B1。混成 profile そのものを厳密に評価するので、数字の正しさは保てる |

## 出典

### repo の記録

branch `goal/efficiency-2026-10-08` から読んだものです。

- `docs/plans/p1-efficiency.jp.md`、`docs/plans/p1-performance.jp.md`、`docs/plans/p1-nodelock.jp.md`
- `docs/research/2026-10-08-p1-t26-improvements.jp.md`、`docs/research/2026-10-28-nodelock-survey.jp.md`
- `docs/hu-postflop.jp.md`、`docs/products.jp.md`、`docs/status.jp.md`、`docs/nlh-input-v1.jp.md`、`docs/cli-reference.jp.md`、`AGENTS.md`、`CHANGELOG.md`
- `experiments/p1-efficiency-2026-10/` の `rejected-20261009`、`pfs-compare-20261009`、`templates-20261009`、`storage-floor-20261029`、`nodelock-perf-20261029`
- `experiments/p1-perf-2026-10/` の `i16-precision-20261007`、`dcfr-pdcfr-20261007`、`convergence-20261007`、`dead-subtree-20261007`

branch `hu-postflop-speedup`(未 merge)から読んだものです。

- `experiments/p1-efficiency-2026-10/` の `iter-research-20261009`、`kernel-ops-20261009`、`speedup-20261009`
- `docs/plans/p1-efficiency.jp.md` の差分(`.sol` v3 の決定など)

### 文献

- [Instant CFR](https://realworld-sdm.github.io/paper/27.pdf)(A1)
- [APCFR+ と SAPCFR+](https://arxiv.org/pdf/2503.12770)(A2)
- [Lazy-CFR](https://arxiv.org/pdf/1810.04433)(A3)
- [Simultaneous Abstraction and Equilibrium Finding](https://www.noambrown.com/papers/15-IJCAI-Simultaneous.pdf)(A4)
- [Strategy purification and thresholding](https://ifaamas.csc.liv.ac.uk/Proceedings/aamas2012/papers/3E_4.pdf)(A7)
- [RTCFR+](https://arxiv.org/abs/2308.11256v2)、[Regret Matching+ の最後の反復の収束](https://www.mit.edu/~gfarina/2025/iclr25_rm_lastiterate/iclr25_rm_lastiterate.pdf)(A8、E2)
- [EGT](https://arxiv.org/pdf/1810.03063)(A9)
- [Pluribus の補足資料](https://www.noambrown.com/papers/19-Science-Superhuman_Supp.pdf)(B1、B2)
- [Best-response pruning](https://arxiv.org/pdf/1609.03234)(B8)
- [GPU-CFR](https://arxiv.org/html/2609.11923v1)、[Kim と Sandholm の GPU CFR](https://arxiv.org/html/2605.14277v1)、[Real-Time Parallel CFR](https://arxiv.org/abs/2605.19928)(C1、C5)
- [Safe and Nested Subgame Solving](https://arxiv.org/abs/1705.02955)、[CFR-D](https://arxiv.org/pdf/1303.4441)(D3)
- [Regret Transfer and Parameter Optimization](https://ojs.aaai.org/index.php/AAAI/article/view/8832)(D5)
- [Behaviorally-constrained CFR](https://arxiv.org/pdf/1711.03441)(E1)

### 他ソルバーの公開情報

- GTO Wizard: [Dynamic Sizing 2.0](https://blog.gtowizard.com/introducing_dynamic_sizing_2/)、[AI benchmarks](https://blog.gtowizard.com/gto-wizard-ai-benchmarks/)、QRE の告知(Reddit の r/Poker_Theory への投稿を mirror で読んだ)
- PioSOLVER: [feature overview](https://piosolver.com/docs/feature_overview/)、[FAQ](https://piosolver.com/docs/faq/gto_concept/)
- [postflop-solver の README](https://github.com/b-inary/postflop-solver)、[TexasSolver の README](https://github.com/bupticybee/TexasSolver)、[TexasSolver の GPU 版のページ](https://bupticybee.github.io/texassolver_gpu_page)
- [DEEPFOLD-SOLVER](https://deepfold.co/en/solver)、[GTOpen](https://github.com/MatthewPDingle/GTOpen)

### 確認できなかったもの

- 本文を開かず、検索結果の要約と既知の内容から書いたもの: CFR-D、Best-response pruning、Regret transfer、purification の 4 本。
- 開けなかったもの: RTCFR の NTU 版 PDF(arXiv 版で代用)、2+2 の TexasSolver GPU の thread、pokerstrategy.com の GPU solver の thread、EGT の project page(arXiv の要約で代用)。
- 見つからなかったもの: GTO Wizard の QRE の公式 blog 記事、PioSOLVER の「小さい save の解き直し」の記事。
- GTO Wizard の解や数値を含む local-only の notes は読んでいません。
- この文書の「推定」「推測」「未測定」と書いた箇所は、記録にも文献にも裏付けがありません。特に B1 の「river が storage の 9 割以上」と、A1 の 1 反復の増え方は、実装の前に測る必要があります。
- コードの変更と計算の実行はしていません。
