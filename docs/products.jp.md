# 製品定義: NLH HU Postflop Solver / NLH Multiway Preflop Solver

更新: **2026-12-10**。本書は製品の目的・範囲・品質・到達段階の正本である。

2026-10-04の利用者決定により、旧ロードマップ（全variant対応・ML高速近似・Nodelock/相手profile、R0〜R7）を
破棄し、本リポジトリを**共通のInput形式を共有する2製品**として再構築する。旧状態はgit tag
`archive/pre-two-products-2026-10-04`で参照できる。作業状態は[Linear](status.jp.md)、
再構築の手順と目標構成は[再構築計画](plans/two-product-restructure.jp.md)、
共通Input形式は[`solvers.nlh/v1`規範](nlh-input-v1.jp.md)を参照する。

公開契約は[共通Input規範](nlh-input-v1.jp.md)、[P1規範](hu-postflop.jp.md)、[P2規範](mw-preflop.jp.md)に従う。
未対応の挙動は各規範の実装境界に記す。公開入力は`solvers.nlh/v1`だけである。

## 1. 利用者決定（2026-10-04）

| ID | 決定 |
|---|---|
| D1 | 製品は **P1: NLH HU Postflop Solver** と **P2: NLH Multiway Preflop Solver** の2つ。共通のInput形式を共有し、それぞれ独立に品質・性能を高める |
| D2 | 既存コードは2製品を前提とした新構成へ再構築する。検証済みの部品だけをレビューして移植し、それ以外はmainから削除する。旧状態はgit tagで残す |
| D3 | 共通Inputは、卓構成（人数・position・stack・blind/ante）、経済条件（rake/ICM）、range、ベット木の文法、単位（BB）を共有するゲーム記述とする。P1の開始局面はPreflop lineとboardで指定し、pot・stack・aggressorを導出する。P2の解からP1の入力を生成する製品間連携を持つ |
| D4 | 旧目標のうち **ICM（トーナメント）** と **GUI/daemon** を引き継ぐ。Nodelock、相手profile、ML高速近似、他variant、Multiway Postflop、PKOは対象外（Nodelockと相手profileはD8でP1に限り対象へ戻した） |
| D5 | P2はPreflop trunkとPostflop leaf modelを用いる。品質の保証は別途検証し、方式の選択を全spotの品質認定と混同しない（[再設計計画](plans/p2-method-redesign.jp.md)） |
| D6 | 共通Inputの細部（停止目標・木の既定、lineの表記、straddle、旧configの変換、P1のメモリ上限）は[Input規範](nlh-input-v1.jp.md)付録Aの決定に従う |
| D7 | （2026-10-13）最初の配布はP1だけをOSS（MIT OR Apache-2.0）としてGitHub Releaseで公開する。対象はWindows・Linux・macOSのビルド済みbinary（`solvers`・`solversd`・Web GUI）で、installerは作らない。P2とderiveは配布物に含めない。リポジトリからP2を削除するものではない。手順は[配布計画](plans/release-v0.1.jp.md) |
| D8 | （2026-10-28）P1に限り **Nodelock** と **相手profile** を対象へ戻す。combo単位・hand category単位のlock（全体・部分・ソフト）、action価値へのincentive、集計頻度の目標を提供する。配布v0.1.0には含めず、後の配布（配布v0.2.0）で含める。決定と段階は[P1 Nodelock・相手profile計画](plans/p1-nodelock.jp.md) |
| D9 | （2026-12-10）P2とderiveを配布に含める。範囲は広く取り、2〜9人の卓、3人以上が残るflopの扱いの直し（[P2方式の再設計計画](plans/p2-method-redesign.jp.md)のP2D2の改訂）、旧方式の削除を済ませてから出す。D7の「P2とderiveは配布物に含めない」は、この配布には当てはめない。v0.1.0・v0.2.0の範囲は変えない。決定と手順は[P2を含む配布の計画](plans/release-preflop.jp.md) |

対象外とした項目は、新しい利用者決定なしに設計・実装へ戻さない。

## 2. 全体像

```mermaid
flowchart LR
    I["共通Input solvers.nlh/v1<br/>table / economics / spot / ranges / tree"] --> R{"spotから製品を決定"}
    R -->|"Preflop root"| P2["P2: Multiway Preflop<br/>trunkとleaf modelによる近似解"]
    R -->|"line + board、2人が残る"| P1["P1: HU Postflop<br/>厳密vector CFR"]
    P2 -->|"derive: line + boardのrangeを生成"| I
    P1 --> A["run directory・成果物"]
    P2 --> A
    A --> U["CLI solvers / daemon solversd / Web GUI"]
```

## 3. 共通部分

### 3.1 共通Input

- schemaは`solvers.nlh/v1`の1つ。ゲームの記述（`[table]` `[economics]` `[spot]` `[ranges]` `[tree]`）は
  両製品で同じ意味を持つ。計算の設定（`[solver]` `[output]`）は製品ごと、`[run]`は共通の運用設定。
- 製品はspotから決まり、利用者は製品名を書かない。boardなし → P2、boardありでPreflopを2人が通過 → P1、
  それ以外（Multiway Postflop等）は明示error。
- 卓は2〜9人で、position別のstack、SB・ante・BB ante、live straddle（re-straddleの連続を含む）を書ける。
- chip量は数値・`Nbb`でBB、`Nc`で正確なchip数を指定する。内部は整数chipで、`table.bb_chips`（既定1000）が1 BBあたりのchip数を定める。BBの額は`table.chip_rounding`で丸める。旧P1の`min_bet`は廃止する。
- P1の開始局面に至るlineは`BTN r2.5, BB c`のようにpositionとactionを書く形式を受け、foldは書かない。額はBBまたはchipで指定できる。
- strict・冪等・自己完結。配布版では、未知key、他製品専用key、廃止keyを新しい入力に書くとerrorになる。
  1.0.0で外したkeyを含む保存済みrunは、保存された値で読み込める。正規化した実効configを
  `run.toml`へ保存し、外部fileは本文をinline化する。cache pathはconfigに書かない。

### 3.2 製品間連携（derive）

P2の完了runと、Preflop line・boardを指定してP1のInputを生成する。手に残る2人のrangeは、
P2の平均戦略をlineに沿って適用したcombo weightとし、未訪問のclassはweight 0として警告する。
table・economics・treeを引き継ぎ、P1用のtreeと計算設定は別の設定fileから差し替えられる。
生成物は通常のInputファイル（自己完結）として保存する。出所（run id、solution hash、line、board）は
`[meta]`に記録する。lineがP2の木に存在しないsizeを含む場合は近似せずerrorにする。

### 3.3 アプリケーション

- **CLI `solvers`**: 入力の検証・正規化、solve/resume、監視、照会（export/compare/report/inspect/evaluate）、derive。
- **daemon `solversd`**: CLIを子プロセスとして起動するjob queue、HTTP API、token/TLS。
- **Web GUI**: daemonのclient。共通Inputの編集（Setup）、run一覧と進捗、両製品の結果閲覧。
- run directory（`run.toml`、`manifest.json`、`events.jsonl`、`progress.jsonl`、`run.json`）は両製品で共通。
  checkpointとsolutionの形式は製品ごと。

### 3.4 EVの基準

chip EVの単位はBBである。P1はspot開始時点を基準とする。P1の値は「potから持ち帰る額 − 開始後の追加投入額」と一致し、
PioSOLVER・GTO Wizardと同じ基準で、全seatの和は `開始pot − E[rake]` になる。
P2はforced bet（blindとante）を出す前のhand開始stackを基準とし、全seatの和は、定義の上では `−E[rake]` になる
（`bunching = true`の近似では、和はこの値からわずかにずれる）。
ICMの賞金utilityの基準は[P1規範](hu-postflop.jp.md)と[P2規範](mw-preflop.jp.md)を参照する。

## 4. P1: NLH HU Postflop Solver

**目的**: 2〜9人卓のどのPreflop進行からでも、2人がFlop・Turn・Riverへ進んだNLHの局面を、
指定したベット木の有限ゲームとして厳密に解き、戦略・hand別EV・Exploitabilityを返す。

| 項目 | 内容 |
|---|---|
| 計算 | 1,326 comboのvector CFR（既定DCFR）。card abstractionなし、suit同型の厳密な併合だけを使う。全BRでExploitabilityを計算 |
| 経済 | cash chipEV（rakeあり/なし）、tournament ICM（卓の全員のstack＋卓外field） |
| 入力 | 共通Input。spotはline＋board（Flop/Turn/River開始）。手に残る2人のrangeは必須 |
| 出力 | 全action nodeの平均戦略とhand別EV、Exploitability、node照会（戦略・EV・range・equity）、複数board集計、2解の比較 |
| 利用者モデル | Nodelock（combo・hand category、全体・部分・ソフト）、incentive、集計頻度の目標（D8、段階S6） |
| 対象外 | 3人以上のPostflop、lossyなcard/bet抽象化、ML近似、street途中からの開始（v1） |

### 品質

- 各seatの最適応答利得を `g_i = BR_i(σ_-i) − u_i(σ)`、`NashConv = g_0 + g_1` とする。
- **零和**（rakeなしchipEV）では `exploitability = NashConv / 2` とし、開始pot（BB）に対する%でも報告する。
  停止目標もこの量で指定する。
- **一般和**（rakeあり、ICM）ではseat別 `g_i` と `NashConv` を報告し、零和のexploitabilityとは呼ばない。
  補助表示の `NashConv / 2` は収束保証を伴わない。prize utilityをchip potで割った%は出さない。
- 解いたものは指定した木・rangeの有限ゲームであり、木にないsizeへの逸脱は評価していない。
- 正当性の根拠: 凍結した独立oracle（`cfr-ref`）との差分試験、保存後の値と保存前評価の一致、
  GTO Wizard既存解との同条件比較。比較に使う参照は[HU Postflop参照候補](plans/hu-postflop-validation/README.md)の24件から選んだFlop開始の6件。
  条件（range・全後続menu・rake徴収条件・EV基準）の一致を確認するまで、外部との差を合否に使わない。

## 5. P2: NLH Multiway Preflop Solver

**目的**: 2〜9人のNLH卓について、Postflopを内部で近似しながらPreflop戦略を計算する。cashとtournament ICMを扱う。

計算は、Preflopの木を解き、Flopから先を近似で扱う。詳細と品質上の制約は[P2規範](mw-preflop.jp.md)を参照する。

| 項目 | 内容 |
|---|---|
| 計算 | 169 classのPreflop DCFRと、card abstractionを使う2人のPostflop（Preflopと一緒に学習する）。3人でFlopへ進む地点の値は、既定では3人のPostflopの木を解いて求める。4人以上はcheckdownの値を使う |
| 経済 | cash chipEV（rakeあり/なし、side pot）、tournament ICM（卓＋卓外field、最大10,000人） |
| 入力 | 共通Input。spotはPreflop root（v1）。rangeは省略時random。`[solver]`でPostflopの近似と停止条件などを設定 |
| 出力 | Preflopの平均戦略（169 class）、手番の席のclass別・action別の値（`[output] action_ev = false`で省ける）、最終評価の指標、export、P1へのderive |
| 対象外 | Postflop戦略の提供（P1へderiveする）、Multiway Postflop、ML近似 |

### 品質

主指標は、Flopから先を固定したうえで、各席がPreflopの戦略だけを最善に変えたときに増える利得`g_i`と、その和`NashConv = Σ g_i`である。停止目標は`NashConv / 席数`に適用するが、2人の零和gameではないので、これをexploitabilityとは呼ばない。`held`と`auxiliary`は補助指標である（[P2規範第3節](mw-preflop.jp.md#3-評価と品質の意味)）。

- 3人以上の結果は近似でありNash/GTO保証はない。2人でもcard abstractionを含むため元ゲームの厳密解とは扱わない。
- 抽象化、有限tree、samplingの誤差は停止指標だけでは評価できず、pairの過小プレイも品質上の注意点である。
- 全Preflopの戦略品質は認定されていない。既存の小ゲーム・外部参照との比較を全spotへの保証とみなさない。

## 6. 到達段階

| 段階 | 到達条件 |
|---|---|
| **S1 再構築** | 新workspaceで両製品が共通Inputからvalidate/solve/resume/export/監視でき、削除した機能を除き旧v1 familyの対応機能と同等。旧family schemaは移行先を示すerrorで拒否する。daemonが新Inputを受け付ける。手順は[再構築計画](plans/two-product-restructure.jp.md)のM0〜M7 |
| **S2 製品間連携** | P2の解からderiveしたInputをP1で解ける。line・size・range・table条件の不一致を明示errorにする（計画のM8） |
| **S3 P1の品質・性能** | 参照6件（Flop開始）の条件照合とfixture化、メモリ・時間の改善（Exploitabilityの目標は開始potの0.1%以下）。未マージの`codex/r1-hu-postflop`の成果（compact hand領域、action並列）は検証を経て移植可否を判断する |
| **S4 P2の方式決定・品質・性能** | 網羅的な調査と比較実験で計算方式と出力品質の保証を決め（D5）、その方式で実装・検証する。`.mwsol`契約の整合、性能改善。段階S4-0〜S4-5と完了条件は[P2方式の再設計計画](plans/p2-method-redesign.jp.md) |
| **S5 GUI** | daemon経由のWeb GUI（Setup・Runs・Results）を両製品で使える |
| **S6 P1 Nodelock・相手profile** | lock・incentive・頻度目標をP1の厳密vector CFRに加え、入力・成果物・GUIで使える（D8）。段階N0〜N6と完了条件は[P1 Nodelock・相手profile計画](plans/p1-nodelock.jp.md) |
| **配布v0.1.0** | P1（CLI・daemon・Web GUI）を、P2とderiveを含まない3 OS向け配布物として、ライセンス表記・利用者文書・受入証拠とともにGitHub Releaseで公開する（D7）。条件と手順は[配布計画](plans/release-v0.1.jp.md) |
| **配布v0.2.0** | v0.1.0の後の変更（S6を含む）を、v0.1.0と同じ形態・範囲の配布物としてGitHub Releaseで公開する（D7・D8）。条件と手順は[v0.2.0の配布計画](plans/release-v0.2.jp.md) |
| **配布（P2を含む）** | P2を、P1と同じ形態の配布物に加えてGitHub Releaseで公開する（D9）。9人までの卓を解け、3人以上が残るflopの扱いを直し、旧方式を削除してある。範囲・条件・手順は[P2を含む配布の計画](plans/release-preflop.jp.md) |

S3〜S6はS1の完了後、互いに独立に進められる。ただしS4の調査のうちコードに依存しない部分（既存研究・既存solverの
調査）はS1と並行してよい。配布v0.1.0はP1の範囲のS5（Web GUI）に依存し、S4・S6には依存しない。配布v0.2.0はS6に依存する。配布（P2を含む）はS4に依存する。
順序・担当・状態はLinearで管理し、本書へ転記しない。
目標・利用者決定・段階別の到達条件を変えるときは本書と再構築計画を同じ変更で更新する。
