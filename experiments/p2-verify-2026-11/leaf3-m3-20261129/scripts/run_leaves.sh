#!/usr/bin/env bash
# Local leaf diagnostics of measure 3 (README.md, checks 2 to 5). Every run is one three_leaf
# process; finished outputs are kept, so the script can be rerun.
#
#   TOOL=.../three_leaf.exe TABLES=.../tables OUT=.../m3 JOBS=6 \
#     B7="config.toml profile.json" G="..." W="..." run_leaves.sh [main|deep|sweep|direct|control|holdout|buckets|fine|dealt ...]
set -euo pipefail

: "${TOOL:?three_leaf binary}" "${TABLES:?tables directory}" "${OUT:?output directory}"
JOBS=${JOBS:-6}
SAMPLES=${SAMPLES:-4000}
declare -A SETS=([b7]="${B7:?config and profile}" [g]="${G:?config and profile}" [w]="${W:?config and profile}")
declare -A RANKS=([b7]="1 4 5 7 11" [g]="1 2 7 9 19" [w]="1 4 7 12")
FLOPS="AsKd7h 9h8h4c QsQd5c 7c4d2s"
# Second direct comparison, on leaves and flops the mixed value was not designed on.
declare -A HOLDOUT=([b7]=4 [g]=2 [w]=4)
HOLDOUT_FLOPS="KhQh9d 8s5d3c JcJs7d Ac6c2h"
mkdir -p "$OUT"

# Leaf path of a rank in the tree's list of three-player flop leaves.
leaf() {
  local set=$1 rank=$2 list="$OUT/$1.list"
  if [[ ! -s $list ]]; then
    read -r config profile <<< "${SETS[$set]}"
    "$TOOL" --config "$config" --profile "$profile" --tables-dir "$TABLES" --list 30 > "$list.tmp"
    mv "$list.tmp" "$list"
  fi
  awk -F'\t' -v rank="$rank" '$1 == rank { print $3 }' "$list"
}

# Prints one command line per missing output.
plan() {
  local stage=$1 set rank path name config profile list flop
  for set in b7 g w; do
    read -r config profile <<< "${SETS[$set]}"
    for rank in ${RANKS[$set]}; do
      path=$(leaf "$set" "$rank")
      [[ -n $path ]] || { echo "no leaf of rank $rank in $set" >&2; exit 1; }
      base=(--config "$config" --profile "$profile" --tables-dir "$TABLES" --leaf "$path" --threads 1 --l1-leaf3-d-samples "$SAMPLES")
      case $stage in
        main)
          emit "$set-$rank.main" --responses 2000 --exploit 400000 ;;
        deep)
          emit "$set-$rank.deep" --l1-leaf3-d-iterations 10000000 --exploit 400000 ;;
        dealt)
          # Added after check 2: the main run with flops as often as the ranges leave them free.
          emit "$set-$rank.dealt" --l1-leaf3-d-dealt-flops true --responses 2000 --exploit 400000 ;;
        sweep)
          if [[ $rank == 1 ]]; then
            emit "$set-$rank.sweep500" --responses 500
            emit "$set-$rank.sweep8000" --responses 8000
          fi ;;
        direct)
          if [[ $rank == 1 ]]; then
            for flop in $FLOPS; do
              emit "$set-$rank.$flop.b16" --flops "$flop" --l1-leaf3-d-streets 1 --responses 2000 --exploit 400000
              emit "$set-$rank.$flop.b1176" --flops "$flop" --l1-leaf3-d-streets 1 --l1-leaf3-d-buckets 1176 \
                --l1-leaf3-d-iterations 20000000 --responses 2000 --exploit 2000000
            done
          fi ;;
        control)
          # Added with the first direct results: the fine solve again with another seed, to see
          # how far two solutions of the same three-player game are apart.
          if [[ $rank == 1 ]]; then
            for flop in $FLOPS; do
              emit "$set-$rank.$flop.b1176s1" --flops "$flop" --l1-leaf3-d-streets 1 --l1-leaf3-d-buckets 1176 \
                --l1-leaf3-d-iterations 20000000 --l1-leaf3-d-seed 1 --responses 2000 --exploit 2000000
            done
          fi ;;
        holdout)
          if [[ $rank == "${HOLDOUT[$set]}" ]]; then
            for flop in $HOLDOUT_FLOPS; do
              emit "$set-$rank.$flop.b16" --flops "$flop" --l1-leaf3-d-streets 1 --responses 2000 --exploit 400000
              emit "$set-$rank.$flop.b1176" --flops "$flop" --l1-leaf3-d-streets 1 --l1-leaf3-d-buckets 1176 \
                --l1-leaf3-d-iterations 20000000 --responses 2000 --exploit 2000000
            done
          fi ;;
        buckets)
          # Added after the fine stage: the direct comparison with 64 and 256 buckets, on the
          # leaves and flops of both direct stages.
          if [[ $rank == 1 || $rank == "${HOLDOUT[$set]}" ]]; then
            [[ $rank == 1 ]] && list=$FLOPS || list=$HOLDOUT_FLOPS
            for flop in $list; do
              emit "$set-$rank.$flop.b64" --flops "$flop" --l1-leaf3-d-streets 1 --l1-leaf3-d-buckets 64 \
                --l1-leaf3-d-iterations 5000000 --responses 2000 --exploit 400000
              emit "$set-$rank.$flop.b256" --flops "$flop" --l1-leaf3-d-streets 1 --l1-leaf3-d-buckets 256 \
                --l1-leaf3-d-iterations 10000000 --responses 2000 --exploit 400000
            done
          fi ;;
        fine)
          # Added after check 3: does a finer shared strategy leave less to a class's own response?
          if [[ $rank == 1 ]]; then
            emit "$set-$rank.fine64" --l1-leaf3-d-buckets 64 --l1-leaf3-d-iterations 10000000 \
              --responses 2000 --exploit 400000
            emit "$set-$rank.fine256" --l1-leaf3-d-buckets 256 --l1-leaf3-d-iterations 20000000 \
              --responses 2000 --exploit 400000
          fi ;;
        *) echo "unknown stage $stage" >&2; exit 1 ;;
      esac
    done
  done
}

emit() {
  local name=$1
  shift
  [[ -s $OUT/$name.json ]] && return
  printf '%q ' "$TOOL" "${base[@]}" "$@" --output "$OUT/$name.json"
  printf '> %q 2>&1\n' "$OUT/$name.log"
}

for stage in "${@:-main}"; do
  plan "$stage"
done | xargs -P "$JOBS" -I{} bash -c '{}'
echo "done: $*"
