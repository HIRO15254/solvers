#!/usr/bin/env bash
# The whole yardstick of the experimental --disjoint-hands model, all local: the 20bb six-max tree with checked-down
# Postflop (B3), with every hand and with a partial starting range at every seat.
#
# usage: yardstick.sh [STEP...]   (steps: uniform rough solve forms solved narrow; default all, in this order)
#
#   uniform  the uniform profile in the three models against physical deals (2,097,152 deals; it reaches every
#            terminal, so it is the slowest and the most sensitive to how three or more seats are dealt)
#   rough    the plain model's profile after 20 iterations (b3-model-i20 of the timing runs:
#            `PRINT_EVERY=10 run.sh solve b3-VARIANT-i20 CONFIG 20 VARIANT` for the three variants), 16,777,216 deals
#   solve    1,000 iterations in each of the three models
#   forms    the forms of the folded-card correction (fold_cards: one chance per card, one per pair of cards, the
#            solver's form) on the plain model's solved and on the rough profile, where one or two seats are left
#            (4,194,304 deals)
#   solved   each of the three solved profiles in the three models against physical deals (4,194,304 deals)
#   narrow   the same on the partial starting range: the uniform profile (1,048,576 deals), the plain model's and
#            the --disjoint-hands model's profiles after 1,000 iterations (4,194,304 deals), and the forms on the
#            plain model's. fold_cards deals all seats from the whole deck and keeps too few deals on a partial
#            range, so only the forms' model values are read (narrow_forms.py), against the check's physical ones.
#
# Environment and outputs as in run.sh; forms writes OUT/NAME.form-{cards,pairs,solver}.{json,log}.
set -Eeuo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../../.." && pwd)
RUN=$HERE/run.sh
BIN=${CARGO_TARGET_DIR:-E:/solvers-data/p2-verify/target}/release/examples
TABLES=${TABLES:-E:/solvers-data/p2-verify/public-cards/p2d15/cache/p2-trunk}
OUT=${OUT:-E:/solvers-data/p2-verify/disjoint}
B3=examples/bench/6max_20bb_checkdown.toml
NARROW=experiments/p2-verify-2026-11/disjoint-hands-20261130/configs/b3-narrow.toml
forms() {
  local name=$1 config=$2 profile=$3 form
  for form in cards pairs solver; do
    "$BIN/fold_cards.exe" --config "$REPO/$config" --profile "$OUT/$profile.profile.json" --tables-dir "$TABLES" \
      --correction "$form" --deals 4194304 --threads "${THREADS:-14}" --output "$OUT/$name.form-$form.json" \
      > "$OUT/$name.form-$form.log" 2>&1
  done
  echo "$(date -u +%FT%TZ) forms $name done"
}
steps=("$@")
[ ${#steps[@]} -gt 0 ] || steps=(uniform rough solve forms solved narrow)
for step in "${steps[@]}"; do
  case $step in
  uniform) DEALS=2097152 FIT_DEALS=0 bash "$RUN" check b3-uniform $B3 uniform ;;
  rough) bash "$RUN" check b3-rough $B3 b3-model-i20 ;;
  solve)
    for variant in model fold-cards disjoint-hands; do
      bash "$RUN" solve b3-$variant-i1000 $B3 1000 $variant
    done
    ;;
  forms)
    forms b3-model $B3 b3-model-i1000
    forms b3-rough $B3 b3-model-i20
    ;;
  solved)
    for variant in model fold-cards disjoint-hands; do
      DEALS=4194304 FIT_DEALS=2097152 bash "$RUN" check b3-$variant $B3 b3-$variant-i1000
    done
    ;;
  narrow)
    DEALS=1048576 FIT_DEALS=0 bash "$RUN" check narrow-uniform $NARROW uniform
    for variant in model disjoint-hands; do
      bash "$RUN" solve narrow-$variant-i1000 $NARROW 1000 $variant
    done
    forms narrow-model $NARROW narrow-model-i1000
    for variant in model disjoint-hands; do
      DEALS=4194304 FIT_DEALS=2097152 bash "$RUN" check narrow-$variant $NARROW narrow-$variant-i1000
    done
    ;;
  *)
    echo "unknown step $step" >&2
    exit 2
    ;;
  esac
done
