# solvers — No-Limit Hold'emソルバー

[English](README.md) | 日本語

この配布には、heads-up postflop（flop・turn・river）と、
2〜9人のPreflop（cash・トーナメントICM）を解くソルバーが入っています。

## 起動する

### Windows

`start-gui.cmd`をダブルクリックします。ブラウザーでGUIが開きます。

Windowsの警告が出たら、**詳細情報**→**実行**を選びます。
または、ダウンロードしたzipを右クリック→**プロパティ**→**許可する**にチェックを入れてから、展開し直します。

起動しない場合や、すぐにエラーで止まる場合は、`-compat`付きのzipを使ってください。古いCPU（AVX2非対応）向けの版です。

### macOS

**ターミナル**を開いて`cd `と入力し（`cd`の後に空白）、このフォルダーをターミナルにドラッグしてEnterを押します。
続けて次の2行を実行します。ブラウザーでGUIが開きます。

```sh
xattr -dr com.apple.quarantine .
sh start-gui.sh
```

1行目で、未署名のアプリを止めるmacOSの仕組み（Gatekeeper）を、このフォルダーだけ解除します。

### Linux

このフォルダーで`sh start-gui.sh`を実行します。
起動しない場合は、`-compat`付きの版を使ってください。古いCPU（AVX2非対応）向けです。

## GUIで解く

1. **Setup**で局面を設定します。最初は表示されている例のままでもかまいません。右側の**Validation**に、必要なメモリが表示されます。
2. 右上の**Solve**を押します。
3. **Runs**で進み具合を確かめます。終わるまで待ちます。
4. **Results**で戦略とEVを見ます。

最初はheads-up postflopの画面です。Preflopを解くときは、**Setup**の上部で**Preflop**を選びます。
最初の1回は、**Load template**の小さい例`3max_smoke`がおすすめです。初回は表を作るため、数分かかります。

heads-up postflopでは、profileパネルでlock・incentive・frequency targetを設定できます。Resultsの
**Lock & re-solve**で再solveでき、Setupでは保存済みrunの上流戦略を固定できます。

GUIを使っている間は、起動したときに開いた黒いウィンドウ（ターミナル）を閉じないでください。
閉じると終了します。結果はこのフォルダーの`runs/`に残ります。

## コマンドラインでPreflopを解く

展開したフォルダーで、同梱のショートスタック3人卓の例を実行します。
WindowsのPowerShellでは`./solvers`を`.\solvers.exe`に読み替えてください。

```sh
./solvers validate examples/mw-preflop/3max_smoke.toml --resources
./solvers solve examples/mw-preflop/3max_smoke.toml --out runs/preflop
./solvers browse runs/preflop/solution.mwsol
```

`runs/preflop`がすでにあれば、別の出力先を指定してください。初回はshowdownの表を
作るため時間がかかることがあります。Postflopに判断がある木では強さの表（EHS²）も
作ります。表は同梱していません。次回からは利用者のキャッシュに保存された表を
再利用します。空き容量を確保するか、`SOLVERS_CACHE_DIR`で空きのある書き込み可能な
フォルダーを指定してください。この例は動作を確認するためのもので、戦略の品質を
保証しません。

保存したPreflopの解でlineとflopを選び、heads-up postflopの入力を作るには、
`solvers derive --help`を参照してください。

## 詳しく知りたいとき

CLIの使い方などは、[利用ガイド](https://github.com/HIRO15254/solvers/blob/main/docs/user-guide.jp.md)にあります。

## ライセンス

MIT OR Apache-2.0のどちらかを選べます。第三者のライセンス表記は`THIRD-PARTY-LICENSES.txt`にあります。
