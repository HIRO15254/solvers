#!/usr/bin/env bash
# Full-solve options follow experiments/p2-method-2026-10/relative-reach/gcp/job.sh
# and b4s-8h/gcp/job_8h.sh; own-profile convention: gtow-fixed/results/leaf-own/full-solve.md.
# Usage: ref_solve.sh TREE.toml OUTPUT_DIR. Run from any directory in Git Bash.
# ITERS, THREADS, BOARDS override 2000, 32, 32; EHS2 and TABLES_DIR may locate existing tables.
set -euo pipefail
[[ $# == 2 ]] || { echo "usage: $0 TREE.toml OUTPUT_DIR" >&2; exit 2; }
repo=$(cd "$(dirname "$0")/../../.." && pwd)
tree=$1; out=$2
mkdir -p "$out"; out=$(cd "$out" && pwd)
tree=$(cd "$(dirname "$tree")" && pwd)/$(basename "$tree")
ehs2=${EHS2:-${LOCALAPPDATA:?LOCALAPPDATA required}/solvers/ehs2/v2-f128-t128-r128.postcard}
tables=${TABLES_DIR:-$repo/../_goal/gtowtree/tables}
solver=${SOLVER:-$repo/target/release/examples/trunk_solve.exe}
# Native Windows binaries need Windows paths, unlike Git Bash utilities.
# On Windows sample private bytes; on Unix GNU time reports peak RSS instead.
timed() {
  local log=$1 timing=$2; shift 2
  if command -v powershell.exe >/dev/null && command -v cygpath >/dev/null; then
    local n=0 arg
    export REF_LOG="$(native "$log")" REF_TIME="$(native "$timing")"
    export REF_EXE=$1; shift
    for arg in "$@"; do export "REF_ARG_$n=$arg"; ((n+=1)); done
    export REF_N=$n
    powershell.exe -NoProfile -Command '
      $argsList = for ($i = 0; $i -lt [int]$env:REF_N; $i++) {
        $v = [Environment]::GetEnvironmentVariable("REF_ARG_$i")
        if ($v.Contains([char]34)) { throw "argument contains a double quote" }
        $q = [char]34
        $q + ($v -replace "(\\+)$", "`$1`$1") + $q
      }
      $watch = [Diagnostics.Stopwatch]::StartNew()
      $p = Start-Process -FilePath $env:REF_EXE -ArgumentList $argsList -PassThru -RedirectStandardOutput $env:REF_LOG -RedirectStandardError ($env:REF_LOG + ".stderr")
      $peak = 0
      while (!$p.HasExited) {
        $p.Refresh(); if ($p.PrivateMemorySize64 -gt $peak) { $peak = $p.PrivateMemorySize64 }
        Start-Sleep -Milliseconds 250
      }
      $p.WaitForExit(); $watch.Stop()
      "wall_seconds=$($watch.Elapsed.TotalSeconds)`npeak_private_bytes_sampled=$peak" | Set-Content $env:REF_TIME
      exit $p.ExitCode
    '
  else
    /usr/bin/time -v -o "$timing" "$@" >"$log" 2>&1
  fi
}
native() { if command -v cygpath >/dev/null; then cygpath -m "$1"; else printf '%s\n' "$1"; fi; }
tree=$(native "$tree"); out_native=$(native "$out"); ehs2=$(native "$ehs2"); tables=$(native "$tables"); solver=$(native "$solver")
iters=${ITERS:-2000}; threads=${THREADS:-32}; boards=${BOARDS:-32}
for pass in A B; do
  if [[ $pass == B && ${PASS_A_ONLY:-0} == 1 ]]; then break; fi
  groups=none; [[ $pass == A ]] || groups="own:49:$out_native/A.profile.json"
  mkdir -p "$out/$pass.snap"
  timed "$out/$pass.log" "$out/$pass.time" "$solver" --config "$tree" --leaf-model l1 \
    --ehs2-cache "$ehs2" --l1-cards "recommended:$ehs2" --l1-leaf-flop-groups "$groups" \
    --tables-dir "$tables" --l1-boards "$boards" --l1-seed 0 --seed 0 --t3-seed 0 \
    --k4-samples 2048 --t3-samples 4096 --solver-k4-samples 256 --solver-k4-min-samples 16 \
    --l1-eval-boards 1024 --iterations "$iters" --eval-every 1000 --print-every 100 --threads "$threads" \
    --state "$out_native/$pass.state" --state-every 300 --snapshot-dir "$out_native/$pass.snap" \
    --output "$out_native/$pass.json" --output-profile "$out_native/$pass.profile.json"
done
