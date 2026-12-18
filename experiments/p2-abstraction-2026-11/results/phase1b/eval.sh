#!/usr/bin/env bash
# Phase 1b (phase1.md, C14): G1 evaluation of S0 (olh), SB-e and SB-n on the six old-K1 probe lines.
# Diagnoses (hashes in diag.sha256) live in the local cache below: Phase 1b cloud runs (own-olhv2*, own-sb*), the
# 2026-11-05 S0 128-board runs (own-b128) and the 2026-11-06 local S0 8000-iteration runs (own-i8k).
# S0 8000 iterations is split over own-i8k (SRP 4, 3bet 13, 4bet 6) and own-olhv2-i8k (SRP 1, 3bet 9, 4bet 15);
# own-olh-i8k merges them. olhv2 is bit-identical to olh at 32 x 2000.
# M3: per line, a 4x sample (128 boards or 8000 iterations) fails if A worsens by more than max(2 SE, 0.1) % pot.
set -euo pipefail
ev=experiments/p2-method-2026-10/gtow-fixed/results/abs-level/eval_level.py
own=.cache/p2-trunk/gtow-fixed/leaf-own/l1/own
out=experiments/p2-abstraction-2026-11/results/phase1b
for li in srp:4 3bet:13 4bet:6; do
  mkdir -p "$own/${li%%:*}/own-olh-i8k"; cp "$own/${li%%:*}/own-i8k/diag${li##*:}.txt" "$own/${li%%:*}/own-olh-i8k/"
done
for li in srp:1 3bet:9 4bet:15; do
  mkdir -p "$own/${li%%:*}/own-olh-i8k"; cp "$own/${li%%:*}/own-olhv2-i8k/diag${li##*:}.txt" "$own/${li%%:*}/own-olh-i8k/"
done
for li in srp:1 srp:4 3bet:9 3bet:13 4bet:6 4bet:15; do
  name=${li/:/}
  python "$ev" own-olh own-b128 own-olh-i8k --base own-olh --lines "$li" --json "$out/$name-s0.json" --markdown "$out/$name-s0.md"
  python "$ev" own-sbe-b32 own-sbe-b128 own-sbe-i8k --base own-sbe-b32 --lines "$li" --json "$out/$name-sbe.json" --markdown "$out/$name-sbe.md"
  python "$ev" own-sbn-b32 own-sbn-b128 own-sbn-i8k --base own-sbn-b32 --lines "$li" --json "$out/$name-sbn.json" --markdown "$out/$name-sbn.md"
done
lines=(--lines srp:1,4 --lines 3bet:9,13 --lines 4bet:6,15)
python "$ev" own-olh own-sbe-b32 own-sbn-b32 own-sbn-no-spr own-b128 own-sbe-b128 own-sbn-b128 own-olh-i8k own-sbe-i8k own-sbn-i8k \
  --base own-olh "${lines[@]}" --json "$out/all-vs-s0.json" --markdown "$out/all-vs-s0.md"
python "$ev" own-b128 own-sbe-b128 own-sbn-b128 --base own-b128 "${lines[@]}" --json "$out/b128.json" --markdown "$out/b128.md"
python "$ev" own-olh-i8k own-sbe-i8k own-sbn-i8k --base own-olh-i8k "${lines[@]}" --json "$out/i8k.json" --markdown "$out/i8k.md"
python "$ev" own-sbe-b32 own-sbn-b32 --base own-sbe-b32 "${lines[@]}" --json "$out/sbe-vs-sbn-b32.json" --markdown "$out/sbe-vs-sbn-b32.md"
