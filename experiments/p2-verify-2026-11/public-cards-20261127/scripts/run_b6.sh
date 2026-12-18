#!/usr/bin/env bash
# Solves B6 (heads-up 20 BB with Postflop, examples/bench/hu_20bb_postflop.toml) jointly, Preflop and Postflop,
# with the recommended cards (bundled flop groups, no per-leaf groups) under both populations and several board
# seeds, to see how far the Preflop strategy moves between the populations compared with between seeds.
#
# usage: run_b6.sh OUT_DIR ITERATIONS SEED...
#
# Writes OUT_DIR/{board,public}-sSEED.{json,profile.json,log}. Compare with
#   python ../../n6-crossplay-20261119/scripts/l0_distance.py A.profile.json B.profile.json --seats BTN,BB
set -Eeuo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../../.." && pwd)
BIN=${CARGO_TARGET_DIR:-E:/solvers-data/p2-verify/target}/release/examples
EHS=${EHS:-$LOCALAPPDATA/solvers/ehs2}
THREADS=${THREADS:-4}
out=$1
iterations=$2
shift 2
mkdir -p "$out"
for seed in "$@"; do
  for population in board public; do
    name=$population-s$seed
    # A finished solve is kept.
    [[ ! -f $out/$name.json ]] || continue
    "$BIN/trunk_solve.exe" --config "$REPO/examples/bench/hu_20bb_postflop.toml" --leaf-model l1 \
      --ehs2-cache "$EHS/v2-f32-t32-r32.postcard" --l1-cards "recommended:$EHS/v2-f128-t128-r128.postcard" \
      --l1-leaf-flop-groups none --l1-relative-population "$population" --threads "$THREADS" \
      --l1-seed "$seed" --seed "$seed" --iterations "$iterations" --eval-every "$iterations" \
      --l1-eval-boards 4096 --l1-eval-sampling stratified --print-every 500 \
      --output "$out/$name.json" --output-profile "$out/$name.profile.json" > "$out/$name.log" 2>&1
    echo "$(date -u +%FT%TZ) $name done"
  done
done
