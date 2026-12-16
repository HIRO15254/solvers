# M1: streetごとのstorage（2026-11-10）

[改善案の調査](../../../docs/research/2026-11-10-p1-improvement-survey.jp.md)のB1（riverの平均戦略を持たない）と
B3（streetごとに精度を変える）の前提を確かめる。問いは「riverがstorageの90%超を占めるか」。

再現状態: **verified**（木の構築だけ。solveしない。数秒で再実行できる）。

## 結論

- **riverはstorage要素の98.4〜99.8%を占める**（bundledのflop木3本で98.40%、99.39%、99.60%）。90%超という前提は成り立つ。
- flop・turnの合計は0.2〜1.6%。したがってflop・turnをf32のままにしても全体のbyteはほとんど変わらない。
- riverの平均戦略を持たなければ、f32 storageは0.50〜0.51倍、`i16-f32avg`を基準にすると0.67〜0.68倍になる
  （riverのregretをi16にしてscaleを1 nodeあたり4 byte持つ場合はf32の0.25〜0.27倍）。
- これはbyte数の見積りだけである。平均戦略を持たないriverが品質を保てるかは
  [M2](../river-current-profile-20261110/README.md)で測った。

## 方法

- source: `3b0b3042`（`origin/main` `d881007b`に調査文書を足したcommit）。製品codeは変更していない。
- 計測は実験専用の[`p1_probe`](../tools/p1_probe.rs)の`storage`サブコマンド。`hu-postflop`と`hu-engine`の公開APIだけで
  木を構築し、action nodeごとの`action数 × hand数`をstreet別に足す。streetは`GameIndex.streets`から取る。
- byteは現行storageの定義どおり: `f32`は1要素8 byte、`i16-f32avg`は1要素6 byte + 1 nodeあたり4 byte、
  `i16`は1要素4 byte + 1 nodeあたり8 byte。全木で`f32`の合計が`Storage::bytes_for`と一致することを確かめた
  （`estimateF32Bytes`）。
- 機械: 手元のWindows 11 PC（i7-10700KF、8 core / 16 thread、RAM 32 GB）。Rust 1.97.0、`target-cpu=native`。
  時間は測っていない。

```sh
sh experiments/p1-improve-2026-11/tools/build_probe.sh
E=experiments/p1-improve-2026-11
./target/release/p1_probe.exe storage \
  examples/hu-postflop/turn_small.toml $E/configs/turn_srp.toml $E/configs/t11_turn.toml \
  examples/hu-postflop/flop_4bp.toml examples/hu-postflop/flop_3bp.toml examples/hu-postflop/flop_srp.toml \
  $E/configs/flop1.toml $E/configs/t11_flop2.toml \
  > $E/storage-by-street-20261110/results/storage.jsonl
python $E/tools/summarize.py storage $E/storage-by-street-20261110/results/storage.jsonl
```

`turn_small`、`flop_4bp`、`flop_3bp`、`flop_srp`はbundledの例。`turn_srp`、`t11_turn`、`flop1`、`t11_flop2`は
過去の実験のconfigを現行のInput構文へ書き直したもの（[`configs/`](../configs/)、各fileの先頭に由来を書いた）。
`t11_turn`は59,379 node、`flop1`は829,242 nodeで、過去の記録と一致する。

## 結果

### streetごとの割合

| 木 | node | action node | storage要素 | f32 GiB | i16-f32avg GiB | flop | turn | river |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| turn_small | 2,271 | 870 | 4,060 | 0.000 | 0.000 | – | 0.69% | 99.31% |
| turn_srp | 9,303 | 3,470 | 3,905,100 | 0.029 | 0.022 | – | 0.44% | 99.56% |
| t11_turn | 59,379 | 20,482 | 26,007,300 | 0.194 | 0.145 | – | 0.17% | 99.83% |
| flop_4bp | 565,064 | 209,736 | 15,704,636 | 0.117 | 0.089 | 0.01% | 1.59% | 98.40% |
| flop_3bp | 3,087,614 | 1,107,524 | 271,340,550 | 2.022 | 1.520 | 0.00% | 0.61% | 99.39% |
| flop_srp | 1,164,212 | 434,540 | 496,960,290 | 3.703 | 2.779 | 0.00% | 0.40% | 99.60% |
| flop1 | 829,242 | 335,460 | 352,364,670 | 2.625 | 1.970 | 0.00% | 0.45% | 99.55% |
| t11_flop2 | 471,738 | 193,296 | 40,456,752 | 0.301 | 0.227 | 0.01% | 0.99% | 99.00% |

割合は要素数で数えた。byteの割合も小数第2位まで同じである（node単位のscaleが全体の0.1%未満のため）。

### streetごとの量（bundledのflop木）

| 木 | street | action node | 要素 | 平均hand数 | 平均action数 | f32 MiB | i16-f32avg MiB |
|---|---|---:|---:|---:|---:|---:|---:|
| flop_4bp | flop | 16 | 1,606 | 36.5 | 2.75 | 0.0 | 0.0 |
| flop_4bp | turn | 2,744 | 250,390 | 36.5 | 2.50 | 1.9 | 1.4 |
| flop_4bp | river | 206,976 | 15,452,640 | 36.5 | 2.05 | 117.9 | 89.2 |
| flop_3bp | flop | 26 | 7,215 | 97.5 | 2.85 | 0.1 | 0.0 |
| flop_3bp | turn | 6,762 | 1,653,015 | 97.5 | 2.51 | 12.6 | 9.5 |
| flop_3bp | river | 1,100,736 | 269,680,320 | 97.5 | 2.51 | 2,057.5 | 1,547.3 |
| flop_srp | flop | 8 | 9,150 | 457.5 | 2.50 | 0.1 | 0.1 |
| flop_srp | turn | 1,764 | 1,972,740 | 457.5 | 2.44 | 15.1 | 11.3 |
| flop_srp | river | 432,768 | 494,978,400 | 457.5 | 2.50 | 3,776.4 | 2,833.9 |

全8本の表は`python tools/summarize.py storage results/storage.jsonl`で出る。

### riverの平均戦略を持たない場合の見積り

括弧内は同じ木のf32 storageに対する倍率。実装はなく、要素数からの計算である。

| 木 | f32 | f32でriverの平均戦略なし | i16-f32avg | 同、riverはi16のregretだけ | flop・turnはf32、riverはi16のregretだけ |
|---|---:|---:|---:|---:|---:|
| turn_srp | 0.029 GiB | 0.015 GiB（0.502倍） | 0.022 GiB（0.750倍） | 0.007 GiB（0.253倍） | 0.007 GiB（0.254倍） |
| t11_turn | 0.194 GiB | 0.097 GiB（0.501倍） | 0.145 GiB（0.750倍） | 0.049 GiB（0.251倍） | 0.049 GiB（0.252倍） |
| flop_4bp | 0.117 GiB | 0.059 GiB（0.508倍） | 0.089 GiB（0.757倍） | 0.031 GiB（0.265倍） | 0.031 GiB（0.269倍） |
| flop_3bp | 2.022 GiB | 1.017 GiB（0.503倍） | 1.520 GiB（0.752倍） | 0.516 GiB（0.255倍） | 0.519 GiB（0.257倍） |
| flop_srp | 3.703 GiB | 1.859 GiB（0.502倍） | 2.779 GiB（0.750倍） | 0.935 GiB（0.252倍） | 0.938 GiB（0.253倍） |
| flop1 | 2.625 GiB | 1.319 GiB（0.502倍） | 1.970 GiB（0.750倍） | 0.663 GiB（0.253倍） | 0.666 GiB（0.254倍） |
| t11_flop2 | 0.301 GiB | 0.152 GiB（0.505倍） | 0.227 GiB（0.752倍） | 0.078 GiB（0.257倍） | 0.078 GiB（0.260倍） |

- 「riverはi16のregretだけ」はriverを1要素2 byte + 1 nodeあたり4 byteとした値。現行の`i16`（1.855 GiB、`flop_srp`）の
  ほぼ半分で、`i16-f32avg`の約0.34倍にあたる。
- 右端の列は、flop・turnをf32（regretも平均もf32）のままにしてもbyteがほぼ変わらないことを示す
  （`flop_srp`で+3 MiB）。B3の「上位streetだけ高精度」はbyteの面では無料に近い。

## 保存物

- [`results/storage.jsonl`](results/storage.jsonl): 1木1行のJSON（street別のnode・要素・byte、見積り）。
- [`manifest.json`](manifest.json): source revision、toolchain、probeとconfigのSHA-256、コマンド。
