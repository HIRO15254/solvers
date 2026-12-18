#!/bin/sh
# N4: the product path for "assume the parent action is taken", on turn_srp.
# Solves the base with the CLI, then for four lines locks the parent node so that
# every hand takes the action and re-solves with the upstream frozen
# (`solvers relock --node PARENT --strategy "ACTION=1" --freeze-upstream`).
# Run from the repository root after `cargo build --release -p cli`.
#   sh cli_check.sh [OUT_DIR]      (OUT_DIR is not kept in Git; default target/n4-cli)
set -eu
E=experiments/p1-improve-2026-11
X=$E/unreached-line-resolve-20261110
OUT=${1:-target/n4-cli}
S=target/release/solvers
rm -rf "$OUT"
mkdir -p "$OUT" "$X/results/cli"

"$S" solve "$E/configs/turn_srp.toml" --out "$OUT/base" --threads 8 > "$X/results/cli/base.log.txt" 2>&1
cp "$OUT/base/run.json" "$X/results/cli/base.run.json"

# name | parent node | action taken at the parent
while IFS='|' read -r name node action; do
  "$S" relock "$OUT/base" --node "$node" --strategy "$action=1" --freeze-upstream \
    --out "$OUT/$name" > "$X/results/cli/$name.log.txt" 2>&1 || echo "$name: exit $?" >> "$X/results/cli/$name.log.txt"
  [ -f "$OUT/$name/run.json" ] && cp "$OUT/$name/run.json" "$X/results/cli/$name.run.json"
done <<EOF
r2.75r8.25|r2.75|raise to 8.25
r4.125r11|r4.125|raise to 11
xr4.125|x|bet 4.125
r4.125|root|bet 4.125
EOF
