# 2026年9月Multiway実験の共有スクリプト

[実験索引](../README.md)にある記録の集計と再検証に必要なスクリプトを保持する。現在の開発手順ではない。スクリプトの内容と、記録が固定したSHA-256は変えていない。

| ファイル | 当時の役割 |
|---|---|
| [run_average_sampling_measurement.ps1](run_average_sampling_measurement.ps1) | 実行時間、peak working set、入出力のhashを採取。 |
| [summarize_whole_preflop_deviation.py](summarize_whole_preflop_deviation.py)・[summarize_raised_opponent.py](summarize_raised_opponent.py) | 集約結果の生成。 |
| [summarize_endpoint_deviation.py](summarize_endpoint_deviation.py)・[summarize_preflop_counterfactual.py](summarize_preflop_counterfactual.py)・[summarize_preflop_discount.py](summarize_preflop_discount.py) | 旧方式の集計。共通の補助スクリプトと[専用テスト](tests/)も残す。 |

旧runnerや削除した集計器はタグ `archive/pre-1.0-cleanup` の `experiments/multiway-2026-09/scripts/` を参照。保存済みJSONは旧 `runs/`、`tools/`、`docs/validation/` のパスを固定しているため、再実行には元の配置を復元した隔離環境が必要な場合がある。保持ファイルの検査に限る場合は [quality-evidence/verify.py](../quality-evidence/verify.py) を使う。solverは起動しない。
