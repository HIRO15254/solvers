#!/bin/sh
# From the repository root, using Git Bash on Windows. The stock build is isolated.
set -eu
base=experiments/p1-improve-2026-11/river-sequence-lp-20261122
scratch=${1:-runs/p1-river-lp-1122}
retained=${2:?supply a nonexistent directory for retained evidence}
repeats=${3:-5}
revision=ae15da1613fb7c99191861bad8ae573e9a00cfd7
example=p1_river_sequence_lp_1122
[ ! -e "$scratch" ] && [ ! -e "$retained" ]
mkdir -p "$scratch/source"
git archive --format=tar --output="$scratch/source.tar" "$revision"
tar -xf "$scratch/source.tar" -C "$scratch/source"
rm "$scratch/source.tar"
dst="$scratch/source/crates/hu-postflop/examples/$example.rs"
[ ! -e "$dst" ]
trap 'rm -f "$dst"' EXIT
cp "$base/river_lp_bridge.rs" "$dst"
(cd "$scratch/source" && unset CARGO_TARGET_DIR CARGO_ENCODED_RUSTFLAGS RUSTFLAGS &&
 CARGO_BUILD_JOBS=2 cargo build --locked --release -p hu-postflop --example "$example")
rm "$dst"
trap - EXIT
bin="$scratch/source/target/release/examples/$example"
[ -x "$bin" ] || bin=$bin.exe
python -B "$base/solve.py" bench "$bin" "$scratch/measurements" "$retained" "$repeats" "$base/flush.toml" "$base/paired.toml"
