#!/bin/sh
# E3 in the product: re-solve the lines of N4 through the CLI with
# `solvers relock --node PARENT --strategy "ACTION=1" --freeze-upstream --line`.
# Run from the repository root after `cargo build --release -p cli`.
#   sh cli_line.sh TREE [NAME...]
# TREE is turn_srp, flop_4bp or flop_3bp. Without NAME every line of the tree
# runs, one process at a time; with NAMEs only those lines. The base solution
# is solved first unless $OUT/base/run.json exists. For turn_srp the four lines
# of the N4 CLI check are also solved without --line (results named noline-*).
# Run directories go to runs/e3-line/TREE (not kept in Git).
set -eu
E=experiments/p1-improve-2026-11
X=$E/line-resolve-product-20261110
TREE=$1
shift
OUT=${E3_OUT:-runs/e3-line}/$TREE
S=target/release/solvers
case $TREE in
  turn_srp)
    CONFIG=$E/configs/turn_srp.toml
    THREADS=8
    LINES='r4.125r11|r4.125|raise to 11
r4.125|root|bet 4.125
r2.75r8.25|r2.75|raise to 8.25
r2.75|root|bet 2.75
xr4.125|x|bet 4.125
xr2.75|x|bet 2.75
x|root|check
noline-r2.75r8.25|r2.75|raise to 8.25
noline-r4.125r11|r4.125|raise to 11
noline-xr4.125|x|bet 4.125
noline-r4.125|root|bet 4.125'
    ;;
  flop_4bp)
    CONFIG=examples/hu-postflop/flop_4bp.toml
    THREADS=16
    LINES='r76|root|bet 76
r32.495r76|r32.495|raise to 76
r18.43r76|r18.43|raise to 76
r32.495|root|bet 32.495
r18.43|root|bet 18.43
xr76|x|bet 76
xr32.495|x|bet 32.495
r6.305r76|r6.305|raise to 76
xr6.305|x|bet 6.305
xr18.43|x|bet 18.43
x|root|check
r6.305|root|bet 6.305'
    ;;
  flop_3bp)
    CONFIG=examples/hu-postflop/flop_3bp.toml
    THREADS=16
    LINES='r27.45r89|r27.45|raise to 89
xr27.45|x|bet 27.45
xr4.5|x|bet 4.5
xr12.6|x|bet 12.6
r27.45r66.15|r27.45|raise to 66.15
x|root|check
r4.5r20.25|r4.5|raise to 20.25
r12.6r36.45|r12.6|raise to 36.45
r27.45|root|bet 27.45
r4.5|root|bet 4.5
r12.6|root|bet 12.6'
    ;;
  *)
    echo "unknown tree $TREE" >&2
    exit 2
    ;;
esac
R=$X/results/$TREE
mkdir -p "$OUT" "$R"

now() { date +%s.%N; }
# Wall time of the whole process, in seconds, appended to the log.
timed() {
  log=$1
  shift
  t0=$(now)
  "$@" > "$log" 2>&1 < /dev/null || echo "exit $?" >> "$log"
  t1=$(now)
  echo "process_wall_secs=$(echo "$t1 $t0" | awk '{printf "%.2f", $1 - $2}')" >> "$log"
}

if [ ! -f "$OUT/base/run.json" ]; then
  rm -rf "$OUT/base"
  timed "$R/base.log.txt" "$S" solve "$CONFIG" --out "$OUT/base" --threads "$THREADS"
  cp "$OUT/base/run.json" "$R/base.run.json"
fi

echo "$LINES" | while IFS='|' read -r name node action; do
  if [ $# -gt 0 ]; then
    wanted=0
    for want in "$@"; do
      [ "$want" = "$name" ] && wanted=1
    done
    [ $wanted -eq 1 ] || continue
  fi
  rm -rf "$OUT/$name"
  case $name in
    noline-*) flags="--freeze-upstream" ;;
    *) flags="--freeze-upstream --line" ;;
  esac
  # shellcheck disable=SC2086
  timed "$R/$name.log.txt" "$S" relock "$OUT/base" --node "$node" --strategy "$action=1" \
    $flags --out "$OUT/$name"
  [ -f "$OUT/$name/run.json" ] && cp "$OUT/$name/run.json" "$R/$name.run.json"
  echo "$name done"
done
