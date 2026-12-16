#!/bin/sh
# Writes manifest.json of this record with the campaign tool, then replaces the
# tool's fixed source note: here the product CLI itself is measured.
# Run from the repository root:  sh manifest.sh SOURCE_COMMIT
set -eu
E=experiments/p1-improve-2026-11
X=$E/line-resolve-product-20261110
python $E/tools/manifest.py $X --source "$1" \
  --reproduction "verified locally with the product CLI on turn_srp and flop_4bp; flop_3bp not run (the base solution could not be written: system commit was exhausted by other processes); flop_srp not run" \
  --config $E/configs/turn_srp.toml \
  --config examples/hu-postflop/flop_4bp.toml \
  --config examples/hu-postflop/flop_3bp.toml \
  --binary target/release/solvers.exe \
  --binary target/release/solvers \
  --command "cargo build --release -p cli" \
  --command "sh $X/scripts/cli_line.sh turn_srp" \
  --command "sh $X/scripts/cli_line.sh flop_4bp" \
  --command "sh $X/scripts/cli_line.sh flop_3bp (failed while writing the base solution.sol)" \
  --command "python $X/scripts/summarize.py" \
  --note "timings are local values taken while other processes were running; run directories are written to runs/e3-line (not kept) and run.json and logs are copied to results; the N4 values in the tables come from ../unreached-line-resolve-20261110/results"
python $X/scripts/source_note.py $X/manifest.json
