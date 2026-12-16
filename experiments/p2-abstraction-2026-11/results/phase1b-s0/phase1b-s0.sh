#!/usr/bin/env bash
# Throwaway (runs/ is scratch): Phase 1b S0 runs of experiments/p2-abstraction-2026-11/phase1.md.
# The current recommendation olh at 4x training samples on the six probe lines, under the fixed r16g49q it2000
# Preflop: 128 boards x 2000 iterations on 3bet 13 (own-b128 already holds the other five lines) and 32 boards x
# 8000 iterations on all six. One single-line job uses about 4.8 cores whatever its thread count and commits about
# 2 GB, so four jobs of 4 threads run at once; each waits until free commit plus the pagefile's room to grow reaches
# 6 GB. Diagnoses are copied next to own-olh for eval_level.py.
set -uo pipefail
T=$LOCALAPPDATA/solvers/ehs2
G=.cache/p2-trunk/gtow-fixed/leaf-own/leafgroups/r16g49q
L=runs/abs2/lists
own=.cache/p2-trunk/gtow-fixed/leaf-own/l1/own
olh=(--l1-relative-opponent-levels flop,turn,river --l1-relative "16x4:$T/v2-f128-t128-r128.postcard"
     --l1-relative-low-spr-levels 2.5:2)
commit_free_gb() { # free commit plus the room the pagefile still has to grow, in whole GB
  powershell -NoProfile -Command '$o = Get-CimInstance Win32_OperatingSystem; $p = Get-CimInstance Win32_PageFileUsage | Measure-Object AllocatedBaseSize -Sum; $s = Get-CimInstance Win32_PageFileSetting | Measure-Object MaximumSize -Sum; [math]::Floor($o.FreeVirtualMemory/1MB + ($s.Sum - $p.Sum)/1KB)'
}
run() { # name band index iters boards line groups...
  local name=$1 band=$2 index=$3 iters=$4 boards=$5 line=$6; shift 6
  local log=runs/abs2/s0-$name-$band$index.log
  ITERS=$iters TRAIN_ARGS="--threads 4 --l1-boards $boards" bash runs/sc-x/run-r16.sh "$name" "$band" "$index" "$line" \
    "$@" "${olh[@]}" > "$log" 2>&1
  cat "$log"
  [[ -f runs/sc-x/l1/r16/$band/$name/diag$index.txt ]] || return
  mkdir -p "$own/$band/own-$name"
  cp "runs/sc-x/l1/r16/$band/$name/diag$index.txt" "$own/$band/own-$name/diag$index.txt"
}
start() { # waits for a free slot and enough commit, then runs one job in the background; ONLY=BAND filters
  local name=$1 band=$2 index=$3
  if [[ -n ${ONLY:-} && $band != "$ONLY" ]]; then return; fi
  if [[ -f $own/$band/own-$name/diag$index.txt ]]; then echo "$name $band $index done before"; return; fi
  while (( $(jobs -rp | wc -l) >= 4 )); do wait -n; done
  while (( $(commit_free_gb | tr -d '\r') < 6 )); do echo "$(date +%T) waiting for commit"; sleep 60; done
  echo "$(date +%T) start $name $band $index"
  run "$@" &
  sleep 30
}
l3b13='fold/raise-to:2000/fold/fold/raise-to:11000/fold/call:9000'
l4b15='fold/fold/raise-to:2300/fold/fold/raise-to:13500/raise-to:28000/call:14500'
l4b6='raise-to:2000/fold/fold/raise-to:7500/fold/fold/raise-to:20000/call:12500'
l3b9='fold/fold/raise-to:2300/raise-to:7500/fold/fold/call:5200'
lsrp4='fold/fold/fold/raise-to:2500/fold/call:1500'
lsrp1='fold/raise-to:2000/fold/fold/fold/call:1000'
start i8k srp 4 8000 32 "$lsrp4" --l1-flop-groups none --l1-leaf-flop-groups "$L/own-L04.txt"
start i8k srp 1 8000 32 "$lsrp1" --l1-flop-groups none --l1-leaf-flop-groups "$L/own-L01.txt"
start b128 3bet 13 2000 128 "$l3b13" --l1-flop-groups "$G/L28.txt"
start i8k 3bet 13 8000 32 "$l3b13" --l1-flop-groups "$G/L28.txt"
start i8k 3bet 9 8000 32 "$l3b9" --l1-flop-groups "$G/L22.txt"
start i8k 4bet 6 8000 32 "$l4b6" --l1-flop-groups "$G/L16.txt"
start i8k 4bet 15 8000 32 "$l4b15" --l1-flop-groups "$G/L35.txt"
wait
echo "all done"
