#!/bin/sh
# Run from the repository root (Git Bash on Windows). Refuse to clobber prior evidence.
set -eu
dir=experiments/p1-improve-2026-11/certified-seat-portfolio-20261122
out=${1:-runs/p1-seat-1122}
mkdir -p "$out"
example=p1_seat_portfolio_1122
dst=crates/hu-postflop/examples/$example.rs
[ ! -e "$dst" ]
for case in river-fixed turn-fixed flop-fixed turn-auto; do
    [ ! -e "$out/$case.jsonl" ]
done
trap 'rm -f "$dst"' EXIT
cp "$dir/seat_probe.rs" "$dst"
CARGO_BUILD_JOBS=2 cargo build --locked --release -p hu-postflop --example "$example"
rm "$dst"
trap - EXIT
bin="${CARGO_TARGET_DIR:-target}/release/examples/$example"
[ -x "$bin" ] || bin=$bin.exe
sha256sum "$bin" "$dir/seat_probe.rs" "$dir/"*.toml Cargo.lock .cargo/config.toml > "$out/inputs.sha256"
"$bin" "$dir/river.toml" 10 > "$out/river-fixed.jsonl"
"$bin" "$dir/turn.toml" 5 > "$out/turn-fixed.jsonl"
"$bin" "$dir/flop.toml" 10 > "$out/flop-fixed.jsonl"
"$bin" "$dir/turn.toml" auto > "$out/turn-auto.jsonl"
