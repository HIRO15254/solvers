#!/bin/sh
# N1b protocol for one tree. Run from the repository root (Git Bash on Windows):
#   sh run_tree.sh NAME CONFIG THREADS EVERY [MODE]
# 1. default DCFR until twice the iteration at which it first is at or below 0.1% pot;
# 2. the prototype (SOLVERS_P1_INSTANT=MODE, default 1) for the same number of iterations;
# 3. if the prototype has not reached 0.1% pot by then, the prototype again until it does
#    (at most EXT times the default's iteration, EXT=8 unless set in the environment),
#    as NAME.<tag>-ext.json.
# The default run is skipped when its result already exists.
set -eu
name=$1
config=$2
threads=$3
every=$4
mode=${5:-1}
case $mode in 1) tag=instant ;; *) tag=instant-$mode ;; esac
R=experiments/p1-improve-2026-11/instant-update-trees-20261110/results
B=./target/release/p1_probe_n1b.exe
field() { python -c "import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])" "$1" "$2"; }

if [ ! -f "$R/$name.default.json" ]; then
  SOLVERS_P1_INSTANT=0 "$B" run "$config" --threads "$threads" --every "$every" --beyond 2 \
    --max-iters 20000 --json "$R/$name.default.json" > "$R/$name.default.log.txt" 2>&1
fi
n01=$(field "$R/$name.default.json" reached01)
total=$(field "$R/$name.default.json" iterations)
SOLVERS_P1_INSTANT=$mode "$B" run "$config" --threads "$threads" --every "$every" --beyond 1000 \
  --max-iters "$total" --json "$R/$name.$tag.json" > "$R/$name.$tag.log.txt" 2>&1
if [ "$(field "$R/$name.$tag.json" reached01)" = None ]; then
  SOLVERS_P1_INSTANT=$mode "$B" run "$config" --threads "$threads" --every "$every" --beyond 1 \
    --max-iters $((n01 * ${EXT:-8})) --json "$R/$name.$tag-ext.json" > "$R/$name.$tag-ext.log.txt" 2>&1
fi
echo "$name $tag: default 0.1% at $n01, ran $total, $tag 0.1% at $(field "$R/$name.$tag.json" reached01)"
