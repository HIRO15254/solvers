#!/usr/bin/env bash
# Yardstick of the experimental folded-card models on a Preflop tree whose Postflop is checked down (no Postflop
# abstraction, so the only model error is in how the cards are dealt): solves the tree in one model, and compares a
# profile's value in a model with physical deals.
#
# usage: run.sh solve NAME CONFIG ITERATIONS VARIANT
#        run.sh check NAME CONFIG PROFILE VARIANT [l0_real flags...]
#        run.sh model NAME CONFIG PROFILE VARIANT [l0_real flags...]
#
# VARIANT is model (the plain trunk model), fold-cards (--fold-cards true), disjoint-hands (--fold-cards true
# --disjoint-hands true) or board-cards (--fold-cards true --disjoint-hands true --board-cards true).
# CONFIG is relative to the repository root. PROFILE is `uniform` or the NAME of a solve in OUT or, if it is not
# there, in PREV (the solves of disjoint-hands-20261130).
# solve writes OUT/NAME.{json,profile.json,log}. check writes OUT/NAME.VARIANT.{json,log} with the physical values
# (DEALS) and the responses fitted on physical deals (FIT_DEALS). model writes the same file with the model's
# values only: its 1,024 physical deals are not to be read. The physical values do not depend on the model, so one
# check per profile serves every model.
# Environment: OUT (E:/solvers-data/p2-verify/board), PREV (E:/solvers-data/p2-verify/disjoint), BIN (the examples
# trunk_solve and l0_real of this revision), TABLES, THREADS (14), SEED (1, solve), PRINT_EVERY (100),
# DEALS (4194304), FIT_DEALS (2097152; 0 skips the fitted responses).
set -Eeuo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../../.." && pwd)
BIN=${BIN:-${CARGO_TARGET_DIR:-E:/solvers-data/p2-verify/target}/release/examples}
TABLES=${TABLES:-E:/solvers-data/p2-verify/public-cards/p2d15/cache/p2-trunk}
OUT=${OUT:-E:/solvers-data/p2-verify/board}
PREV=${PREV:-E:/solvers-data/p2-verify/disjoint}
flags() {
  case $1 in
  model) ;;
  fold-cards) echo "--fold-cards true" ;;
  disjoint-hands) echo "--fold-cards true --disjoint-hands true" ;;
  board-cards) echo "--fold-cards true --disjoint-hands true --board-cards true" ;;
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
check | model)
  profile=$1
  variant=$2
  shift 2
  if [ "$profile" != uniform ]; then
    [ -f "$OUT/$profile.profile.json" ] && profile=json:$OUT/$profile.profile.json || profile=json:$PREV/$profile.profile.json
  fi
  deals=${DEALS:-4194304}
  fit=${FIT_DEALS:-2097152}
  [ "$mode" = check ] || { deals=1024 fit=0; }
  # shellcheck disable=SC2046
  "$BIN/l0_real.exe" --config "$config" --profile "$profile" --tables-dir "$TABLES" \
    --threads "${THREADS:-14}" --deals "$deals" --fit-deals "$fit" \
    --fit-thresholds none $(flags "$variant") --output "$OUT/$name.$variant.json" "$@" \
    > "$OUT/$name.$variant.log" 2>&1
  ;;
*)
  echo "usage: run.sh solve|check|model NAME CONFIG ..." >&2
  exit 2
  ;;
esac
echo "$(date -u +%FT%TZ) $mode $name ${variant:-} done"
