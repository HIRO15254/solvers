#!/usr/bin/env bash
# Stage 2 on B7 (20bb 6-max), all local: solve with the experimental --fold-cards model, score the existing solution
# (b7-s1 of real-deal-20261128) and the new one on physical deals in the model with the factors, and solve a second
# seed of the plain model as the yardstick of seed noise.
#
# usage: run_stage2.sh [STEP...]   (steps: solve-fc score-base score-fc solve-seed2; default all, in this order)
#
# Environment and outputs as in real-deal-20261128/scripts/run_local.sh (OUT, THREADS, ...). Writes
# OUT/b7-fc-s1.*, OUT/b7-s1.fc.{json,log}, OUT/b7-fc-s1.fc.{json,log} and OUT/b7-s2.*.
set -Eeuo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
RUN=$HERE/../../real-deal-20261128/scripts/run_local.sh
CONFIG=examples/bench/6max_20bb.toml
score=(4096 8192 2048 8192 --real-loose-deals 1024 --fold-cards true)
steps=("$@")
[ ${#steps[@]} -gt 0 ] || steps=(solve-fc score-base score-fc solve-seed2)
for step in "${steps[@]}"; do
  case $step in
  solve-fc) bash "$RUN" solve b7-fc-s1 $CONFIG 1000 --fold-cards true ;;
  score-base) TAG=fc bash "$RUN" score b7-s1 $CONFIG "${score[@]}" ;;
  score-fc) TAG=fc bash "$RUN" score b7-fc-s1 $CONFIG "${score[@]}" ;;
  solve-seed2) SEED=2 bash "$RUN" solve b7-s2 $CONFIG 1000 ;;
  *)
    echo "unknown step $step" >&2
    exit 2
    ;;
  esac
done
