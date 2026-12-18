#!/usr/bin/env bash
# Remote job of experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh for the cloud part of measure 2 (U27): one tree
# is solved jointly (Preflop and Postflop) with the arguments of run_local.sh, and the saved solution is scored on
# physical deals (trunk_solve --real-deals).
#
# Steps; each is skipped when its marker results/NAME/STEP.done exists, so a relaunch continues:
#   smoke  2 iterations and a tiny scoring: a wrong flag or file fails here, before the long solve
#   solve  ITERS iterations; the state lives in results/ (it reaches S3 with CKPT_S3) and a Spot notice saves it
#   pilot  the scoring on PILOT_BOARDS boards and the fit on PILOT_FIT_BOARDS boards, to time one board of each
#   score  the first entry of SIZES whose predicted time fits in what is left of MAX_MINUTES (the last entry if
#          none fits); the prediction is 600 s + 1.15 x (the pilot's time outside its two phases + boards x the
#          pilot's seconds per board + fit boards x the pilot's seconds per fit board, scaled by the fit deals)
#
# Uploaded extras: exactly one tree NAME.toml, v2-f128-t128-r128.postcard, t2-v1.bin, t3-v1-n4096-seed0.bin and
# real-options.env. Start the launcher with CKPT_S3, INSTANCE_PROFILE and RESUME=1.
#
# real-options.env (shell assignments):
#   THREADS=N            (solver threads; default: all processors)
#   SEED=0               (--seed and --l1-seed of the solve and the scoring)
#   ITERS=2000           (iterations of the solve)
#   EVAL_EVERY=1000      (the solve's evaluation interval)
#   EVAL_BOARDS=4096     (evaluation boards of the solve)
#   DEALS=8192           (deals drawn per evaluation board of the scoring)
#   LOOSE=1024           (of them, the deals that give the loose value)
#   SIZES="4096 2048 16384;4096 2048 8192;2048 1024 8192;1024 512 8192"  (BOARDS FIT_BOARDS FIT_DEALS, in order)
#   PILOT_BOARDS=64, PILOT_FIT_BOARDS=32
#   STATE_SECONDS=1200   (interval of the solver's state saves)
#   MAX_MINUTES=N        (this instance shuts itself down N minutes after the job starts)
#   MARGIN_MINUTES=25    (kept free at the end of MAX_MINUTES when the scoring size is chosen)
#
# Outputs: results/NAME/{smoke.log,solve.{json,log,time},pilot.{json,log},score.{json,log,time,size},
# solve.profile.json.gz,sha256.txt}, outputs/NAME/{solve.profile.json,solve.postflop.bin}.
#
# Local dry run (Git Bash): LOCAL_SOLVER=path/trunk_solve.exe EHS2=path/v2-f128-t128-r128.postcard TABLES=dir
# HOME=scratch-dir (holding the tree and real-options.env) skips the machine setup, the build and the shutdown.
set -Eeuo pipefail
R=$HOME/results
P=$HOME/outputs
mkdir -p "$R" "$P" "$HOME/work"
[[ ! -f $HOME/real-options.env ]] || source "$HOME/real-options.env"
stamp() { date -u +%FT%TZ; }
note() { echo "$(stamp) $*" >> "$R/progress.txt"; }
fail() { local rc=$?; trap - ERR; note "JOB_FAILED exit=$rc line=${1:-?}"; exit "$rc"; }
trap 'fail $LINENO' ERR
if [[ -f $HOME/resume.tgz ]]; then
  tar -xzf "$HOME/resume.tgz" -C "$HOME"
  sed -i -E 's/(^|[[:space:]])(ALL_DONE|JOB_FAILED)([[:space:]]|$)/\1previous-\2\3/g' "$R/progress.txt" 2>/dev/null || true
fi
job_start=$(date +%s)
note "JOB_START real"
imds() {
  local token
  token=$(curl -s -m 2 -X PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 60') || return 0
  curl -s -f -m 2 -H "X-aws-ec2-metadata-token: $token" "http://169.254.169.254/latest/meta-data/$1" || true
}
push() {
  [[ -n ${CKPT_S3:-} ]] || return 0
  aws s3 sync "$R/" "${CKPT_S3%/}/results/" --region "$region" --only-show-errors \
    --exclude '*.tmp' --exclude '*.state' >> "$R/push.log" 2>&1 || echo "$(stamp) push failed" >> "$R/push.log"
  aws s3 sync "$P/" "${CKPT_S3%/}/outputs/" --region "$region" --only-show-errors --exclude '*.tmp' >> "$R/push.log" 2>&1 ||
    echo "$(stamp) push of outputs failed" >> "$R/push.log"
}
push_state() {
  [[ -n ${CKPT_S3:-} && -s $1 ]] || return 0
  aws s3 cp "$1" "${CKPT_S3%/}/results/${1#"$R"/}" --region "$region" --only-show-errors >> "$R/push.log" 2>&1 ||
    echo "$(stamp) copy of ${1#"$R"/} failed" >> "$R/push.log"
}
timed=()
if [[ -n ${LOCAL_SOLVER:-} ]]; then
  solver=$LOCAL_SOLVER
  ehs2=$EHS2
  tables=$TABLES
  region=none
else
  if [[ -n ${MAX_MINUTES:-} ]]; then
    sudo shutdown -h "+$MAX_MINUTES" > /dev/null 2>&1 || true
    note "shutdown scheduled in $MAX_MINUTES minutes"
  fi
  region=$(imds placement/region)
  region=${region:-us-east-2}
  { echo "instance-type $(imds instance-type)"; echo "zone $(imds placement/availability-zone)"; echo "processors $(nproc)"
    free -g | sed -n 2p; } > "$R/machine.txt" 2>&1 || true
  mkdir -p "$HOME/src" "$HOME/ehs2" "$HOME/tables"
  sudo apt-get -o DPkg::Lock::Timeout=900 update -qq > "$R/setup.log" 2>&1
  sudo DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=900 install -y -qq build-essential pkg-config time >> "$R/setup.log" 2>&1
  if [[ ! -f $HOME/.cargo/env ]]; then
    curl -sSf https://sh.rustup.rs | sh -s -- -y --default-toolchain 1.97.0 --profile minimal >> "$R/setup.log" 2>&1
  fi
  source "$HOME/.cargo/env"
  tar -xf "$HOME/src.tar" -C "$HOME/src"
  (cd "$HOME/src" && cargo build --release -p mw-preflop --example trunk_solve > "$R/build.log" 2>&1)
  solver=$HOME/src/target/release/examples/trunk_solve
  { rustc --version; sha256sum "$solver"; } >> "$R/build.log"
  ehs2=$HOME/ehs2/v2-f128-t128-r128.postcard
  [[ -s $ehs2 ]] || cp "$HOME/v2-f128-t128-r128.postcard" "$ehs2"
  tables=$HOME/tables
  for table in t2-v1.bin t3-v1-n4096-seed0.bin; do
    if [[ -s $HOME/$table && ! -s $tables/$table ]]; then cp "$HOME/$table" "$tables/$table"; fi
  done
  timed=(/usr/bin/time -v -o)
fi
shopt -s nullglob
trees=("$HOME"/*.toml)
(( ${#trees[@]} == 1 )) || { echo "expected one uploaded tree, found ${#trees[@]}" >&2; false; }
tree=${trees[0]}; name=${tree##*/}; name=${name%.toml}
out=$R/$name; big=$P/$name; work=$HOME/work/$name
mkdir -p "$out" "$big" "$work"
if [[ -n ${CKPT_S3:-} ]]; then
  aws s3 sync "${CKPT_S3%/}/outputs/" "$P/" --region "$region" --only-show-errors >> "$R/push.log" 2>&1 || true
fi
state_dir=$work
[[ -z ${CKPT_S3:-} ]] || state_dir=$out
stop=$work/STOP
rm -f "$stop"
watcher=
if [[ -z ${LOCAL_SOLVER:-} ]]; then
  ( while :; do
      if [[ -n $(imds spot/instance-action) ]]; then note 'SPOT_NOTICE'; touch "$stop"; break; fi
      sleep 5
    done ) &
  watcher=$!
  trap '[[ -z $watcher ]] || kill $watcher 2>/dev/null || true' EXIT
fi
# run LABEL LOG COMMAND...: the command under /usr/bin/time when it is there, its output appended to LOG.
run() {
  local label=$1 log=$2
  shift 2
  if (( ${#timed[@]} )); then "${timed[@]}" "$out/$label.time" "$@" >> "$log" 2>&1; else "$@" >> "$log" 2>&1; fi
}

threads=${THREADS:-$(nproc)}
seed=${SEED:-0}
iters=${ITERS:-2000}
deals=${DEALS:-8192}
loose=${LOOSE:-1024}
common=(--config "$tree" --leaf-model l1 --ehs2-cache "$ehs2" --l1-cards "recommended:$ehs2"
  --l1-leaf-flop-groups none --tables-dir "$tables" --l1-eval-sampling stratified --l1-seed "$seed" --seed "$seed"
  --t3-seed 0 --k4-samples 2048 --t3-samples 4096 --threads "$threads")
# solve PREFIX ITERATIONS EVAL_EVERY EVAL_BOARDS LOG [flags...]
solve() {
  local prefix=$1 n=$2 every=$3 boards=$4 log=$5
  shift 5
  run "${prefix##*/}" "$log" "$solver" "${common[@]}" --l1-boards 32 --solver-k4-samples 256 \
    --solver-k4-min-samples 16 --iterations "$n" --eval-every "$every" --l1-eval-boards "$boards" \
    --output "$prefix.json" --output-profile "$prefix.profile.json" --output-postflop "$prefix.postflop.bin" "$@"
}
# score PREFIX PROFILE POSTFLOP BOARDS DEALS LOOSE FIT_BOARDS FIT_DEALS LOG
score() {
  run "${1##*/}" "$9" "$solver" "${common[@]}" --evaluate-profile "$2" --evaluate-postflop "$3" \
    --l1-eval-boards "$4" --l1-eval-seed 0 --l1-eval-control false --l1-eval-regression false --real-deals "$5" \
    --real-loose-deals "$6" --real-seed 0 --real-fit-boards "$7" --real-fit-deals "$8" --real-fit-seed 1 \
    --output "$1.json"
  [[ -s $1.json ]]
}

if [[ ! -s $out/smoke.done ]]; then
  note "START $name smoke"
  : > "$out/smoke.log"
  solve "$work/smoke" 2 2 16 "$out/smoke.log" --print-every 1
  score "$work/smoke.real" "$work/smoke.profile.json" "$work/smoke.postflop.bin" 16 256 64 16 256 "$out/smoke.log"
  rm -f "$work"/smoke.* "$out"/smoke.time "$out"/smoke.real.time
  echo done > "$out/smoke.done"
  note "END $name smoke"
  push
fi

if [[ ! -s $out/solve.done ]]; then
  note "START $name solve target=$iters threads=$threads seed=$seed"
  solve "$work/solve" "$iters" "${EVAL_EVERY:-1000}" "${EVAL_BOARDS:-4096}" "$out/solve.log" --print-every 100 \
    --stop-file "$stop" --state "$state_dir/solve.state" --state-every "${STATE_SECONDS:-1200}"
  if [[ -e $stop ]]; then
    push_state "$state_dir/solve.state"; push
    note "INTERRUPTED $name solve"
    sleep infinity
  fi
  cp "$work/solve.json" "$out/solve.json"
  mv "$work/solve.profile.json" "$big/solve.profile.json"
  mv "$work/solve.postflop.bin" "$big/solve.postflop.bin"
  gzip -c "$big/solve.profile.json" > "$out/solve.profile.json.gz"
  (cd "$big" && sha256sum solve.profile.json solve.postflop.bin) > "$out/sha256.txt"
  echo done > "$out/solve.done"
  note "END $name solve"
  push
fi

# The seconds of the two phases of a scoring log: "Real deals: ...; 12.3s; mean attempts ...; fit 4.5s".
phases() { sed -nE 's/^Real deals:.*; ([0-9.]+)s; mean attempts [0-9.]+; fit ([0-9.]+)s.*/\1 \2/p' "$1" | tail -1; }
pilot_boards=${PILOT_BOARDS:-64}
pilot_fit_boards=${PILOT_FIT_BOARDS:-32}
sizes=${SIZES:-4096 2048 16384;4096 2048 8192;2048 1024 8192;1024 512 8192}
pilot_fit_deals=${sizes%%;*}; pilot_fit_deals=${pilot_fit_deals##* }
if [[ ! -s $out/pilot.done ]]; then
  note "START $name pilot boards=$pilot_boards fit_boards=$pilot_fit_boards fit_deals=$pilot_fit_deals"
  : > "$out/pilot.log"
  before=$(date +%s)
  score "$out/pilot" "$big/solve.profile.json" "$big/solve.postflop.bin" "$pilot_boards" "$deals" "$loose" \
    "$pilot_fit_boards" "$pilot_fit_deals" "$out/pilot.log"
  read -r eval_seconds fit_seconds <<< "$(phases "$out/pilot.log")"
  [[ -n ${fit_seconds:-} ]]
  echo "$(( $(date +%s) - before )) $eval_seconds $fit_seconds" > "$out/pilot.done"
  note "END $name pilot wall=$(( $(date +%s) - before ))s eval=${eval_seconds}s fit=${fit_seconds}s"
  push
fi

if [[ ! -s $out/score.done ]]; then
  read -r pilot_wall eval_seconds fit_seconds < "$out/pilot.done"
  left=999999999
  [[ -z ${MAX_MINUTES:-} ]] || left=$(( (MAX_MINUTES - ${MARGIN_MINUTES:-25}) * 60 - ($(date +%s) - job_start) ))
  chosen=; predicted=
  IFS=';' read -ra entries <<< "$sizes"
  for entry in "${entries[@]}"; do
    read -r boards fit_boards fit_deals <<< "$entry"
    predicted=$(awk -v w="$pilot_wall" -v e="$eval_seconds" -v f="$fit_seconds" -v pb="$pilot_boards" \
      -v pf="$pilot_fit_boards" -v pd="$pilot_fit_deals" -v b="$boards" -v fb="$fit_boards" -v fd="$fit_deals" \
      'BEGIN { printf "%d", 600 + 1.15 * ((w - e - f) + b * e / pb + fb * (f / pf) * (fd / pd)) }')
    chosen="$boards $fit_boards $fit_deals"
    note "size $chosen predicted=${predicted}s left=${left}s"
    (( predicted > left )) || break
  done
  read -r boards fit_boards fit_deals <<< "$chosen"
  echo "$chosen predicted=$predicted left=$left" > "$out/score.size"
  note "START $name score boards=$boards deals=$deals loose=$loose fit_boards=$fit_boards fit_deals=$fit_deals"
  : > "$out/score.log"
  score "$out/score" "$big/solve.profile.json" "$big/solve.postflop.bin" "$boards" "$deals" "$loose" "$fit_boards" \
    "$fit_deals" "$out/score.log"
  echo done > "$out/score.done"
  note "END $name score"
  push
fi
[[ -z $watcher ]] || kill "$watcher" 2>/dev/null || true
tar -czf "$HOME/final.tgz" --exclude='*.state' --exclude='*.state.tmp' -C "$HOME" results
if [[ -z ${LOCAL_SOLVER:-} ]]; then
  sudo shutdown -c > /dev/null 2>&1 || true
  sudo shutdown -h +30 > /dev/null 2>&1 || true
fi
note ALL_DONE
