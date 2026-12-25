#!/usr/bin/env bash
# Usage: bash checkpoint.sh CHECKPOINT [offset in 1 MiB blocks] [blocks]
# Measures an actual byte stream in tmpfs; never replaces a checkpoint.
set -euo pipefail
umask 077
export LC_ALL=C
scratch=$(mktemp -d /dev/shm/checkpoint-test.XXXXXXXX)
trap 'rm -f "$scratch/input" "$scratch/frame" "$scratch/time"; rmdir "$scratch"' EXIT
source=$1
first=${2:-0}
blocks=${3:-64}
[[ $first =~ ^[0-9]+$ && $blocks =~ ^[0-9]+$ ]] && (( blocks > 0 && blocks <= 256 )) || exit 2
dd if="$source" of="$scratch/input" bs=1M count="$blocks" skip="$first" status=none
size=$(stat -c %s "$scratch/input")
((size>0))
printf 'sample %s %s %s\n' "$first" "$size" "$(sha256sum "$scratch/input" | cut -d' ' -f1)"
for level in --fast=3 -1 -3; do
  for threads in 1 3; do
    /usr/bin/time -f '%e %U %S' -o "$scratch/time" nice -n 18 zstd -q -T"$threads" -f "$level" "$scratch/input" -o "$scratch/frame"
    zstd -q -dc "$scratch/frame" | cmp - "$scratch/input"
    printf 'frame %s %s %s %s\n' "$level" "$threads" "$(stat -c %s "$scratch/frame")" "$(cat "$scratch/time")"
  done
done
