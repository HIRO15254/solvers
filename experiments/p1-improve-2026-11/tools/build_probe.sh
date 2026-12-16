#!/bin/sh
# Builds the experiment-only probe without leaving it in the product crate:
# copies tools/p1_probe.rs into crates/hu-postflop/examples/, builds the
# release example, copies the binary to target/release/p1_probe(.exe) and
# removes the copied source. Run from the repository root (Git Bash on Windows).
# An optional argument names the copied binary (default p1_probe), for building
# while another run still holds the previous binary open.
set -eu
name=${1:-p1_probe}
src=experiments/p1-improve-2026-11/tools/p1_probe.rs
dst=crates/hu-postflop/examples/p1_probe.rs
trap 'rm -f "$dst"' EXIT
cp "$src" "$dst"
cargo build --release -p hu-postflop --example p1_probe
if [ -f target/release/examples/p1_probe.exe ]; then
  cp target/release/examples/p1_probe.exe "target/release/$name.exe"
elif [ -f target/release/examples/p1_probe ]; then
  cp target/release/examples/p1_probe "target/release/$name"
fi
