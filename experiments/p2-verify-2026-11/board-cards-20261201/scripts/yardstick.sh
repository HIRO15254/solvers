#!/usr/bin/env bash
# The yardstick of the partial-range form of fold_cards and of the experimental --board-cards model, all local: the
# 20bb six-max tree with checked-down Postflop (B3), with every hand and with a partial starting range at every
# seat. The solves and the physical values of disjoint-hands-20261130 (PREV) are reused where the profile is the same.
#
# usage: yardstick.sh [STEP...]   (steps: saved solve solved timing; default saved solve solved, in this order)
#
#   saved   the saved profiles in the models of this revision, the model's values only: on every hand the rough
#           profile (20 iterations of the plain model) and the three solved ones (plain, fold_cards,
#           disjoint_hands) with board_cards, the rough and the plain model's also with disjoint_hands (which must
#           give the values of 20261130 again); on the partial range the uniform profile and the two solved ones
#           (plain, disjoint_hands of 20261130) with fold_cards, disjoint_hands and board_cards
#   solve   1,000 iterations with board_cards on every hand and on the partial range
#   solved  the two new profiles against physical deals (4,194,304 deals, with the fitted responses) in the
#           board_cards model, and their values in the plain and the disjoint_hands models
#   timing  100 iterations on every hand with disjoint_hands and with board_cards, alternated twice, so that a load
#           on the machine falls on both alike
#
# Environment and outputs as in run.sh.
set -Eeuo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
RUN=$HERE/run.sh
B3=examples/bench/6max_20bb_checkdown.toml
NARROW=experiments/p2-verify-2026-11/disjoint-hands-20261130/configs/b3-narrow.toml
steps=("$@")
[ ${#steps[@]} -gt 0 ] || steps=(saved solve solved)
for step in "${steps[@]}"; do
  case $step in
  saved)
    for variant in disjoint-hands board-cards; do
      bash "$RUN" model b3-rough $B3 b3-model-i20 $variant
      bash "$RUN" model b3-model $B3 b3-model-i1000 $variant
    done
    for name in fold-cards disjoint-hands; do
      bash "$RUN" model b3-$name $B3 b3-$name-i1000 board-cards
    done
    for variant in fold-cards disjoint-hands board-cards; do
      bash "$RUN" model narrow-uniform $NARROW uniform $variant
      bash "$RUN" model narrow-model $NARROW narrow-model-i1000 $variant
      bash "$RUN" model narrow-disjoint-hands $NARROW narrow-disjoint-hands-i1000 $variant
    done
    ;;
  solve)
    bash "$RUN" solve narrow-board-cards-i1000 $NARROW 1000 board-cards
    bash "$RUN" solve b3-board-cards-i1000 $B3 1000 board-cards
    ;;
  solved)
    for name in narrow b3; do
      config=$B3
      [ $name = b3 ] || config=$NARROW
      bash "$RUN" check $name-board-cards $config $name-board-cards-i1000 board-cards
      for variant in model disjoint-hands; do
        bash "$RUN" model $name-board-cards $config $name-board-cards-i1000 $variant
      done
    done
    ;;
  timing)
    for k in 1 2; do
      for variant in disjoint-hands board-cards; do
        bash "$RUN" solve timing-b3-$variant-$k $B3 100 $variant
      done
    done
    ;;
  *)
    echo "unknown step $step" >&2
    exit 2
    ;;
  esac
done
