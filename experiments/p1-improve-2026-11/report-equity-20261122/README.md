# report equityのsupport限定実験（2026-11-22）

## 結果と境界

候補はreport専用にOOP/IPいずれかのroot weightが非zeroのcomboのunionを1回構築し、runoutごとにそのcomboだけrankしてOOPだけ評価する。rank bufferはsupport数に合わせて確保しrunout間で再利用、IP用の累積・出力配列は作らない。既存のrank順・group順・f64 kernel・打消し時の互換pair再計算・runout順を共有する。report外の公開 `range_equity` は両席・zero-weight heroも含む従来のdense意味を維持し、新たなdense support listを作らない。CFR iteration、solver state、CLI、保存形式には変更を入れていない。

**reportだけに採用。** 受入機の狭いrangeでは、3反復の3面flop reportが55–60%短縮し、0.1% potまで実際に解いた3面flop reportでも3%短縮した。turnの通常目標・フルrangeや数msのriverまで速くなるとはいえない。CFR自体を速くした結果ではない。

### 受入機の結果

同じ`c6a.8xlarge` Spotの同一bootで、16/32 threadごとに旧/新を交互に5対（その前に1対warmup）、各実行は独立process。[全対・設定hash・CSV値](aws-results.json)、[再現driver](acceptance.py)。表は対内の`candidate秒 / baseline秒`の中央値。12条件すべてで時刻以外の全CSVセルが旧新・thread数間で一致した。

| 3面のreport | 16 threads | 32 threads |
|---|---:|---:|
| 非対称な狭いrange、3固定反復、flop | 0.399 | 0.448 |
| 同、turn | 0.732 | 0.799 |
| 同、river | 0.939 | 1.034 |
| 両rangeとも`random`、3固定反復、turn | 0.994 | 0.992 |
| [flop 4-bet pot](../../../examples/hu-postflop/flop_4bp.toml)、0.1% potまで | 0.970 | 0.968 |
| [turn single-raised pot](../configs/turn_srp.toml)、0.1% potまで | 0.998 | 1.001 |

目標付きのflopは32 threadsで各版の時間中央値6.879→6.667秒、turnは1.929→1.926秒。river 32のbaselineは約12 msで、対ごとの比は0.803–1.099。`random` turnや目標付きturnでは新旧差がばらつきに埋もれる。CSVの`wall_s`ではなくreportの起動からCSV取得までが対象。rake付きの目標は両席の`NashConv/2`で確認し、均衡保証とはしない。

基準release SHA-256 `931d9c198ec19f46c2b5685d47ee20cb1b1a2567ea4ff1aec071a46c08069507`、新 `66b806fb7ae8ce9ede2853f969814b57ef1af85376a555279f82981fcc126c3f`。下記2ソースだけを差し替え、[4面バッチと同じ](../board-throughput-20261122/README.md)環境・Cargo.lock・build flagでbuild。再現: `python3 experiments/p1-improve-2026-11/report-equity-20261122/acceptance.py /path/to/baseline /path/to/candidate runs/report-pairs.json`。

### ローカルの対照実験

共有中のWindows PCで各4回の補助計測。riverは17–22 msでprocess起動の影響が大きく、以前の未最適化候補ではriver中央値が4.7%遅かった。

| street | baseline 秒 | candidate 秒 | candidate / baseline |
|---|---:|---:|---:|
| flop | 0.435490 | 0.227701 | 0.5229 |
| turn | 0.043573 | 0.036070 | 0.8278 |
| river | 0.018795 | 0.017872 | 0.9509 |

各processは3 board、baseline→candidate、candidate→baselineを交互に4回。表示時間は`subprocess`のprocess wallで、CSVの`wall_s`はequity計算を含まないため使わない。最初のcandidate flop 0.442秒の外れ値を含む。CSV比較は `wall_s` 以外の全列・全行で完全一致し、表示精度の比較であって内部bit証明ではない。[results.json](results.json) に全stdout/stderr、順序、exit code、process wall、hashを保存。

別途unit testで同じ実装のpublic dense計算とcandidateをflop/turn/riverごとの全nonzero OOP comboについてf32 bit一致比較。非対称かつ重複したrange、board blocker、1e-20重みを含み、zero-weight heroのpublic dense計算も検査する。tiny compatible winning massの打消しfallbackも別ケースで比較する。全可能rangeへの形式的証明ではない。

## 入力・測定

- [flop.toml](flop.toml): flopに33% bet、以降checkdown。 [turn.toml](turn.toml): turn/riverに33% bet。 [river.toml](river.toml): riverに33% bet。いずれもraiseなし、6人cash、開始pot 5.5 BB、両stack 27.5 BB、1 thread、3固定iteration（収束した戦略の品質比較ではない）。
- 両rangeは非対称な `JJ,TT,99,AJs,KJs,QJs,T9s,98s` と `AA,KK,QQ,AKs,AQs,KQs,76s`。board listと完全argvは[bench.py](bench.py)、各config hashはresults JSONにある。
- baseline `runs/p1-campaign-1122/solvers-base.exe` SHA-256 `cabee5d1c4831682fc6bcca417071a06e1ae7aca1144b3e09382e72eec7bf778`、candidate `target/release/solvers.exe` SHA-256 `2878237c8b8bbeafe823c79c15218138aef14bffde0eba0404691f533fd1a0b7`。双方のversionは `solvers 0.2.1 (ae15da16)`。base source commit `ae15da1613fb7c99191861bad8ae573e9a00cfd7`、candidateはその上のequity.rs/report.rs変更を含む共有worktreeのbuild。equity.rs SHA-256 `fecf3e1fff166474c3c108b37dd5acfdd33f8f9482ab4095f75f475e433b4ed3`、report.rs SHA-256 `05c785069b9cfb8b3494be93b5b1222f8be1a2a9b574f20acae556164234e77f`。binaryはmachine-localでGit保持しない。
- Windows 11 build 26300、Intel i7-10700KF、RAM 34,275,098,624 bytes、Rust 1.97.0、Cargo 1.97.0、Python 3.13.7、`target-cpu=native`。依存lock SHA-256 `e229ebcdea29e472a52237e876e3e728862d3a20a3da55aa01b8b7cde3bac3d8`。

```sh
cargo test -p hu-postflop --lib report_support_matches_dense_bits_on_each_street --release
cargo build --release -p cli
python experiments/p1-improve-2026-11/report-equity-20261122/bench.py runs/p1-campaign-1122/solvers-base.exe target/release/solvers.exe runs/report-replay.json
rustfmt --edition 2024 --check crates/hu-postflop/src/equity.rs crates/hu-postflop/src/report.rs
```

`bench.py`には同じ機械でbuildしたbaseline・candidateと新しい出力先を指定する。上書きしない。Linuxでは`.exe`なしのbinaryを渡す。baseline binaryは同じ設定で変更前のrevisionを別directoryでbuildして用意する。
