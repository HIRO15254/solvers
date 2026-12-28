# アプリケーション設計: CLI とジョブ daemon

## 0. 本書の位置づけ

本書は現行の`solvers`・`solversd`・run directory・HTTPとviewerの境界を記す。
公開操作は[CLI reference](cli-reference.jp.md)、入力は[共通Input規範](nlh-input-v1.jp.md)、
計算と保存は[P1規範](hu-postflop.jp.md)・[P2規範](mw-preflop.jp.md)、
crateの構造は[architecture.md](architecture.md)を参照する。
作業状態は[Linear](status.jp.md)、移行手順は[再構築計画](plans/two-product-restructure.jp.md)に置く。

## 1. 利用モデル

CLIは入力を読み、製品APIへdispatchし、計算・保存・queryの表示を行う。
daemonはCLIを子processとして起動し、job投入・queue・監視・cancel/resume・artifact配信を行う。
local/remoteは同じCLI/HTTPを使う。clientの接続や寿命にsolveを依存させない。
永続状態はrun directoryにある。daemonはそこから再接続と再起動時の状態を復元する。

## 2. 境界を分ける理由

solverの実行をCLI子processへ集約し、cancel・checkpoint・進捗のコード経路を共有する。
arenaとprocess障害をjob単位に分離する。process起動とファイル経由の進捗伝達はこの境界の費用である。
長時間のsolveと再接続にはrun directoryとappend-only eventを使う。

## 3. レイヤと 3 つの境界

```text
HTTP client
    │ ① protocol: versioned JSON over HTTP
solversd (daemon)
    │ ② run directory + CLI child process
solvers (cli)
    │ ③ 製品のRust API + caller-owned observer/diagnostics
hu-postflop / mw-preflop       runfiles
```

CLIのnormal workspace依存は`spot`・`hu-postflop`・`mw-preflop`・`runfiles`である。通常build・配布buildとも両製品を含む。
`spot`が共通InputとSpot IRを、製品がgame・資源判定・solve/resume・成果物とtyped queryを持つ。
P1のpayoff builderは`hu_postflop::input::NlhPayoff`であり、共通のrake/ICMは`economics`にある。
P2は`mw_preflop::prepare`で入力をlowerし、`trunk_run`で資源判定・solve/resume・評価を行い、`views`で保存解を照会する。

製品APIはcancel flagを明示的に受け取り、typed observationとdiagnosticをcallbackへ渡す。
cacheを使うP2のAPIはcache rootも受け取る。CLIは場所を選び、進捗を保存し、eventとexit codeを写す。
checkpointとsolutionの入出力は製品が所有する。CLIはrun directoryを作成/採用し、
`run.toml`・manifest・events・progress・`run.json`のlifecycleとJSON/CSV/人向け表示を担う。

`protocol`はHTTP DTOと`runfiles`の型を使う。`daemon`のworkspace依存は`runfiles`と`protocol`だけである。
domain crateはHTTP・job・画面状態を知らない。依存図は
[architecture.md §2](architecture.md#2-レイヤ構成と-workspace)を参照する。

## 4. 決定事項

以下の R 番号はアプリケーション境界の識別子であり、product roadmap の R0〜R7 とは別である。

### R1. ソルバーを実行するのは CLI プロセスだけ

daemon は `solvers solve --out <run-dir>` や `resume` を起動し、自身では解かない。
プロセス管理と solver の cancel/checkpoint 処理を分け、local/remote で同じ solver を実行する。

### R2. 永続状態は run directory。daemon は job DB を持たない

job id は run directory 名であり、再起動時は runs root から job を読み直す。
manifest が `running` のまま owning process が消えた run は `interrupted` として報告する。
pid の判定は実行 host で行う。中断した計算の再開は checkpoint と明示的な resume 要求を使う。
Windowsはprocess終了とcreation timeも検査する。creationがrun開始時刻より1秒超遅い同じpidは再利用とみなす。access deniedはalive扱いである。

### R3. 監視は追記専用 event の offset で再開する

client は event と progress の既読 byte offset を個別に保持し、切断後はその位置から読み直す。
event の `seq` の連続性で欠落を検出し、書込み途中の最終行は完成後に読む。
数値の時系列と離散 event は別ファイルにし、両方をHTTPで増分取得できる。

### R4. config の検証・正規化は Rust 実装へ集約する

daemonはCLIの`validate` / `line` / `tree`子processへ委譲する。CLIは`spot`と製品APIを呼び、
既定値・line replay・合法手とエラーの意味をdaemonへ複製しない。
新しい入力の検証と保存済みrunの読込はCLI側で区別する。配布版は1.0.0で外したkeyを新しい入力には受け付けないが、対応する成果物とrun directoryの保存値は読める。
規範・実装・test・文書の同期規則は [AGENTS.md](../AGENTS.md) に従う。

### R5. GUI 専用の solver 経路を作らない

計算・監視・成果物の意味は CLI でも確認できることを保つ。
`status` / `watch` / `runs ls` は run directory を読み、daemon の solution view は
`solvers export` へ委譲する。HTTP transport 固有の認証や queue と solver の機能を区別する。
P2のsolution viewも繰り返しのnode selectorをCLIへ渡す。exportの行名・額のBB単位はP1と共通だが、
P2で利用できない値はnull（CSVは空欄）、無い配列は空配列であり、0へ補完しない。
P2のaction頻度はclass別の手番seat到達weightで加重し、到達量が不明なら頻度も不明である。
P2の`decision`は1回の読込みでnodeの各viewをまとめる。`rest-of-street`・`lock`・River再解決はP1専用とする。
selector構文とHTTP errorの詳細はCLI referenceに従う。

### R6. production config は schema 必須、solve の出力は run directory

公開入力は`solvers.nlh/v1`だけであり、table・line・boardが製品を決める。
schemaの省略・未知・削除済みfamilyは`NLH001`で拒否する。
旧入力を埋め込んだ成果物の照会・再開はexit 3で拒否し、現行入力からの再solveを案内する。
status・watch・runs lsは旧runの記録も読み、configSchema / gameKindを保持する。

`solve --out` と `resume` が run directory の lifecycle を共有する。
P1の保存範囲は`[output] solution_streets`で選ぶ。
postflop は戦略と値を `solution.sol` に保存して `export` で読み、第二の JSON 出力や `--history` は持たない。
詳細・override の可否は CLI reference と規範仕様へ置く。

lowered config は内部 IR として残るが、schema なしの手書き lowered TOML を公開入力として
受理しない。既存構造体を使うことと、retired input を再び受け付けることを区別する。

### R7. remote は同じ daemon を別 host で動かす

loopback でも bearer token を要求する。非 loopback bind は TLS なしでは拒否し、
TLS を使わない remote 接続では SSH tunnel 等を介して loopback へ到達する。
現行のHTTP clientは同じURL/tokenのprotocolを使う。

### R8. production と研究経路を区別する

production の公開 schema は規範仕様で定義する。研究用 example や feature が存在することは、
同じ機能を production config から利用できることを意味しない。
`experiment` CLI namespace は持たず、研究の入出力・制約は対応する example の説明と実験証拠へ置く。
研究結果の採用には通常の契約・identity・検証の更新を伴わせる。

### R9. キャッシュは machine スコープ、config は run スコープ

cache root の解決順は `--cache-dir`、`SOLVERS_CACHE_DIR`、OS の user cache directory。
[cli/src/cache.rs](../crates/cli/src/cache.rs) が cache root を決め、root 内の EHS² のファイル名は
[card_abstraction/cache.rs](../crates/mw-preflop/src/card_abstraction/cache.rs) が決める。
cache は再生成可能な計算資産であり、run directory ごとに複製しない。

EHS² の名前は format version と bucket 数を含み、異なる設定を併存させる。
[Ehs2Abstraction::save](../crates/mw-preflop/src/card_abstraction/buckets.rs) は writer ごとに一意の
pid/nonce を含む一時ファイルを書いて rename する。同じ内容を並列に構築することの抑止と、
ファイルを壊さず保存することは別問題であり、前者の lock/coalescing は実装済みとは扱わない。

P2 trunkは同じcache rootの`p2-trunk/`にもT2/T3 tablesを置く（既定のbunchingでは、手が重ならない配りのT3とboard rank別のT2も置く）。P1はmachine cacheを使わない。

### R10. remote へ送る config は self-contained

受信 host の filesystem で `tree.source` を解決すると、同じ config が別ゲームを指し得る。
local `validate --write-effective` は config file の directory を基準に script を解決し、
本文を inline にして `params` を保持する。run の `run.toml` もこの effective config を使う。1.0.0で外したkeyは固定値と同じなら書かない。
実効configは額のkeyとlineの額を全卓で`Nc`に正規化し、script本文をそのまま保持する。再正規化は同じbytesとなり、keyとlineの額の丸めwarningは生じない（丸めで変わるscriptのBB sizeは再読込でも警告する）。入力のBB額は`table.chip_rounding`で整数chipへ丸め、変化した指定を警告する。人向けhistory・action labelは卓の尺度に応じた表示表記を使う（[共通Input第5節](nlh-input-v1.jp.md#chip単位)）。

daemon は config text を受け取り、path を含む入力を解決せず拒否する。
client は source を解決した effective config を送る。`POST /v1/validate` は受信 host の
任意ファイルを読み込む API ではない。cache path も config に埋め込まず、machine 設定として渡す。
例外は`POST /v1/runs/{id}/relock`と、`POST /v1/validate`・`POST /v1/runs`の
`freezeBaseRunId`である。daemon管理下の停止済みP1 runの`solution.sol`のみを上流固定に使い、
daemonがpathとSHA-256を解決する。clientが任意pathを指定することはできない。
validateの応答ではhost pathを含む`freeze_upstream`を除き、それ以外の実効configの節・keyの順序を維持する。
relockのprofile mergeは`solvers relock --print-config`、solveは通常のjobへ委譲する。
新runのmanifestと一覧・詳細には元run IDを`relockedFrom`として記録する。

### R11. queued run もディスク上に存在する

job 受理時に `run.toml` と `queued` manifest を書く。manifestの`gameKind`・`configSchema`・`configHash`は検証結果から、
`display`は実効configと検証結果から得る。`display`は名前・開始状態・単位・停止目標・資源見積りなどの表示用snapshotで、
進捗行のない待機中から一覧・詳細に返す。CLIから直接始めたrunでは、CLIが開始時に同じ値を記録する。起動時は queued run を再投入するが、
interrupted run を自動 resume しない。queue中の cancel は manifest を atomic に `canceled` に
更新してから dequeue し、再起動時も再投入しない。未開始の新規 run は checkpoint が無いため
`resumable: false` である。待機中の resume を cancel した場合は元の checkpoint が残る。
計算の再実行は明示要求を受けて行う。

CLI の `create_or_adopt` は absent/empty directory と、引き取り可能な queued directory を受け付ける。
queued の場合は manifest の状態と、`manifest.json` / `run.toml` / `stdout.log` に限定された内容を確認し、
任意の既存 run を上書きしない。同時実行は固定 slot 数の FIFO で管理し、operator が memory 予算に
合わせて指定する。設定値の既定は CLI reference を参照する。

## 5. run directory 契約

### 5.1 レイアウト

```text
<runs-root>/<run-id>/
├── run.toml             # 実行した effective config
├── run.lock             # process寿命の排他OS lock。artifactではない
├── manifest.json        # identity / state。atomic replacement
├── progress.jsonl       # 製品別の定期数値サンプル
├── events.jsonl         # state / notice / checkpoint / stop / failure。追記専用
├── run.json             # 結果サマリ
├── checkpoint.mwckpt    # Multiway の再開用 state
├── solution.mwsol       # Multiway の閲覧用 artifact
├── pass1.profile.json   # trunk own leaf groupsの第一pass profile
├── checkpoint.ckpt      # HU系の再開用 state (Multiwayとは別形式)
├── solution.sol         # HU postflop の戦略・値
└── stdout.log           # daemon が起動した child の stdout/stderr
```

これは製品別のファイルをまとめた図であり、すべての run が全ファイルを生成するわけではない。
定数と DTO は [runfiles/src/run.rs](../crates/runfiles/src/run.rs)、lifecycle は
[cli/src/run_dir.rs](../crates/cli/src/run_dir.rs) が所有する。
solve/resumeはrunfileの更新前に専用`run.lock`の排他OS lockを取得し、process終了まで保持する。busyはdirectoryとmanifest pidを含む型付きerror（exit 1）で拒否する。`--out`のforkは出力先だけをlockしてsourceを書き換えない。残存file自体はlockの証拠ではなく、crash時もOSが自動解放する。`create_or_adopt`の非空判定から`run.lock`を除くため、queued adoptと空directoryの判定を変えない。
進捗と event を分けることで、時系列 schema を保ち、読取り側に event の除外処理を要求しない。
P1の`solver.stop.check_every`は`"auto"`が既定。target有りのprogressは初回25 iteration、以降3〜50 iterationの適応評価ごとに追記するため、GUIは等間隔を仮定しない。target無しのautoは固定25、整数は固定指定間隔である。
autoでは中断・max_time・定期checkpointを25 iteration以下のsub-batch境界で判定する。整数は指定間隔で判定する。
auto再開は`progress.jsonl`のcheckpoint iteration以下の評価行を使い、同じiterationの重複は最後の行を採用する。progressが無い・読めない場合は履歴無しとしてcheckpoint iteration＋25（max_iterationsで切る）から評価し、一度に解いたrunとの評価iteration一致は保証しない。checkpoint形式は変えない。

### 5.2 state 遷移

```text
queued ──spawn──▶ running ──正常終了──▶ completed
   │                 ├── 失敗 ──────▶ failed
   │                 ├── cancel ────▶ canceled
   │                 └── pid 消滅 ──▶ interrupted
   ├── 起動前失敗 ──▶ failed
   └── cancel ──────▶ canceled
```

`interrupted` は owning process が正常な終了状態を書けなかったことを reader が判断した状態。
実行中の cancel は solver の協調停止を使い、checkpoint の存在と状態を確認して resumable を判断する。
同じ実行中jobへのcancel再要求は最初の協調停止signalを重複送信しない。
recording開始後の失敗は`run.json`の書込み失敗を含めてfailedとfailure textをmanifestへ記録する。
daemonは空きslotを背景schedulerで処理する。queued solveとresumeの順序・commandはmanifestに保存し、再起動時に復元する。旧manifestにqueue情報がない場合は作成時刻とrun IDで順序を決める。再起動前の生存processもslotを占有し、記録したprocess groupへのcancelを受け付ける。起動失敗またはCLIがrunを引き取る前の終了はfailure textと終了時刻を記録して次のjobへ進む。引き取る前の終了では、そのprocessが`stdout.log`に書いたerrorをfailure textに含める。起動中processの識別にはruns root直下の隠しmarkerも使う。
process生成直後からmarker保存までにdaemonが停止すると、再起動時に重複起動する短い時間窓が残る。

### 5.3 manifest.json

`RunManifest` は schema version、run id、game/config identity、CLI version、command、pid、
開始/終了時刻、failure/completion を持つ。待機中のqueue順・コマンドは`queueSequence`・`queuedCommand`に記録し、
`display`は表示専用で互換性判定には使わない。状態遷移時に一時ファイルへ書き、rename で置き換える。
wire name と optional field を変更するときは `runfiles` / `protocol` と reader の互換性を検証する。

### 5.4 events.jsonl

```json
{"seq":0,"unixMs":0,"level":"info","kind":"state","state":"running"}
{"seq":1,"unixMs":0,"level":"info","kind":"notice","message":"cache loaded"}
{"seq":2,"unixMs":0,"level":"info","kind":"checkpoint","sweeps":12000}
{"seq":3,"unixMs":0,"level":"info","kind":"stop","reason":"target-reached"}
```

1 行 1 JSON、追記のみ、`seq` は 0 から単調増加する。P2のcheckpoint eventの`sweeps`には保存iteration数を入れる。
resume は既存 event の続きへ書く。
reader は byte offset を保持し、未完了の最終行を次回へ残す。
statusの`eventsOffset`も最後の改行までの完全record境界を返す。events/progressの再開writerは最後の改行以降の不完全なsuffixだけをtruncateして追記し、完全行を保持する。readerは不完全な最終行だけを無視する。P1の評価履歴では改行済みの不正JSONは履歴全体を従来どおりfail-closedとする。

### 5.5 progress.jsonl

各行は製品固有のCLI JSONであり、`iteration`・`elapsed_secs`・`nash_conv`を共有する。
P1は席別の`expl_p0`・`expl_p1`を持ち、P2は`phase`・`phase_iteration`、held/auxiliaryの評価と席別の値・利得を持つ。
両passの切替点や再開で同じ`iteration`が現れ得るため、iterationを追記位置の代わりに使わない。
`runfiles`が完全行の境界とoffsetを管理し、`protocol`・daemonは行を製品横断の数値へ変換しない。

## 6. CLI 表面

`config new` / `validate` / `line` / `tree` が入力、`solve` / `resume` / `relock` が計算、
`status` / `watch` / `runs ls` が監視、`inspect` / `browse` / `evaluate` / `export` / `compare` / `report` が閲覧・評価を担う。
P1 compareは木・保存node・seat別comboリスト・utility単位を常に検証し、
`--cross-game`はspotとsize込みaction labelのidentity条件だけを外す。木/index共有は保存index checksumと復元support・root range・開始streetの一致時だけ行い、右index frameも検証する。
`derive`はP2 runとPreflop line・Flop boardからP1の実効Inputを生成する。
range計算は`mw_preflop::derive`、共通document組立ては`spot::derive`、
P1検証は`hu_postflop::prepare`、入出力と表示はCLIにある。daemonにderive endpointは無い。
製品によって対応する操作が異なるため、ここで共通対応を仮定しない。
通常の結果出力とエラー診断はstdoutとstderrに分ける。daemonが起動したsolve/resumeでは両方が`stdout.log`に入る。
全コマンド・引数は [cli-reference.jp.md](cli-reference.jp.md) を参照する。

## 7. daemon protocol

型定義は [crates/protocol](../crates/protocol/src/lib.rs)、routing は
[daemon/src/http.rs](../crates/daemon/src/http.rs) にある。

```text
GET  /v1                              protocol/CLI version、同時実行数
POST /v1/validate                      self-contained config の検証・正規化（任意のfreezeBaseRunId）
POST /v1/line                          table-only line prefix replay と次の合法手
POST /v1/tree                          P1 config の solve 前 public tree 照会
POST /v1/runs                          run の作成・投入（任意のfreezeBaseRunId）
GET  /v1/runs                          run 一覧
GET  /v1/runs/{id}                     state と進捗の要約
POST /v1/runs/{id}/relock              P1 solutionからprofileを変更して新run投入
GET  /v1/runs/{id}/events?from=OFFSET   event page
GET  /v1/runs/{id}/progress?from=OFFSET progress page
POST /v1/runs/{id}/cancel              協調停止
POST /v1/runs/{id}/resume              明示的な再開
GET  /v1/runs/{id}/artifacts            契約上の artifact 一覧
GET  /v1/runs/{id}/artifacts/{name}     artifact download
GET  /v1/runs/{id}/solution/{view}      P1 .sol / P2 .mwsol の CLI export への委譲
GET  /v1/runs/{id}/inspect/{view}       P2 .mwsol の CLI inspect への委譲
```

`POST /v1/line`は`configToml`と任意の`moves: string[]`を受け、
CLI `line --format json`のcursor JSONをそのまま返す。moves省略時は`spot.line`の厳密replay、
空配列は空prefixである。卓以外の設定は検証せず、CLIの拒否はHTTP 400
`invalid-config`でstderrを保持する。認証は他の`/v1` APIと同じ。
field・単位・合法tokenは[CLI reference](cli-reference.jp.md#solvers-line)を正本とする。

`POST /v1/tree`は`configToml`と任意の`nodes: string[]`・`restOfStreet: bool`を受け、
CLI `tree --format json`（`restOfStreet`なら`--rest-of-street`付き）の行配列をそのまま返す。省略・空配列はrootだけを選択する。
P1の製品APIがsolveと共通の木/indexを構築し、exportと同じselectorと行生成を使うが`stored`は返さない。
不正config・P2・未知nodeはHTTP 400 `invalid-config`でCLIのstderrを保持し、runは作らない。
認証は他の`/v1` APIと同じである。

artifact の名前は run directory 契約の allow-list に限る。任意の directory listing を
file share として公開しない。solution view は `solution.sol` があればP1、それ以外では
`solution.mwsol` があればP2をCLI `export`へ渡し、どちらも無ければ`unavailable`を返す。
`format=csv`でCSVを選べる（既定JSON）。両製品とも`node=SELECTOR`を繰り返せ、percent encodingと
`+`をspaceへ復号して指定順で`--node`へ渡す。P1のみ`resolve=rivers`で`--resolve-rivers`を付け、
no-riversで未保存のRiverを1 requestごとのCLI processで再solveする（request間のcacheは持たない）。
Riverのprofileと固定祖先はsolutionに含まれる制約で再現し、frequencyには元runの最終λを固定する。基準solutionへのアクセスは不要で、返す値は再計算値である。
`decision` viewは`actions`・`strategy`・`ev`を1つのJSON objectで返す。P1ではRiverの再solveを1回に抑え、P2では`tree`と`range`も同じJSON objectで返す。
P1のみ`restOfStreet=true`で`--rest-of-street`を付け、node別のviewでは各nodeの後にそのstreetの残りのaction nodeを返す。
P2の`strategy`、`range`、`ev`の手の列は`class`である。P1の`combo`とは異なる。
`decision`への`format=csv`指定、P2への`restOfStreet=true`・`resolve`指定、`rivers`以外の`resolve`値、`true` / `false`以外の
`restOfStreet`値と不正selectorは
HTTP 400 `invalid-request`、その他のexport失敗は`internal`である。CLIの拒否はstderrを`message`に保持する。
`/inspect/{view}`はP2専用で、保存解の`summary`・`node`・`strategy`・`range`・`ev`をJSONで返す。
`node` selectorは任意の1件（省略時root、`summary`では指定不可）、`actor`は`node`・`strategy`のみで指定できる。
P1への指定は`invalid-request`、解がない場合は`unavailable`である。追加契約のためprotocol versionは1を保つ。

event と progress は SSE ではなく、`nextOffset` と `terminal` を持つpageとして返す。
progress pageの`rows`は最大1024件の完全行で、未完了の行はoffsetを進めない。
progressの`terminal`はrunが終了状態で、かつ読取り時点の末尾まで読み終えた場合にtrueとなる。
run一覧と詳細の`RunSummary.lastProgress`は最後の`progress.jsonl`行を製品固有のkeyのまま返す
（行が無ければ省略）。`progress`・`elapsedSecs`は最新行から得る。
run一覧は受付時刻（`RunSummary.createdUnixMs`、resumeでは変わらない）の古い順で、同時刻ならrun ID順である。GUIは新しい順に表示する。
`RunSummary.display`には投入時（CLIから始めたrunでは開始時）の表示用snapshotを返す。これを記録しない旧runでは省略する。

認証 token は明示 `--token`、`SOLVERSD_TOKEN`、新規乱数の順で選び、起動時に表示する。
自動的に client の設定 directory へ保存する動作は持たない。TLS と bind の条件は R7 に従う。
JSON本文の上限は64 MiBで、超過時はHTTP 413 `payload-too-large`を返す。
同時処理は認証前も含め64 requestまでで、満杯時はHTTP 503 `server-busy`を返す。
bind先は一度だけ名前解決し、全候補の公開条件を確認してからその候補のいずれかにbindする。
同梱のtiny_http patchは未読本文をdrainせず本文付き接続を閉じ、socket読取の無通信timeoutを60秒にし、未割当の待機workerがなければ接続threadを追加して新しい接続を待たせない（`third_party/tiny_http/PATCHES.md`）。接続数自体には上限がない。


`solversd --ui DIR`はbuild済みSPAを静的配信する。`--ui`省略時は`current_exe`の隣の
`ui/index.html`がfileとして存在すればその`ui/`を使う。明示`--ui DIR`が常に優先し、
current working directoryは探索しない。自動検出できなければAPI専用となる。
UI配信時も`/v1`と`/v1/`配下の認証は必須で、それ以外のGET/HEADのみtokenなしで
UI directory内のfileを配信する。`/`は`index.html`、
存在しない拡張子なしpathはSPA fallback、拡張子ありpathは404となる。復号後の`..`・absolute・
backslash・drive指定を拒否し、canonical pathがDIR外へ出るfileも配信しない。
この検査とfile openは別操作なので、UI directoryは信頼できる配布物とし、
信頼できない利用者がdirectoryやその内容を変更できないようにする。
`index.html`には`Cache-Control: no-cache`を付ける。起動時は従来の3行の後に
`gui: {scheme}://{host}:{port}/#token={token}`を表示する。fragmentのtokenはpercent-encodeする。UIが無い場合は全requestにtokenが必要である。
`--open`はlistenと`gui:`表示後、そのtoken付きURLを既定browserへshellを介さず渡す。
Windowsは`rundll32 url.dll,FileProtocolHandler`、macOSは`open`、その他は`xdg-open`を使い、
launcherの終了待ちは別threadに置く。browser起動失敗はstderr警告のみでdaemonを止めない。
UI無しの`--open`はlisten前の引数error（exit 2）である。

配布archiveは`solvers-<version>-<target>/`直下に`solvers`・`solversd`（Windowsは`.exe`）と
`ui/index.html`を置く。`start-gui.cmd`（Windows）または`start-gui.sh`（POSIX sh）は自身のdirectoryへ移り、
`solversd --open --runs runs`（Unixは`./solversd`）を実行する。run rootもその配布directory内の`runs/`となる。

## 8. viewer 境界

viewerはP1の対話`inspect`、P2の対話`browse`、両製品のartifact query、`web/`のWeb GUIである。
`cli::inspect`はstdin/stdoutのREPL loop、navigation state、command errorとgridの描画を持つ。
live solve、reach・equity・combo・action gridは`hu_postflop::queries`からtyped dataを受け取る。
保存済み戦略は`artifact::SolProvider`を使う。未保存Riverは同じproviderがlazy re-solveする。
P1の`views`も`RiverResolve`指定時は同じproviderで未保存Riverの戦略と値を出す。保存時のEVと再solveした値を混同しない。

P1の`views`とP2の`views`は表示用dataを返す。CLIのadapterがJSON/CSVを符号化する。
daemonのHTTP solution viewは両製品のCLI `export`へ委譲する。
clientはevent pageの`nextOffset`と`terminal`を使って監視を継続する。

Web GUI（React + TypeScript、Vite）はdaemon HTTPだけを使うclientであり、`solversd --ui web/dist`が
同一originで配信する。tokenは`#token=`fragmentまたは入力欄から受け取り、そのoriginのlocalStorageへ置く。

|画面|使うAPI|GUIが持つもの|
|---|---|---|
|Setup|`POST /v1/line`、`POST /v1/validate`（`resources`付き）、`POST /v1/tree`（Postflopのみ）、`GET /v1/runs`、`POST /v1/runs`|PostflopはTable・Start・Range・Tree・Profile・Solver、PreflopはTable・Range・Tree・Solverで編集する。Preflopの卓はPreflop root、Rangeは全席、Treeはscript。Solverでは両製品とも資源や最終checkpointを設定し、各製品が受け付ける計算・出力設定を編集する。TOML直接編集はstepと別に開く|
|Runs|`GET /v1/runs`、`/events`、`/progress`、`/artifacts`、`cancel`、`resume`|`display`と`lastProgress`を使い、一覧のrunごとにvalidateを呼ばない。詳細ではeventとprogressをoffsetで増分取得する。P1は`nash_conv / 2`、P2は席数が分かれば`nash_conv / 席数`を描く。%pot・%prizesへの換算は`display`の開始pot・賞金総額を使う。現在の実行のstop eventから終了stateまでを保存中とし、待機中のresumeは以前のstop eventがあってもcancelできる|
|Results（P1）|`/solution/summary`、`/solution/{tree,decision}?node=`、`/solution/strategy?format=csv`、`relock`|`tree`の`children`で節点を辿り、chance nodeはlabelからcardを選ぶ。action nodeの頻度・戦略・EVは`decision`の1 requestで得る。13×13 gridはcombo行を到達weightで加重してclassに集約する|
|Results（P2）|`/solution/summary`、`/solution/decision?node=`、`/solution/strategy?format=csv`|`decision`の1 requestで表示に必要な行を得て、`children`で木を辿る。action nodeではclass単位の戦略・到達range・頻度と保存済みEVを描く。terminalでは到達rangeだけを示す。不明な値と0は区別する。gridのセルの高さはP1と同じく、その節点で最も多く残るclassを100%とする到達weightである。Overviewはactionごとのcomboとfoldしていないseatのrangeのほか反復数とNashConvを示す|
|Guide|なし|各画面の操作手順と、このGUIから撮ったscreenshot（`web/public/guide/*.png`、buildで`dist/guide/`へ写す）を並べる静的な頁|

Setupは製品ごとの同梱templateを読み込み、既存の`meta.name`を外す。spot名・run名・TOMLの保存名は
`meta.name`から決め、空なら局面から自動で付ける。run IDは安全な文字に整え、既存IDと重なれば番号を足す。
TOMLとformは読める文書を共有し、formにないkeyを保持する。卓の図はline APIが返す状態を、検証欄はvalidateの結果を表示する。
browserのlocal draftには検証済みの文書を残す。古いdraftが読めない、または画面を描画できない場合に、保存済みrunやfileには触れずdraftを解除できる。
daemonの診断はkeyと位置に対応する入力欄（無ければTOML）に結び付け、理由を書き換えない。
P1のline builderはdaemonが返す手番と`next.options`からbadgeを作り、組み立て途中は暗黙foldの入らない明示`moves`を使う。
P1の`[ranges]`のkeyはreplayで手に残る席へ付け替えるが、rangeの中身は変えない。
replayが使わない余分なboardは文書に保持しつつ、検証・run投入・保存するTOMLには含めない。

Setupのbet・raise入力欄の範囲はBBで示す。Rangeのgrid用parserはweightを直接f32に丸め、空白をRustと同じUnicode White_Spaceとして扱う。最終的な入力検証はdaemonが行う。
SetupのTree previewは文書またはchip scaleの変更時に歩いたstreetを無効化し、最初のstreetから再取得する。card配布は最後の要求だけを反映し、失敗は該当branchに表示する。

P1 ResultsのRange詳細は選択席の`decision.ev`行を使い、手番でない席には戦略を表示しない。
両製品ともRunsのResults buttonは、終了状態（`completed`・`failed`・`canceled`・`interrupted`）で
対応するsolutionがあるrunに限定する。終了状態でもsolutionがなければその旨を表示する。

P1のprofileはSetupでlock・incentive・frequencyを追加・編集・削除し、同じInput文書に保存する。
hand selector、action label、confidenceや目標の妥当性はCLIの検証に委ねる。
`freeze_upstream.line`（線の解き直し、NL8）はCLIだけで指定できる。daemonは`freeze_upstream`を自分で組み立て、relockには`--freeze-upstream`だけを渡すため、APIとWeb GUIからは指定できない。
`freeze_upstream.solution`のhost pathはdaemonのself-contained境界で拒否する。SetupではCLI用TOMLの
pathとは別にdaemon管理runを基準として選べる。検証・solveにはpathではなくrun IDを送る。
Resultsはsolutionに記録されたprofileを表示し、lock対象と上流固定を通常の戦略表示と区別する。
上流固定の基準は、記録されたpath `<runs root>/<run ID>/solution.sol`のrun IDとSHA-256の先頭で示し、host pathは表示しない。
Runsの表示には提出時のsnapshotを使うため、上流固定runでも表示のために`run.toml`を再検証しない。
開始状態（席名、%pot換算の分母）は上流固定に依らない。
incentiveを含む一般和のrunでは、表示EVにincentive加点を含まないことを示す。頻度目標には
達成頻度・誤差・λを併記する。profileの無いsolutionの表示と既存responseは変えない。

SetupのTree stepはscriptの`param`宣言を入力欄として表示し、変更を`[tree.params]`へ書く。
script本文の宣言既定値は変更せず、validateのparam診断と同じ宣言・overrideを扱う。
サイズ表は各streetの攻撃回数を3回までにする`when aggressions >= 3 { remove raise }`を
他のruleより後へ書く。構造上の攻撃回数上限やsizeのthreshold併合は持たない。

Results画面はEquity・node比較・hand分類を持たない（対応するexport viewが無い）。P1の未保存River節点（`stored: false`のaction）は
tree行を先に表示し、その節点に`restOfStreet=true`の`tree`と`restOfStreet=true&resolve=rivers`の`decision`を1回ずつ要求する。
Riverは最後のstreetなので、1回の再solveでその節点より下の全action nodeの行が得られ、GUIはそれを節点ごとに分けて保持する。
そのRiverの中のaction nodeへの移動は保持した行を表示し、再solveしない。取得中は再solve中、取得後は再計算値である旨を示す。
River cardを選び直すと（同じcardでも）保持した再solveの行を全て捨て、選んだRiverを解き直す。daemonもCLIも再solveの結果を保存しない。
再solveの失敗はその節点だけの警告とする。TypeScript型は手書きであり、
protocol crateからの型生成とdesktop shellは持たない。

画面はCryst Design Systemで組む。tokens.css・bundle（`window.Cryst`のReact component）・font fileは
`web/vendor/cryst/`に正本から複製して置き、`web/src/cryst/`が型付きmoduleとして公開する。
`web/src/styles.css`は画面枠とCrystに無い表示（range grid、action履歴、収束図）だけを持ち、
色・寸法はCryst tokenだけを使う。iconはTabler webfont（`Icon`）だけを使う。Crystに無い次の表示は
この製品の例外として`styles.css`に置き、ほかの画面の前例にしない。

|例外|理由|
|---|---|
|range grid・action履歴card・Setupのlineのreplayと次のaction（streetごとのaction chip。replayのchipを押すとその前へ戻し、手番が来る席は破線枠の`primary`文字のchipで、押すとCrystのPopoverにその席のactionを出す）・収束図・script editor・TOML editor（CodeMirror 6。下記）|solverの表示であり、Crystに対応する部品が無い。色は`primary`（table見出し・script keyword・次のaction）・`success`（key）・`info`（文字列）・`warning`（数値）・`muted-foreground`（comment、lineに書かずに済むfold）|
|4色deck（♠`foreground`・♥`destructive`・♦`info`・♣`success`）。lineが配らないboardのcardは破線枠・打ち消し線・不透明度0.4|suitを色で区別し、cardの読み違いを減らす。無視するcardは消さずに使わないことを示す|
|Resultsのactionの色（fold、check・call、最小のbet・raise、最大のbet・raiseの4色。間のsizeはmenuの小さい順にその間の色を取る）と、それを選ぶPopoverの`<input type="color">`。gridのセルとmix barはactionごとの割合を幅の百分率で区切り線なしに並べる|foldを青、check・callを緑、bet・raiseを赤とする慣例に合わせつつ、大きいsizeを紫にして見分けやすくし、既定値は白いhand名との比が4.5以上になる色を`web/src/lib/actions.ts`に置く。色はthemeの意味（成功・警告）ではなくactionの種類を表すため、Cryst tokenではなくCSS変数`--action-*`とする。選んだ色はそのbrowserのlocalStorageにだけ保存し、「Reset to default」で戻す。色を選ぶ部品がCrystに無い|
|Resultsのaction履歴cardの折返しと、1280px以下での詰めた表示（cardの最小幅を外し、action行を20px・`text-xs`にする）|節点の列が横に溢れて見えなくならないよう、横scrollではなく折り返す。P2では最大9席が続けて行動するので、過ぎた決定を選んだactionだけの小さいcardにし（押すとその決定へ戻る）、9席でも1段に収める。CrystにResponsiveな履歴部品が無い|
|board選択dialogのdeck（13×4のcard button）|52枚から順序付きで選ぶ部品がCrystに無い。選択は`primary`枠と`selection`塗り|
|Setupの右列の卓の図（楕円のfeltと席、street wager、button、pot・effective・SPR・board、席名の横のOOP / IPの印）とtemplate選択dialogの行|卓の状態を席の配置で示し、席の押下でactive playerを選ぶ部品、例を中身付きで並べる部品がCrystに無い。選んだ席は`primary`枠と`selection`の外光。OOP / IPの印は`selection`塗りに`primary`文字。席の値はすべて`solvers line`の`seats`から受け取る。template・賞金のDialogは560px幅|
|Setupの右列のTree（歩いたstreetをResultsのaction履歴と同じcardで並べ、表示中のstreetの全decisionを字下げのoutlineで示す。各actionはResultsと同じ色の印・BB額・pot比（raiseは倍率も）・行き先（Deal turn/river・Showdown）を持ち、streetを閉じるactionは下のcard選択で次のstreetへ進む）|事前のpublic treeを1 streetずつ一覧する部品がCrystに無い。outlineはWAI-ARIAのtree pattern（矢印keyでの移動・開閉）で、ライブラリを使わない。streetごとに`restOfStreet`の1要求で取り、street内の開閉は要求しない。card選択はResultsと同じ`CardGrid`|
|Guideの目次（左の縦の項目button）とscreenshot（`border`枠・`radius-md`の`img`）|頁内の節へscrollする目次と画像をCrystが持たない。hash routeを壊さないよう目次は`scrollIntoView`のbuttonで、色は`muted-foreground`、hoverは`accent`塗り|
|SetupのTreeのサイズ表（streetの行に、OOP・IPそれぞれのbet・raiseの入力欄を並べるgrid）|CrystのTableはrecordの行を表示する部品で、2段の列見出しの下に入力欄を揃える部品が無い。入力欄・checkbox・tabはCrystの部品で、開始streetより前の行の見出しは`muted-foreground`|
|`Notice`（Alertを状態色のBadge tint 15%で塗る）|AlertはCardと同じ`card`塗りで、Card上では背景と区別できない。titleを必須にし、iconと文字の行を揃える|

script editorとTOML editorは`web/src/components/CodeEditor.tsx`がCodeMirror 6（MIT）の部品を直に組み立てる。
monacoはworkerと数十MBの配布物が要り、React wrapperが既定でCDNから読むため使わない。言語は`web/src/lib/editor/`の
StreamLanguageの字句規則で、TOMLは`tree.script`の複数行文字列の中だけscriptとして色分けする。
構文の正本はdaemonのparserのままで、editorは構文を解釈しない。補完・hover文書の語彙
（`vocabulary.ts`）はRustの`crates/spot/src/dialect.rs`の変数と`crates/nlh/src/script/cond.rs`の予約語の写しで、
`vocabulary.test.ts`が両者の一致を検査する。errorの印はdaemonの検証結果を行へ置く。scriptは`line N:`の行、
TOMLはissueのkey pathを持つheader・keyの行（`tree.script`は文字列内の行）、TOMLの構文errorはsmol-tomlの行・列である。
配色は`lib/editor/theme.ts`がCryst tokenで定め、fold・検索panelのiconはTabler webfontを使う。

## 9. 研究経路と test 基盤の扱い

P2の公開計算はtrunkのL0/L1を使う。実験用class-profile JSONはCLIで閲覧できるが、runの再開用stateではない。
P1は独立の凍結`cfr-ref` oracleと差分試験を持つ。unit testは計算の所有crateに置き、
CLI integration testは公開入力・run lifecycle・表示を、daemon testはHTTP/process境界を検証する。
regression pinとtest層は[architecture.md §7](architecture.md#7-正当性検証)を参照する。

## 10. 変更時の参照先

公開契約は共通Input・製品規範・CLI referenceが正本である。
必須checkとexpensive ignored testは[development.md](development.md)、品質基準は
[products.jp.md](products.jp.md)、移行の受入条件は[再構築計画](plans/two-product-restructure.jp.md)に置く。
本書に作業状態や仕様の別表を作らない。
