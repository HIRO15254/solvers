#!/usr/bin/env bash
# Solves a public benchmark tree jointly (Preflop and Postflop) with the recommended cards (bundled flop groups, no
# per-leaf groups, the product's K4 sampling) and scores the saved solution on physical deals
# (trunk_solve --real-deals: the model's value, the physical value and the fitted Preflop responses).
#
# usage: run_local.sh solve NAME CONFIG ITERATIONS [trunk_solve flags...]
#        run_local.sh score NAME CONFIG BOARDS DEALS FIT_BOARDS FIT_DEALS [trunk_solve flags...]
#
# CONFIG is relative to the repository root. solve writes OUT/NAME.{json,profile.json,postflop.bin,log} and keeps
# OUT/NAME.state to resume from; score reads them and writes OUT/NAME.real.{json,log}.
# Environment: OUT (E:/solvers-data/p2-verify/real-deal), THREADS (12), SEED (1, solve), EVAL_SEED (0), REAL_SEED (0),
# FIT_SEED (1), TAG (real, the suffix of the score files).
set -Eeuo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../../.." && pwd)
BIN=${CARGO_TARGET_DIR:-E:/solvers-data/p2-verify/target}/release/examples
EHS=${EHS:-$LOCALAPPDATA/solvers/ehs2}
TABLES=${TABLES:-E:/solvers-data/p2-verify/public-cards/p2d15/cache/p2-trunk}
OUT=${OUT:-E:/solvers-data/p2-verify/real-deal}
mode=$1
name=$2
config=$REPO/$3
shift 3
mkdir -p "$OUT"
common=(--config "$config" --leaf-model l1 --tables-dir "$TABLES" --ehs2-cache "$EHS/v2-f32-t32-r32.postcard"
  --l1-cards "recommended:$EHS/v2-f128-t128-r128.postcard" --l1-leaf-flop-groups none --threads "${THREADS:-12}"
  --l1-eval-sampling stratified)
case $mode in
solve)
  iterations=$1
  shift
  "$BIN/trunk_solve.exe" "${common[@]}" --l1-seed "${SEED:-1}" --seed "${SEED:-1}" \
    --solver-k4-samples 256 --solver-k4-min-samples 16 --iterations "$iterations" --eval-every "$iterations" \
    --l1-eval-boards 4096 --print-every 100 --state "$OUT/$name.state" --state-every 900 \
    --output "$OUT/$name.json" --output-profile "$OUT/$name.profile.json" \
    --output-postflop "$OUT/$name.postflop.bin" "$@" > "$OUT/$name.log" 2>&1
  ;;
score)
  boards=$1
  deals=$2
  fit_boards=$3
  fit_deals=$4
  shift 4
  tag=${TAG:-real}
  "$BIN/trunk_solve.exe" "${common[@]}" --evaluate-profile "$OUT/$name.profile.json" \
    --evaluate-postflop "$OUT/$name.postflop.bin" --l1-eval-boards "$boards" --l1-eval-seed "${EVAL_SEED:-0}" \
    --l1-eval-control false --l1-eval-regression false --real-deals "$deals" --real-seed "${REAL_SEED:-0}" \
    --real-fit-boards "$fit_boards" --real-fit-deals "$fit_deals" --real-fit-seed "${FIT_SEED:-1}" \
    --output "$OUT/$name.$tag.json" "$@" > "$OUT/$name.$tag.log" 2>&1
  ;;
*)
  echo "usage: run_local.sh solve|score NAME CONFIG ..." >&2
  exit 2
  ;;
esac
echo "$(date -u +%FT%TZ) $mode $name done"
