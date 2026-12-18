# M2: riverの平均戦略を持たないprofileの品質（2026-11-10）

[改善案の調査](../../../docs/research/2026-11-10-p1-improvement-survey.jp.md)のB1（riverの平均戦略を持たず、
riverはregretから出した現在の戦略を使う）が品質を保てるかを、実装の前に測る。
既定のDCFRの1本のrunの同じ反復で、次の3つのprofileの厳密なexploitabilityを比べた。

- (a) 全nodeが平均戦略（製品が報告する値）
- (b) flop・turnは平均戦略、riverは現在の戦略（regret matching）
- (c) 全nodeが現在の戦略

再現状態: **verified**（4本とも手元で数秒〜約3分。`flop_srp`は手元の制限を超えるため未実行）。

## 結論

- **B1をそのまま（riverはDCFRの現在の戦略）採ると品質が保てない。** (a)が0.1% potに届いた反復で、
  (b)は0.83〜3.22% pot、(a)の9〜34倍である。4本の木すべてで、測った範囲（(a)が0.02〜0.04% potになるまで）に
  (b)は0.3% potに届かなかった。
- (b)は(c)とほぼ同じ値になる。現在の戦略のexploitabilityはほとんどriverから来ており、
  flop・turnを平均戦略にしても下がらない。
- (b)が1% potに届く反復は、(a)が1% potに届く反復の2.5〜4.6倍（`t11_turn`は1,000反復まででは届かない）。
  反復を増やして補う案は、1反復が軽くなる分（調査の見積りで最大2割程度）では取り返せない。
- [M1](../storage-by-street-20261110/README.md)が示したとおり記憶の見込み（f32でほぼ半分）は成り立つので、
  残る道は「riverの平均の代わりになるもの」を別に用意する案である（調査のB2: 現在の戦略のsnapshotの平均、など）。
  それはこの計測の範囲外で、設計の判断が要る。

## 方法

- source: `3b0b3042`。製品codeは変更していない。
- 計測は実験専用の[`p1_probe`](../tools/p1_probe.rs)の`run --hybrid`。configのalgorithm（既定のDCFR、
  α 1.25、β 0.5、γ 4、reset無し）、CFR演算はf32（既定）、storageは`f32`に固定。評価は製品と同じf64の厳密BR
  （`Solver::evaluate`）。
- (b)と(c)は、対象nodeの戦略和を一時的に現在の戦略で上書きしてから製品の評価を呼び、直後に元の戦略和へ戻す。
  現在の戦略は製品の`regret_matching`で出す。戻した後の(a)とsolveの続きには影響しない
  （上書きの前に取った写しをそのまま書き戻す）。
- 評価は一定の反復ごと。(a)が0.1% pot以下になった反復をTとして、その`--beyond`倍まで続けた。
- 値は開始時のpotに対する%（両seatのBR利得の平均、製品の報告と同じ定義）。
- 機械: 手元のWindows 11 PC（i7-10700KF、8 core / 16 thread、RAM 32 GB）。Rust 1.97.0、`target-cpu=native`。
  **時間は手元の値で参考にとどまる。** 速度の採否には使わない。

```sh
sh experiments/p1-improve-2026-11/tools/build_probe.sh
E=experiments/p1-improve-2026-11; R=$E/river-current-profile-20261110/results
./target/release/p1_probe.exe run $E/configs/turn_srp.toml --threads 8 --every 10 --beyond 2 --hybrid --json $R/turn_srp.json
./target/release/p1_probe.exe run $E/configs/t11_turn.toml --threads 16 --every 20 --beyond 1.5 --hybrid --json $R/t11_turn.json
./target/release/p1_probe.exe run examples/hu-postflop/flop_4bp.toml --threads 16 --every 10 --beyond 2 --hybrid --json $R/flop_4bp.json
./target/release/p1_probe.exe run examples/hu-postflop/flop_3bp.toml --threads 16 --every 20 --beyond 1.3 --hybrid --json $R/flop_3bp.json
python $E/tools/summarize.py hybrid $R/flop_3bp.json
```

| 木 | 由来 | storage要素 | riverの割合 | 反復 | solveの時間（手元） |
|---|---|---:|---:|---:|---:|
| turn_srp | bundledの`flop_srp`のturn（x-x後、`Ks 7h 2d 3c`） | 3,905,100 | 99.56% | 760 | 3.5秒 |
| t11_turn | T11のTurn（PDCFR+試作の比較に使った木） | 26,007,300 | 99.83% | 1,000 | 26.5秒 |
| flop_4bp | bundled | 15,704,636 | 98.40% | 220 | 5.9秒 |
| flop_3bp | bundled | 271,340,550 | 99.39% | 500 | 145.5秒 |

## 結果

### (a)が目標に届いた反復での3つの値（% pot）

| 木 | 反復 | (a) 平均 | (b) riverだけ現在の戦略 | (c) 全部現在の戦略 | (b)/(a) |
|---|---:|---:|---:|---:|---:|
| turn_srp | 230（0.3%） | 0.2744 | 4.9211 | 4.9919 | 17.9 |
| turn_srp | 380（0.1%） | 0.0972 | 1.7878 | 1.7785 | 18.4 |
| turn_srp | 760（最後） | 0.0289 | 0.6416 | 0.7704 | 22.2 |
| t11_turn | 380（0.3%） | 0.2679 | 5.4797 | 5.4069 | 20.5 |
| t11_turn | 660（0.1%） | 0.0952 | 3.2232 | 3.1828 | 33.9 |
| t11_turn | 1,000（最後） | 0.0433 | 1.2452 | 1.2382 | 28.7 |
| flop_4bp | 70（0.3%） | 0.2647 | 1.1838 | 1.5066 | 4.5 |
| flop_4bp | 110（0.1%） | 0.0877 | 0.8263 | 0.9369 | 9.4 |
| flop_4bp | 220（最後） | 0.0225 | 0.3503 | 0.4311 | 15.5 |
| flop_3bp | 260（0.3%） | 0.2564 | 3.3649 | 2.6110 | 13.1 |
| flop_3bp | 380（0.1%） | 0.0897 | 1.3687 | 1.2606 | 15.3 |
| flop_3bp | 500（最後） | 0.0442 | 0.8209 | 0.7969 | 18.6 |

(a)が下がるほど(b)/(a)は大きくなる。(b)は(a)より遅く、かつ振動しながら下がる
（`t11_turn`の600反復で4.45%、500反復の3.32%より悪い）。

### 目標に最初に届いた反復

「–」は測った範囲で届かなかったことを示す。

| 木 | 目標 % pot | (a) | (b) | (c) |
|---|---:|---:|---:|---:|
| turn_srp | 1.0 | 130 | 520 | 520 |
| turn_srp | 0.3 | 230 | – | – |
| turn_srp | 0.1 | 380 | – | – |
| t11_turn | 1.0 | 180 | – | – |
| t11_turn | 0.3 | 380 | – | – |
| t11_turn | 0.1 | 660 | – | – |
| flop_4bp | 1.0 | 40 | 100 | 110 |
| flop_4bp | 0.5 | 50 | 160 | 200 |
| flop_4bp | 0.3 | 70 | – | – |
| flop_4bp | 0.1 | 110 | – | – |
| flop_3bp | 1.0 | 100 | 460 | 440 |
| flop_3bp | 0.3 | 260 | – | – |
| flop_3bp | 0.1 | 380 | – | – |

### 反復ごとの値（`flop_3bp`、抜粋）

| 反復 | (a) 平均 | (b) riverだけ現在の戦略 | (c) 全部現在の戦略 | (b)/(a) |
|---:|---:|---:|---:|---:|
| 40 | 5.0515 | 16.9861 | 17.3625 | 3.4 |
| 80 | 1.4321 | 8.9776 | 10.9559 | 6.3 |
| 120 | 0.8173 | 15.2616 | 26.2408 | 18.7 |
| 160 | 1.0107 | 9.7859 | 10.5196 | 9.7 |
| 200 | 0.5154 | 6.3688 | 5.4910 | 12.4 |
| 240 | 0.3135 | 4.2328 | 3.2199 | 13.5 |
| 280 | 0.2098 | 2.7528 | 2.2219 | 13.1 |
| 320 | 0.1447 | 1.9700 | 1.6894 | 13.6 |
| 360 | 0.1040 | 1.5194 | 1.3711 | 14.6 |
| 380 | 0.0897 | 1.3687 | 1.2606 | 15.3 |
| 400 | 0.0783 | 1.2276 | 1.1385 | 15.7 |
| 440 | 0.0613 | 1.0283 | 0.9754 | 16.8 |
| 480 | 0.0489 | 0.8825 | 0.8514 | 18.0 |
| 500 | 0.0442 | 0.8209 | 0.7969 | 18.6 |

全反復の値は`results/*.json`の`checkpoints`にあり、`python tools/summarize.py hybrid results/<木>.json`で表になる。

## 実行しなかったもの

- `flop_srp`（f32 3.7 GiB、0.1% potまで手元で10分を超える見込み）。手元の実行の上限
  （1本10分程度、RAMの半分まで）を超えるため実行していない。4本の傾向が揃っているので結論は変わらない見込みだが、未確認である。
- B2（riverの現在の戦略のsnapshotの平均）の品質。snapshotの間隔・重み・保存先を決める必要があり、計測の指示の範囲外。

## 保存物

- [`results/`](results/): 木ごとのJSON（反復ごとの3つの値、seat別のBR利得とEV、評価と上書きの時間）と`flop_3bp`のlog。
- [`manifest.json`](manifest.json): source revision、toolchain、probeとconfigのSHA-256、コマンド。
