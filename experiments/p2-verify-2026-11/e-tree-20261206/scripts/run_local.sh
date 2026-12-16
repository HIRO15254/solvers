#!/usr/bin/env bash
# Runs the e-tree comparison on this PC (user decision, 2026-12-06) for one table: K=K1 (6-max Cash Preflop
# Symmetric 100bb Product, default) or K=K6 (6-max Tournament ICM Preflop Asymmetric Product).
#
# usage: [K=K6] run_local.sh [p1|p2]...      default: p1 p2
#
#   p1  HU Postflop solver answers of the e tree: the 3bet/4bet tasks (p1-K, 2 jobs x 8 threads) and, when built,
#       the SRP line (p1-K-srp, 1 job x 16 threads), with the recorded runner
#       (experiments/p2-abstraction-2026-11/bench/aws/p1_run.py). Solves are admitted within P1_BUDGET_GIB (default
#       26 of this PC's 32 GiB): two e-tree SRP solves (about 13 GiB each) at once ran out of memory.
#   p2  fixed-line retraining and diagnosis of the condition, 50% and e trees (p2-K-{cond,r50,e100}) with the
#       recorded runner (matrix_run.py, unchanged): the lines of spec-K.json, 4 threads each, 4 at once.
#
# Inputs are built by make_inputs.py under E (local-only); outputs go to E/results. Both runners resume.
# Binaries: solvers.exe and the release examples of this worktree
#   cargo build --release -p mw-preflop --example trunk_solve --example l1_leaf_diag
set -Eeuo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../../.." && pwd)
E=${E:-E:/solvers-data/p2-verify/e-tree}
K=${K:-K1}
TARGET=${CARGO_TARGET_DIR:-E:/solvers-data/p2-verify/target}
BENCH=$REPO/experiments/p2-abstraction-2026-11/bench/aws
R=$E/results
mkdir -p "$R"
stages=("$@")
[[ ${#stages[@]} -gt 0 ]] || stages=(p1 p2)
for stage in "${stages[@]}"; do
  case $stage in
    p1)
      for inp in p1-$K p1-$K-srp; do
        [[ -d $E/$inp ]] || continue
        echo "$(date -u +%FT%TZ) p1 $inp start"
        threads=8 jobs=2
        [[ $inp != *-srp ]] || threads=16 jobs=1
        python "$BENCH/p1_run.py" "$E/$inp" "$R/$inp" --solvers "$TARGET/release/solvers.exe" --threads $threads \
          --jobs $jobs --memory-budget-gib "${P1_BUDGET_GIB:-26}"
        echo "$(date -u +%FT%TZ) p1 $inp done"
      done
      ;;
    p2)
      for tree in cond r50 e100; do
        echo "$(date -u +%FT%TZ) p2 $K $tree start"
        python "$BENCH/matrix_run.py" --input "$E/p2-$K-$tree" --results "$R/p2-$K-$tree" --spec "$E/spec-$K.json" \
          --solver "$TARGET/release/examples/trunk_solve.exe" --diag "$TARGET/release/examples/l1_leaf_diag.exe" \
          --tables "$E/tables" --cpus 16 --time none
        echo "$(date -u +%FT%TZ) p2 $K $tree done"
      done
      ;;
    *) echo "unknown stage $stage" >&2; exit 2 ;;
  esac
done
