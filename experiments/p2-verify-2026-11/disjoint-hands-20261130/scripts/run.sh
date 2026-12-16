#!/usr/bin/env bash
# Yardstick of the experimental --disjoint-hands model on a Preflop tree whose Postflop is checked down (no
# Postflop abstraction, so the only model error is in how the cards are dealt): solves the tree in one model, and
# compares a profile's value in each model with physical deals, by the number of seats left at the end of the hand.
#
# usage: run.sh solve NAME CONFIG ITERATIONS VARIANT
#        run.sh check NAME CONFIG PROFILE [l0_real flags...]
#
# VARIANT is model (the plain trunk model), fold-cards (--fold-cards true) or disjoint-hands (--fold-cards true
# --disjoint-hands true). CONFIG is relative to the repository root. PROFILE is `uniform` or the NAME of a solve.
# solve writes OUT/NAME.{json,profile.json,log}; check writes OUT/NAME.VARIANT.{json,log} for all three variants.
# The responses fitted on physical deals do not depend on the model, so only the first variant (model) fits them.
# Environment: OUT (E:/solvers-data/p2-verify/disjoint), TABLES, THREADS (14), SEED (1, solve), PRINT_EVERY (100),
# DEALS (16777216), FIT_DEALS (8388608; 0 skips the fitted responses).
set -Eeuo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../../.." && pwd)
BIN=${CARGO_TARGET_DIR:-E:/solvers-data/p2-verify/target}/release/examples
TABLES=${TABLES:-E:/solvers-data/p2-verify/public-cards/p2d15/cache/p2-trunk}
OUT=${OUT:-E:/solvers-data/p2-verify/disjoint}
flags() {
  case $1 in
  model) ;;
  fold-cards) echo "--fold-cards true" ;;
  disjoint-hands) echo "--fold-cards true --disjoint-hands true" ;;
  *)
    echo "unknown variant $1" >&2
    exit 2
    ;;
  esac
}
mode=$1
name=$2
config=$REPO/$3
shift 3
mkdir -p "$OUT"
case $mode in
solve)
  iterations=$1
  variant=$2
  # shellcheck disable=SC2046
  "$BIN/trunk_solve.exe" --config "$config" --leaf-model l0 --tables-dir "$TABLES" --threads "${THREADS:-14}" \
    --solver-k4-samples 256 --solver-k4-min-samples 16 --seed "${SEED:-1}" \
    --iterations "$iterations" --eval-every "$iterations" --print-every "${PRINT_EVERY:-100}" $(flags "$variant") \
    --output "$OUT/$name.json" --output-profile "$OUT/$name.profile.json" > "$OUT/$name.log" 2>&1
  ;;
check)
  profile=$1
  shift
  [ "$profile" = uniform ] || profile=json:$OUT/$profile.profile.json
  fit=${FIT_DEALS:-8388608}
  for variant in model fold-cards disjoint-hands; do
    # shellcheck disable=SC2046
    "$BIN/l0_real.exe" --config "$config" --profile "$profile" --tables-dir "$TABLES" \
      --threads "${THREADS:-14}" --deals "${DEALS:-16777216}" --fit-deals "$fit" \
      --fit-thresholds none $(flags "$variant") --output "$OUT/$name.$variant.json" "$@" \
      > "$OUT/$name.$variant.log" 2>&1
    fit=0
  done
  ;;
*)
  echo "usage: run.sh solve|check NAME CONFIG ..." >&2
  exit 2
  ;;
esac
echo "$(date -u +%FT%TZ) $mode $name done"
