# ライセンス方針

このリポジトリは **MIT OR Apache-2.0** のどちらかを選んで利用できる。第三者の部品にはそれぞれのライセンスを適用する。

## 第三者の部品

| 出どころ | ライセンス | 用途 |
|---|---|---|
| `aya_poker`（crates.io） | Zlib OR Apache-2.0 OR MIT | 役の判定 |
| `tiny_http` 0.12.0（crates.io、`third_party/tiny_http`に取り込み） | MIT OR Apache-2.0 | daemonのHTTP server。変更は[パッチの記録](third_party/tiny_http/PATCHES.md)にある |
| `rayon`、`serde`、`clap`、`rustc-hash`など（crates.io） | 各部品の表記に従う | CLI・daemonの依存。全件は`THIRD-PARTY-LICENSES.txt`にある |
| CFR+、DCFR、MCCFRなどの論文 | 対象外（方式の参照） | コードは独自に実装する。出典は仕様・開発文書に記す |
| Tabler Icons 3.34.1 | MIT（`LICENSE-TablerIcons.txt`） | GUIのアイコン用font。Crystの正本から複製 |
| JetBrains Mono 2.211 | SIL OFL 1.1（`OFL-JetBrainsMono.txt`） | GUIの等幅font。Crystの正本から複製したLatin subset |
| Noto Sans JP 2.004 | SIL OFL 1.1（`OFL-NotoSansJP.txt`） | GUIの日本語font。Google Fontsの固定した版からFontToolsとBrotliでLatin・かな・JIS第1水準を含むsubsetを作成 |
| React、React DOM、scheduler、CodeMirror 6、Lezerとその実行時依存（npm） | MIT | GUIとTOML editor。版と表記は`THIRD-PARTY-LICENSES.txt`にある |
| smol-toml 1.9.1（npm） | BSD-3-Clause | GUIでのTOMLの読み込み |

Crystの部品とtokenは利用者の自作物で、このリポジトリと同じライセンスで配布する
（[v0.1.0の配布計画](docs/plans/release-v0.1.jp.md)のRD5）。fontの出典、版、加工方法は
[CrystのREADME](web/vendor/cryst/README.md)にある。元のライセンス文は`web/vendor/cryst/fonts/`に置き、配布archiveでは`THIRD-PARTY-LICENSES.txt`に収録する。

## 配布に含めるデータ

配布の組み立ては[Release workflow](.github/workflows/release.yml)と[`packaging/package.sh`](packaging/package.sh)で決める。

| 配布先 | 内容と出どころ |
|---|---|
| `examples/mw-preflop/3max_smoke.toml` | このリポジトリで作った、少ないstackの3人卓の動作確認用の入力。 |
| `ui/index.html`、`ui/assets/` | `web/index.html`と`web/src/`をViteでbundleしたHTML・JavaScript・CSS、上表の3つのWOFF2。Crystの部品とtoken、固定したnpm実行時依存もbundleに入る。 |
| GUIのJavaScript内の入力例 | `web/src/lib/config.ts`が`examples/hu-postflop/`と`examples/mw-preflop/`のTOMLをそのまま取り込む。`flop_srp.toml`・`flop_3bp.toml`・`flop_4bp.toml`は公開された木の形を参考にbet sizeを設定した例で、外部の解の戦略・頻度・EV・rangeは含まない。 |
| `ui/guide/*.png` | このGUIで撮った手引き用の画像。`web/public/guide/`から9枚をコピーする。 |
| 実行ファイル内のflopの49群 | `flop_groups_k49.txt`を`include_str!`で組み込む。`crates/mw-preflop/examples/flop_features.rs`で、このsolverが計算した128組のEHS²表から1,755種のflopの特徴を出し、`experiments/p2-method-2026-10/gtow-fixed/flop_subset.py`の層別・重み付きk-medoids（seed 0）で群を作った。道具を置いたdirectoryの名によらず、入力には外部の解を使わない。 |
| archive直下の文書と起動script | `LICENSE-MIT`、`LICENSE-APACHE`、`CHANGELOG.md`と、`packaging/`の`README.md`、`README.jp.md`、OSに応じた`start-gui.cmd`か`start-gui.sh`。 |
| `THIRD-PARTY-LICENSES.txt` | 下の手順で固定したRust・npm依存と同梱fontの表記を集めたもの。 |

Preflopのshowdown表とEHS²表は同梱しない。solverが必要になったときに計算し、利用者のcacheに保存する。

## GTO Wizardの資料

GTO Wizardの解と、解から取り出した戦略・頻度・EV・rangeは研究用に手元だけに置く。
[`packaging/gtow-local-only.json`](packaging/gtow-local-only.json)の対象は[`.gitignore`](.gitignore)で除外し、配布しない。
配布する入力、GUIのbundle、実行ファイルに組み込むデータも同じ扱いとする。既存のGit履歴は書き換えない。

- Gitが追跡する文書や研究記録には、除外一覧の外にもGTO Wizardの比較結果や利用者の観察を引用した箇所が残る。該当するファイルはrelease archiveに入らない。引用を残すか外すかは利用者が決める。
- `web/src/lib/actions.ts`の行動色はGTO Wizardの画面から採った。解の値ではないが、GUIと手引きの`results.png`・`tree-viewer.png`に入る。このまま使うか、配布前にGUIの手順で配色と画像を差し替えるかを利用者が決める。

## 第三者表記の更新

WindowsのGit Bashで`sh packaging/third-party.sh`を実行する。書き込まずに照合するには`--check`を付ける。
この道具は、両solverを含むCLI・daemonの既定のCargo依存とbuild依存、Web GUIの実行時依存、同梱fontを使う。
開発・試験専用の依存は含めない。確認済みの許諾条件だけを受け入れ、未知の条件やGPL・AGPL・LGPL・MPLを検出すると失敗する。
Cargoはbuild依存をhostごとに解決し、Windowsの依存集合が配布先の中で最も広い。Release workflowもWindowsで照合する。

## 投稿の規則

第三者のコード・素材を入れるPRには、出どころとライセンスを書き、上の表にも加える。
