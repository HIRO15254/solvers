#!/usr/bin/env bash
# Retrains the flop approximation of the 50% and e trees with finer hand groupings on this PC (user decision,
# 2026-12-08). Inputs, tables and the current-grouping results are those of the e-tree comparison (E, local-only).
#
# usage: run_hands.sh [K:TREE]...      default: K1:r50 K6:r50 K1:e100 K6:e100
#   K     K1 (6-max Cash Preflop Symmetric 100bb Product) or K6 (6-max Tournament ICM Preflop Asymmetric Product)
#   TREE  r50 (the 50% tree: forms boards, draw, fine; 8 threads, 2 at once) or
#         e100 (the e tree: forms draw, fine; 16 threads, 1 at once: one finer e-tree retraining needs about 13 GB)
#
# The forms and their flags are those of make_specs.py, which writes H/spec-K-TREE.json. Each K:TREE writes its
# results to H/results/p2-K-TREE with the recorded runner (experiments/p2-abstraction-2026-11/bench/aws/matrix_run.py,
# unchanged), which resumes. The cloud job (job_hands.sh) uses the same specs with 8 threads on the e tree.
# Binaries: cargo build --release -p mw-preflop --example trunk_solve --example l1_leaf_diag
set -Eeuo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../../.." && pwd)
E=${E:-E:/solvers-data/p2-verify/e-tree}
H=${H:-E:/solvers-data/p2-verify/hand-split}
TARGET=${CARGO_TARGET_DIR:-E:/solvers-data/p2-verify/target}
BENCH=$REPO/experiments/p2-abstraction-2026-11/bench/aws
mkdir -p "$H/results"
python "$HERE/make_specs.py" --e "$E" --out "$H" --e100-threads 16
runs=("$@")
[[ ${#runs[@]} -gt 0 ]] || runs=(K1:r50 K6:r50 K1:e100 K6:e100)
for run in "${runs[@]}"; do
  K=${run%%:*} tree=${run#*:}
  echo "$(date -u +%FT%TZ) $K $tree start"
  python "$BENCH/matrix_run.py" --input "$E/p2-$K-$tree" --results "$H/results/p2-$K-$tree" --spec "$H/spec-$K-$tree.json" \
    --solver "$TARGET/release/examples/trunk_solve.exe" --diag "$TARGET/release/examples/l1_leaf_diag.exe" \
    --tables "$E/tables" --cpus 16 --time none
  echo "$(date -u +%FT%TZ) $K $tree done"
done
