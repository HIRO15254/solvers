#!/usr/bin/env bash
# Throwaway (runs/ is scratch): Phase 1a of experiments/p2-abstraction-2026-11/phase1.md.
# Card-only (strategy-independent) buckets on the olh skeleton, 3bet line 13 (L28), full-flop learning under the
# fixed r16g49q it2000 Preflop, 32 and 128 training boards per iteration. Diagnoses are copied next to own-olh so
# eval_level.py can pair them on the same flops.
set -uo pipefail
T=$LOCALAPPDATA/solvers/ehs2
line='fold/raise-to:2000/fold/fold/raise-to:11000/fold/call:9000'
card=(--l1-flop-groups .cache/p2-trunk/gtow-fixed/leaf-own/leafgroups/r16g49q/L28.txt
      --l1-relative "16x4:$T/v2-f128-t128-r128.postcard" --l1-relative-prior 1e12 --l1-relative-opponent-levels none)
own=.cache/p2-trunk/gtow-fixed/leaf-own/l1/own/3bet
run() {
  local name=$1 boards=$2
  TRAIN_ARGS="--threads 8 --l1-boards $boards" bash runs/sc-x/run-r16.sh "$name" 3bet 13 "$line" "${card[@]}" \
    > "runs/abs2/$name.log" 2>&1
  mkdir -p "$own/own-$name"
  cp "runs/sc-x/l1/r16/3bet/$name/diag13.txt" "$own/own-$name/diag13.txt"
}
mkdir -p runs/abs2
run sa-b32 32 &
run sa-b128 128 &
wait
cat runs/abs2/sa-b32.log runs/abs2/sa-b128.log
python experiments/p2-method-2026-10/gtow-fixed/results/abs-level/eval_level.py own-olh own-sa-b32 own-sa-b128 \
  --base own-olh --lines 3bet:13 --json runs/abs2/phase1a-eval.json --markdown runs/abs2/phase1a-eval.md
cat runs/abs2/phase1a-eval.md
