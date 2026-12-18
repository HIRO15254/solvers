#!/usr/bin/env bash
# aws_run.sh job; --step is also used unchanged by the local smoke.
set -Eeuo pipefail
# SB-n needs a reference with its own leaf layout. Without the SPR rule only the 4-bet lines (leaves below SPR 2.5)
# change layout, so sbn-no-spr uses S0 without the rule there and S0 elsewhere.
reference_name() { if [[ $1 == sbn-no-spr && $2 == 4bet ]]; then echo olhv2-no-spr; else echo olhv2; fi; }
if [[ ${1:-} == --step ]]; then
  shift
  name=$1 band=$2 index=$3 boards=$4 iterations=$5; shift 5
  case $band:$index in
    srp:1) line='fold/raise-to:2000/fold/fold/fold/call:1000'; groups=(--l1-flop-groups none --l1-leaf-flop-groups "$INPUT/own-L01.txt"); flops=flops16.txt ;;
    srp:4) line='fold/fold/fold/raise-to:2500/fold/call:1500'; groups=(--l1-flop-groups none --l1-leaf-flop-groups "$INPUT/own-L04.txt"); flops=flops16.txt ;;
    3bet:9) line='fold/fold/raise-to:2300/raise-to:7500/fold/fold/call:5200'; groups=(--l1-flop-groups "$INPUT/L22.txt"); flops=flops32.txt ;;
    3bet:13) line='fold/raise-to:2000/fold/fold/raise-to:11000/fold/call:9000'; groups=(--l1-flop-groups "$INPUT/L28.txt"); flops=flops32.txt ;;
    4bet:6) line='raise-to:2000/fold/fold/raise-to:7500/fold/fold/raise-to:20000/call:12500'; groups=(--l1-flop-groups "$INPUT/L16.txt"); flops=flops64.txt ;;
    4bet:15) line='fold/fold/raise-to:2300/fold/fold/raise-to:13500/raise-to:28000/call:14500'; groups=(--l1-flop-groups "$INPUT/L35.txt"); flops=flops64.txt ;;
    *) exit 2 ;;
  esac
  ref="$OUT/$band/own-$(reference_name "$name" "$band")/train$index/postflop.bin"
  reach=(); diag_reach=()
  case $name in
    olhv2|olhv2-i8k|olhv2-no-spr) ;;
    sbe-*) reach=(--l1-relative-reach entry); diag_reach=(--l1-relative-entry-profile "$PROFILE") ;;
    sbn-*) reach=(--l1-relative-reach reference --l1-relative-reference "$ref"); diag_reach=(--l1-relative-entry-profile "$PROFILE") ;;
    *) exit 2 ;;
  esac
  low=(--l1-relative-low-spr-levels 2.5:2)
  [[ $name != *-no-spr ]] || low=(--l1-relative-low-spr-levels none)
  cards=(--ehs2-cache "$INPUT/v2-f32-t32-r32.postcard" --l1-relative "16x2:$INPUT/v2-f128-t128-r128.postcard" --l1-relative-prior 10 --l1-flop-groups "$INPUT/k49-groups.txt" --l1-hand draws,pairs "${groups[@]}" --l1-relative-opponent-levels flop,turn,river --l1-relative "16x4:$INPUT/v2-f128-t128-r128.postcard" "${low[@]}" "${reach[@]}")
  dir="$OUT/$band/own-$name/train$index"; mkdir -p "$dir"
  "${TIME_CMD:-/usr/bin/time}" -v -o "$dir/train.time" "$SOLVER" --config "$INPUT/b4s-gtow-raise5.toml" --leaf-model l1 "${cards[@]}" --threads "${THREADS:-4}" --l1-boards "$boards" --l1-seed 1 --seed 1 --tables-dir "$TABLES" --fixed-profile "$PROFILE" --fixed-lines "$line" --iterations "$iterations" --output-postflop "$dir/postflop.bin.tmp" --output "$dir/solve.json" > "$dir/train.log" 2>&1
  mv "$dir/postflop.bin.tmp" "$dir/postflop.bin"
  "${TIME_CMD:-/usr/bin/time}" -v -o "$dir/diag.time" "$DIAG" --config "$INPUT/b4s-gtow-raise5.toml" "${cards[@]}" "${diag_reach[@]}" --tables-dir "$TABLES" --profile "$PROFILE" --postflop "$dir/postflop.bin" --line "$line" --boards 2048 --flops "${FLOPS_OVERRIDE:-$INPUT/$flops}" --rivers 4 > "$dir/diag.tmp" 2> "$dir/diag.log"
  mv "$dir/diag.tmp" "$OUT/$band/own-$name/diag$index.txt"
  [[ $name == olhv2 || $name == olhv2-no-spr ]] || rm "$dir/postflop.bin"
  exit 0
fi
R=$HOME/results; OUT=$R/out; INPUT=$HOME; TABLES=$HOME/tables
PROFILE=$HOME/it002000.profile.json
export OUT INPUT TABLES PROFILE
mkdir -p "$R" "$OUT" "$TABLES" "$HOME/src"
fail() { rc=$?; trap - ERR; jobs -pr | xargs -r kill 2>/dev/null || true; printf '%s JOB_FAILED exit=%s line=%s\n' "$(date -u +%FT%TZ)" "$rc" "$1" >> "$R/progress.txt"; exit "$rc"; }
trap 'fail $LINENO' ERR
if [[ -f $HOME/resume.tgz ]]; then tar -xzf "$HOME/resume.tgz" -C "$HOME"; fi
printf '%s JOB_START\n' "$(date -u +%FT%TZ)" >> "$R/progress.txt"
sudo apt-get update -qq > "$R/setup.log" 2>&1
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq build-essential pkg-config time >> "$R/setup.log" 2>&1
curl -sSf https://sh.rustup.rs | sh -s -- -y --default-toolchain 1.97.0 --profile minimal >> "$R/setup.log" 2>&1
source "$HOME/.cargo/env"
tar -xf "$HOME/src.tar" -C "$HOME/src"
cd "$HOME/src"
cargo build --release -p mw-preflop --example trunk_solve --example l1_leaf_diag > "$R/build.log" 2>&1
SOLVER=$HOME/src/target/release/examples/trunk_solve; DIAG=$HOME/src/target/release/examples/l1_leaf_diag
export SOLVER DIAG
sha256sum "$SOLVER" "$DIAG" > "$R/binaries.sha256"
lscpu > "$R/perf-machine.txt"
free -h >> "$R/perf-machine.txt"
rustc --version >> "$R/build.log"
mkdir -p "$R/perf"
need_perf=0
for threads in 8 16 32; do for version in before after; do
  [[ -f $R/perf/full-t${threads}-${version}.done ]] || need_perf=1
done; done
# A resumed job whose I7 measurements are complete skips the before build.
if (( need_perf )); then
  mkdir -p "$HOME/before"
  tar -xf "$HOME/phase1b-before-src.tar" -C "$HOME/before"
  cargo build --manifest-path "$HOME/before/Cargo.toml" --release -p mw-preflop --example trunk_solve > "$R/perf/build-before.log" 2>&1
  BEFORE=$HOME/before/target/release/examples/trunk_solve
  sha256sum "$BEFORE" >> "$R/binaries.sha256"
fi
# Prepopulate shared tables before parallel steps, avoiding concurrent table writers.
"$SOLVER" --config "$INPUT/b4s-gtow-raise5.toml" --leaf-model l1 --ehs2-cache "$INPUT/v2-f32-t32-r32.postcard" --l1-relative "8x2:$INPUT/v2-f128-t128-r128.postcard" --iterations 1 --eval-every 0 --tables-dir "$TABLES" > "$R/tables.log" 2>&1
# I7 scaling: run alone before the matrix. Completed measurements survive a reclaim.
for threads in 8 16 32; do
  for version in before after; do
    perf="$R/perf/full-t${threads}-${version}"
    [[ -f $perf.done ]] && continue
    exe=$BEFORE; timing=0; [[ $version == before ]] || { exe=$SOLVER; timing=1; }
    MW_PREFLOP_L1_TIMINGS=$timing /usr/bin/time -v -o "$perf.time" "$exe" \
      --config "$HOME/src/examples/bench/6max_20bb.toml" --leaf-model l1 \
      --ehs2-cache "$INPUT/v2-f32-t32-r32.postcard" --l1-relative "16x2:$INPUT/v2-f128-t128-r128.postcard" \
      --l1-seed 1 --seed 1 --tables-dir "$TABLES" --iterations 5 --eval-every 0 \
      --threads "$threads" --l1-boards 32 --output "$perf.json" > "$perf.log" 2>&1
    touch "$perf.done"
  done
done
run_step() {
  local name=$1 band=$2 index=$3 boards=$4 iterations=$5 dir="$OUT/$2/own-$1/train$3"
  if [[ -f $dir/done ]] && (cd "$OUT" && sha256sum -c "$dir/done" >/dev/null 2>&1); then return; fi
  printf '%s STEP_START %s %s %s\n' "$(date -u +%FT%TZ)" "$name" "$band" "$index" >> "$R/progress.txt"
  bash "$HOME/job.sh" --step "$name" "$band" "$index" "$boards" "$iterations"
  (cd "$OUT"
    sha256sum "$band/own-$name/diag$index.txt"
    if [[ $name == olhv2 || $name == olhv2-no-spr ]]; then sha256sum "$band/own-$name/train$index/postflop.bin"; fi
    if [[ $name == sbn-* ]]; then sha256sum "$band/own-$(reference_name "$name" "$band")/train$index/postflop.bin"; fi
  ) > "$dir/done.tmp"
  mv "$dir/done.tmp" "$dir/done"
  printf '%s STEP_DONE %s %s %s\n' "$(date -u +%FT%TZ)" "$name" "$band" "$index" >> "$R/progress.txt"
}
# Eight single-line steps at a time; all references and 32x2000 steps precede 4x steps.
# A failed step is recorded as STEP_FAILED and leaves no done marker; the other steps continue.
pids=(); names=()
reap() {
  wait "${pids[0]}" || printf '%s STEP_FAILED %s\n' "$(date -u +%FT%TZ)" "${names[0]}" >> "$R/progress.txt"
  pids=("${pids[@]:1}"); names=("${names[@]:1}")
}
launch() {
  # Virtual cap: zeroed L1 storage reserves up to ~4.7 GB of address space before it is touched.
  (trap - ERR; ulimit -v 12582912; run_step "$@") & pids+=("$!"); names+=("$*")
  if (( ${#pids[@]} >= 8 )); then reap; fi
}
barrier() { while (( ${#pids[@]} > 0 )); do reap; done; }
lines=('srp 1' 'srp 4' '3bet 9' '3bet 13' '4bet 6' '4bet 15')
for item in "${lines[@]}"; do read -r band index <<< "$item"; launch olhv2 "$band" "$index" 32 2000; done
for item in '4bet 6' '4bet 15'; do read -r band index <<< "$item"; launch olhv2-no-spr "$band" "$index" 32 2000; done
barrier
for item in "${lines[@]}"; do
  read -r band index <<< "$item"
  launch sbe-b32 "$band" "$index" 32 2000
  launch sbn-b32 "$band" "$index" 32 2000
  launch sbn-no-spr "$band" "$index" 32 2000
done
barrier
# The 4x stage runs the lines of an uploaded ~/lines-4x.txt ("band index" per row, in that order); default all lines.
lines4x=("${lines[@]}")
if [[ -s $HOME/lines-4x.txt ]]; then mapfile -t lines4x < "$HOME/lines-4x.txt"; fi
in_4x() { local item; for item in "${lines4x[@]}"; do [[ $item == "$1" ]] && return 0; done; return 1; }
for item in "${lines4x[@]}"; do
  read -r band index <<< "$item"
  for mode in sbe sbn; do
    launch "$mode-b128" "$band" "$index" 128 2000
    launch "$mode-i8k" "$band" "$index" 32 8000
  done
done
for item in '3bet 9' '4bet 15' 'srp 1'; do
  in_4x "$item" || continue
  read -r band index <<< "$item"; launch olhv2-i8k "$band" "$index" 32 8000
done
barrier
tar -czf "$HOME/final.tgz" -C "$HOME" results
printf '%s ALL_DONE\n' "$(date -u +%FT%TZ)" >> "$R/progress.txt"
