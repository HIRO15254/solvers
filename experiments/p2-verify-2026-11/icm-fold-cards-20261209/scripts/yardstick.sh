#!/usr/bin/env bash
# Stage 2 of the ICM check (icm-fold-cards-20261209): the experimental folded-card models on the six-seat tree with
# tournament prizes of icm-deal-20261209, whose solves and physical values are reused. Uses run.sh of
# board-cards-20261201 (solve, check, model).
#
# usage: yardstick.sh [STEP...]   (steps: saved cross solve solved; default saved)
#
#   saved   the two saved profiles (uniform, and 300 iterations of the plain model) in the two corrected models
#           (prizes take fold_cards with disjoint_hands only), the model's values only: about 3 minutes each
#   cross   the plain model's solution against physical deals (4,194,304 deals) with the best responses of the
#           VARIANT model, no fitted responses: about 30 minutes with 12 threads
#   solve   300 iterations of the six-seat tree in the VARIANT model (icm6-VARIANT-i300)
#   solved  the VARIANT model's solution against physical deals with the best responses of the plain model, no
#           fitted responses, and its values in the VARIANT model
#
# Environment: VARIANT (board-cards), OUT (E:/solvers-data/p2-verify/icm-deal) and those of run.sh (BIN, TABLES,
# THREADS, SEED, DEALS).
set -Eeuo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
RUN=$HERE/../../board-cards-20261201/scripts/run.sh
SIX=experiments/p2-verify-2026-11/icm-deal-20261209/configs/icm-6max-checkdown.toml
export OUT=${OUT:-E:/solvers-data/p2-verify/icm-deal}
export PREV=$OUT
VARIANT=${VARIANT:-board-cards}
steps=("$@")
[ ${#steps[@]} -gt 0 ] || steps=(saved)
for step in "${steps[@]}"; do
  case $step in
  saved)
    for variant in disjoint-hands board-cards; do
      bash "$RUN" model icm6-model $SIX icm6-model-i300 $variant
      bash "$RUN" model icm6-uniform $SIX uniform $variant
    done
    ;;
  cross)
    FIT_DEALS=0 bash "$RUN" check icm6-model $SIX icm6-model-i300 "$VARIANT"
    ;;
  solve)
    bash "$RUN" solve "icm6-$VARIANT-i300" $SIX 300 "$VARIANT"
    ;;
  solved)
    FIT_DEALS=0 bash "$RUN" check "icm6-$VARIANT" $SIX "icm6-$VARIANT-i300" model
    bash "$RUN" model "icm6-$VARIANT" $SIX "icm6-$VARIANT-i300" "$VARIANT"
    ;;
  *)
    echo "unknown step $step" >&2
    exit 2
    ;;
  esac
done
