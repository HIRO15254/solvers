#!/usr/bin/env bash
# Stage 1 of the ICM check (icm-deal-20261209), all local: the trunk model's values against physical deals on
# Preflop trees with tournament prizes whose Postflop is checked down. Uses run.sh of board-cards-20261201 (solve,
# check) with the plain model: ICM has no folded-card model yet.
#
# usage: yardstick.sh [STEP...]   (steps: tool timing solve uniform values check; default tool solve uniform check)
#
#   tool    the scoring tool on the heads-up push/fold tree: 200 iterations, then the solved and the uniform
#           profiles against physical deals. With two seats the model's values must agree with the physical ones.
#   timing  20 iterations of the six-seat tree (icm6-model-i20), to size the solve
#   solve   300 iterations of the six-seat tree (icm6-model-i300): about 25 minutes with 14 threads
#   uniform the uniform profile of the six-seat tree against physical deals (4,194,304 deals), values only: every
#           line is played, so this takes about 35 minutes with 12 threads
#   values  the solved profile against physical deals (4,194,304 deals), values only: about 30 minutes; check
#           writes the same values and overwrites its files
#   check   the solved profile against physical deals (4,194,304 deals), with the responses fitted on 2,097,152
#           other deals, plain and gated at 1, 2 and 3 standard errors
#
# Environment: OUT (E:/solvers-data/p2-verify/icm-deal) and those of run.sh (BIN, TABLES, THREADS, SEED, DEALS,
# FIT_DEALS).
set -Eeuo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
RUN=$HERE/../../board-cards-20261201/scripts/run.sh
CONFIGS=experiments/p2-verify-2026-11/icm-deal-20261209/configs
HU=$CONFIGS/icm-hu-pushfold.toml
SIX=$CONFIGS/icm-6max-checkdown.toml
export OUT=${OUT:-E:/solvers-data/p2-verify/icm-deal}
export PREV=$OUT
steps=("$@")
[ ${#steps[@]} -gt 0 ] || steps=(tool solve uniform check)
for step in "${steps[@]}"; do
  case $step in
  tool)
    bash "$RUN" solve hu-model-i200 $HU 200 model
    FIT_DEALS=0 bash "$RUN" check hu-uniform $HU uniform model
    FIT_DEALS=0 bash "$RUN" check hu-model $HU hu-model-i200 model
    ;;
  timing)
    PRINT_EVERY=5 bash "$RUN" solve icm6-model-i20 $SIX 20 model
    ;;
  solve)
    bash "$RUN" solve icm6-model-i300 $SIX 300 model
    ;;
  uniform)
    FIT_DEALS=0 bash "$RUN" check icm6-uniform $SIX uniform model
    ;;
  values)
    FIT_DEALS=0 bash "$RUN" check icm6-model $SIX icm6-model-i300 model
    ;;
  check)
    bash "$RUN" check icm6-model $SIX icm6-model-i300 model --fit-thresholds 1,2,3
    ;;
  *)
    echo "unknown step $step" >&2
    exit 2
    ;;
  esac
done
