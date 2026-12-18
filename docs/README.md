# Solvers documentation

仕様・設計・受入条件・検証証拠はリポジトリ、作業状態はLinearで管理する。
作業を始めるときは[管理先とID対応](status.jp.md)から対象Issueを確認し、該当文書を読む。

本リポジトリは2026-10-04から、共通のInput形式を共有する2製品
（NLH HU Postflop Solver / NLH Multiway Preflop Solver）へ再構築中である。
再構築前の状態はgit tag `archive/pre-two-products-2026-10-04`で参照できる。

| 確認すること | 正本・入口 |
|---|---|
| 全体を短く知る（何を入れ、何を計算し、何が出るか） | [全体の案内](overview.jp.md)。案内であり、正本ではない |
| 共通ルール | [AGENTS.md](../AGENTS.md)、第三者のライセンスは[ライセンス方針](../LICENSE-POLICY.md) |
| 製品の目的・範囲・品質・到達段階・利用者決定 | [製品定義](products.jp.md) |
| 担当・進捗・依存・ブロッカー・次の一手 | [Linear管理先](status.jp.md)。Markdownへ状態を複製しない |
| 目標構成・移行手順・完了条件 | [再構築計画](plans/two-product-restructure.jp.md) |
| 共通Input形式 | [`solvers.nlh/v1`規範](nlh-input-v1.jp.md) |
| 製品の計算と成果物 | [P1規範](hu-postflop.jp.md)、[P2規範](mw-preflop.jp.md) |
| P1の品質検証の参照候補 | [HU Postflop参照候補](plans/hu-postflop-validation/README.md) |
| P1の速度・資源改善の段階と受入条件 | [P1性能計画](plans/p1-performance.jp.md)、[T26後の改善案](research/2026-10-08-p1-t26-improvements.jp.md)、[P1資源効率計画](plans/p1-efficiency.jp.md) |
| P1の改善結果（時間・費用・解の誤差） | [2026年11月の総覧：製品への採否・適用条件・全実験と一次資料](../experiments/p1-improve-2026-11/README.md) |
| P1のNodelock・相手profileの決定・設計方針・段階 | [P1 Nodelock・相手profile計画](plans/p1-nodelock.jp.md)、[既存solverの調査](research/2026-10-28-nodelock-survey.jp.md) |
| P2の方式の再設計（決定・benchmark・段階） | [P2方式の再設計計画](plans/p2-method-redesign.jp.md)、[調査](research/2026-10-06-p2-method-survey.jp.md)、[S4-2b後の改善案](research/2026-10-08-p2-s4-2b-improvements.jp.md)、[3人以上のleafの作り直しの案](research/2026-11-22-p2-multiway-leaf-options.jp.md)、[実験の索引と現在地](../experiments/p2-method-2026-10/README.md)、[実験の物差しの一覧](../experiments/p2-method-2026-10/metrics.md) |
| P1の配布（v0.1.0、v0.2.0）の範囲・成果物・手順 | [v0.1.0の配布計画](plans/release-v0.1.jp.md)、[v0.2.0の配布計画](plans/release-v0.2.jp.md) |
| P2を含む配布の範囲・手順・完了条件 | [P2を含む配布の計画](plans/release-preflop.jp.md)、[3人以上のflopの直しの案（未承認）](research/2026-12-10-p2-multiway-flop-fix.jp.md)、[3人のflopを学習の中で解く形を既定にする仕様の案（未承認）](research/2026-12-16-p2-multiway-flop-spec.jp.md)、[Postflopの値を境界で切る計画](research/2026-12-16-p2-value-boundaries.jp.md)、[設定と部品の棚卸し](research/2026-12-17-p2-surface-inventory.jp.md) |
| 現行solverの構造・実装境界 | [architecture.md](architecture.md) |
| 現行CLI・daemon・protocolとviewer境界 | [app-architecture.md](app-architecture.md) |
| 環境準備・作業手順・検証・引継ぎ・性能計測・リリース | [development.md](development.md)、[作業票テンプレート](plans/task-template.md) |
| 利用方法・結果の読み方 | [user-guide.jp.md](user-guide.jp.md) |

## 公開契約の正本

`solvers.nlh/v1`の入力・計算・成果物は次の規範が正本である。

| 対象 | 規範 |
|---|---|
| `solvers.nlh/v1` 入力 | [nlh-input-v1.jp.md](nlh-input-v1.jp.md) |
| P1 計算・成果物 | [hu-postflop.jp.md](hu-postflop.jp.md) |
| P2 暫定計算・成果物 | [mw-preflop.jp.md](mw-preflop.jp.md) |
| `solvers` / `solversd`のコマンド・flag・exit code・HTTP API | [cli-reference.jp.md](cli-reference.jp.md) |

作業票や計画は公開契約を上書きしない。契約について文書と実装が矛盾するときは、
共通Input・該当製品の規範・CLI規範を基準に差分を記録する。次に実装とtest、最後に補助資料を参照する。
規範変更はAGENTSの同期範囲に従い、実装・test・例・help・形式を同じ変更で揃える。

`crates/cli/src/config_new.rs`にはP1/P2 templateのparse/normalizeと、共通Inputの全key・literalおよびCLIの
公開トークン検査がある。文字列の存在だけでは意味や既定値の一致を保証しないため、契約testも確認する。

## 根拠と証拠

- [実験索引](../experiments/README.md): 現行の既定値の根拠と保存証拠。実行成功と品質認定を区別する。
- 旧ロードマップ（全variant・ML・Nodelock）の調査・計画・R0工程証拠は再構築で削除した。必要な場合はtagから参照する。現行のP1 Nodelockは製品定義D8と上記の計画に従う。

完了日誌・旧計画を現行手順に積み重ねない。必要な採否理由と証拠を残して縮約する。
未追跡・ignoredの固有資料は、Git履歴から復元できると仮定して削除しない。
