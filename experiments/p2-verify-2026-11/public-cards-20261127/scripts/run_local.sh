#!/usr/bin/env bash
# Runs one stage of the fixed-line L1 matrix on this PC with the recorded runner
# (experiments/p2-abstraction-2026-11/bench/aws/matrix_run.py, unchanged).
#
# usage: run_local.sh STAGE COND...      STAGE = repro | d1 | b128 | b128t | threads, COND = K1 | K3 | K6
#
# CPUS is the thread budget (default 16); a spec's variant takes its own number of threads, so CPUS / threads
# steps run at once. b128t holds the 128-board steps that run one at a time (CPUS=12, 12 threads): two of them at
# once did not fit in this PC's memory.
#
# Inputs are those uploaded for Step 4 B1 (UP: b1-input-COND.tgz and the two EHS2 tables). Outputs go to
# H/STAGE/COND (matrix_run's results folder: out/BAND/own-VARIANT/diagN.txt). Both are local-only.
# The binaries are the release examples of this worktree (build them first):
#   cargo build --release -p mw-preflop --example trunk_solve --example l1_leaf_diag
set -Eeuo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../../.." && pwd)
H=${H:-E:/solvers-data/p2-verify/public-cards}
UP=${UP:-E:/solvers-data/p2-verify/step4/b1/cloud/step4-b1/upload}
BIN=${CARGO_TARGET_DIR:-E:/solvers-data/p2-verify/target}/release/examples
CPUS=${CPUS:-16}
stage=$1
shift
mkdir -p "$H"
for c in "$@"; do
  inp=$H/input-$c
  if [[ ! -f $inp/eval-tree.toml ]]; then
    mkdir -p "$inp"
    tar -xzf "$UP/b1-input-$c.tgz" -C "$inp"
    cp "$UP/v2-f32-t32-r32.postcard" "$UP/v2-f128-t128-r128.postcard" "$inp/"
  fi
  tables=$H/tables-$c
  if [[ ! -d $tables ]]; then
    "$BIN/trunk_solve.exe" --config "$inp/eval-tree.toml" --leaf-model l1 --ehs2-cache "$inp/v2-f32-t32-r32.postcard" \
      --l1-relative "8x2:$inp/v2-f128-t128-r128.postcard" --iterations 1 --eval-every 0 --tables-dir "$tables" \
      > "$H/tables-$c.log" 2>&1
  fi
  echo "$(date -u +%FT%TZ) $stage $c start"
  python "$REPO/experiments/p2-abstraction-2026-11/bench/aws/matrix_run.py" --input "$inp" --results "$H/$stage/$c" \
    --spec "$HERE/spec-$stage-$c.json" --solver "$BIN/trunk_solve.exe" --diag "$BIN/l1_leaf_diag.exe" \
    --tables "$tables" --cpus "$CPUS" --time none
  echo "$(date -u +%FT%TZ) $stage $c done"
done
