#!/usr/bin/env bash
# Remote job of experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh for stage 2 of the folded-card model on B7
# (examples/bench/6max_20bb.toml): the steps of run_stage2.sh on a cloud machine, with the solver arguments of
# real-deal-20261128/scripts/run_local.sh.
#
# STEPS (fold-options.env) lists what this instance does, in order. A step is skipped when its marker
# results/b7/STEP.done exists, so a relaunch continues:
#   solve:NAME:SEED:FOLD  ITERS iterations with --seed/--l1-seed SEED and --fold-cards FOLD (true|false); the state
#                         lives in results/ (it reaches S3 with CKPT_S3) and a Spot notice saves it
#   score:NAME            scores outputs/NAME/NAME.{profile.json,postflop.bin} on physical deals with
#                         --fold-cards true
# Before them, a smoke step solves 2 iterations and scores them on a few boards with the model on: a wrong flag or
# file fails there. A solution that is not solved on this instance is read from CKPT_S3/outputs/NAME/ (upload it
# before the launch).
#
# Uploaded extras: v2-f32-t32-r32.postcard, v2-f128-t128-r128.postcard, t2-v1.bin, t3-v1-n4096-seed0.bin and
# fold-options.env. Start the launcher with CKPT_S3, INSTANCE_PROFILE and RESUME=1.
#
# fold-options.env (shell assignments):
#   STEPS="solve:b7-fc-s1:1:true score:b7-fc-s1"
#   THREADS=N           (solver threads; default: all processors)
#   ITERS=1000          (iterations of a solve; it is evaluated once, at the end)
#   EVAL_BOARDS=4096    (evaluation boards of a solve and of a scoring)
#   DEALS=8192          (deals drawn per evaluation board of a scoring)
#   LOOSE=1024          (of them, the deals that give the loose value)
#   FIT_BOARDS=2048, FIT_DEALS=8192
#   STATE_SECONDS=900   (interval of the solver's state saves)
#   MAX_MINUTES=N       (this instance shuts itself down N minutes after the job starts)
#
# Outputs: results/b7/{smoke.log,NAME.{json,log,time,profile.json.gz},NAME.fc.{json,log,time,sha256}},
# outputs/NAME/NAME.{profile.json,postflop.bin}.
#
# Local dry run (Git Bash): LOCAL_SOLVER=path/trunk_solve.exe EHS2=dir TABLES=dir TREE=path/6max_20bb.toml
# HOME=scratch-dir (holding fold-options.env) skips the machine setup, the build and the shutdown.
set -Eeuo pipefail
R=$HOME/results
P=$HOME/outputs
mkdir -p "$R" "$P" "$HOME/work"
[[ ! -f $HOME/fold-options.env ]] || source "$HOME/fold-options.env"
stamp() { date -u +%FT%TZ; }
note() { echo "$(stamp) $*" >> "$R/progress.txt"; }
fail() { local rc=$?; trap - ERR; note "JOB_FAILED exit=$rc line=${1:-?}"; exit "$rc"; }
trap 'fail $LINENO' ERR
if [[ -f $HOME/resume.tgz ]]; then
  tar -xzf "$HOME/resume.tgz" -C "$HOME"
  sed -i -E 's/(^|[[:space:]])(ALL_DONE|JOB_FAILED)([[:space:]]|$)/\1previous-\2\3/g' "$R/progress.txt" 2>/dev/null || true
fi
note "JOB_START fold-cards steps=${STEPS:-}"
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
  ehs=$EHS2
  tables=$TABLES
  tree=$TREE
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
  # The Ubuntu archive answered 521 and 503 for minutes at a time on 2026-11-29: retry the packages, the third time
  # from another mirror of the same signed archive. A failed update is left to the install to judge.
  packages() {
    sudo apt-get -o DPkg::Lock::Timeout=900 update -qq || true
    sudo DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=900 install -y -qq build-essential pkg-config time
  }
  : > "$R/setup.log"
  installed=0
  for attempt in 1 2 3 4 5 6; do
    if packages >> "$R/setup.log" 2>&1; then installed=1; break; fi
    if (( attempt == 2 )); then
      sudo sed -i -E 's#https?://[a-z0-9.-]*(archive|security)\.ubuntu\.com/ubuntu/?#https://mirrors.edge.kernel.org/ubuntu/#' \
        /etc/apt/sources.list.d/ubuntu.sources
      echo 'switched to mirrors.edge.kernel.org' >> "$R/setup.log"
    fi
    sleep 30
  done
  (( installed ))
  if [[ ! -f $HOME/.cargo/env ]]; then
    curl -sSf https://sh.rustup.rs | sh -s -- -y --default-toolchain 1.97.0 --profile minimal >> "$R/setup.log" 2>&1
  fi
  source "$HOME/.cargo/env"
  tar -xf "$HOME/src.tar" -C "$HOME/src"
  (cd "$HOME/src" && cargo build --release -p mw-preflop --example trunk_solve > "$R/build.log" 2>&1)
  solver=$HOME/src/target/release/examples/trunk_solve
  { rustc --version; sha256sum "$solver"; } >> "$R/build.log"
  ehs=$HOME/ehs2
  for cache in v2-f32-t32-r32.postcard v2-f128-t128-r128.postcard; do
    [[ -s $ehs/$cache ]] || cp "$HOME/$cache" "$ehs/$cache"
  done
  tables=$HOME/tables
  for table in t2-v1.bin t3-v1-n4096-seed0.bin; do
    if [[ -s $HOME/$table && ! -s $tables/$table ]]; then cp "$HOME/$table" "$tables/$table"; fi
  done
  tree=$HOME/src/examples/bench/6max_20bb.toml
  timed=(/usr/bin/time -v -o)
fi
out=$R/b7; work=$HOME/work/b7
mkdir -p "$out" "$work"
if [[ -n ${CKPT_S3:-} ]]; then
  aws s3 sync "${CKPT_S3%/}/outputs/" "$P/" --region "$region" --only-show-errors >> "$R/push.log" 2>&1 || true
fi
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
iters=${ITERS:-1000}
boards=${EVAL_BOARDS:-4096}
common=(--config "$tree" --leaf-model l1 --tables-dir "$tables" --ehs2-cache "$ehs/v2-f32-t32-r32.postcard"
  --l1-cards "recommended:$ehs/v2-f128-t128-r128.postcard" --l1-leaf-flop-groups none --threads "$threads"
  --l1-eval-sampling stratified)
# solve LABEL PREFIX SEED ITERATIONS EVAL_BOARDS FOLD LOG [flags...]
solve() {
  local label=$1 prefix=$2 seed=$3 n=$4 eval_boards=$5 fold=$6 log=$7
  shift 7
  run "$label" "$log" "$solver" "${common[@]}" --l1-seed "$seed" --seed "$seed" --solver-k4-samples 256 \
    --solver-k4-min-samples 16 --iterations "$n" --eval-every "$n" --l1-eval-boards "$eval_boards" \
    --fold-cards "$fold" --output "$prefix.json" --output-profile "$prefix.profile.json" \
    --output-postflop "$prefix.postflop.bin" "$@"
}
# score LABEL OUTPUT PROFILE POSTFLOP BOARDS DEALS LOOSE FIT_BOARDS FIT_DEALS LOG
score() {
  run "$1" "${10}" "$solver" "${common[@]}" --evaluate-profile "$3" --evaluate-postflop "$4" \
    --l1-eval-boards "$5" --l1-eval-seed 0 --l1-eval-control false --l1-eval-regression false --real-deals "$6" \
    --real-loose-deals "$7" --real-seed 0 --real-fit-boards "$8" --real-fit-deals "$9" --real-fit-seed 1 \
    --fold-cards true --output "$2"
  [[ -s $2 ]]
}

if [[ ! -s $out/smoke.done ]]; then
  note "START smoke"
  : > "$out/smoke.log"
  solve smoke "$work/smoke" 1 2 16 true "$out/smoke.log" --print-every 1
  score smoke.fc "$work/smoke.fc.json" "$work/smoke.profile.json" "$work/smoke.postflop.bin" 16 256 64 16 256 \
    "$out/smoke.log"
  rm -f "$work"/smoke.* "$out"/smoke.time "$out"/smoke.fc.time
  echo done > "$out/smoke.done"
  note "END smoke"
  push
fi

for step in ${STEPS:-}; do
  marker=$out/${step//:/-}.done
  [[ ! -s $marker ]] || continue
  IFS=: read -r kind name seed fold <<< "$step"
  big=$P/$name
  mkdir -p "$big"
  case $kind in
  solve)
    note "START $step target=$iters threads=$threads"
    solve "$name" "$work/$name" "$seed" "$iters" "$boards" "$fold" "$out/$name.log" --print-every 100 \
      --stop-file "$stop" --state "$out/$name.state" --state-every "${STATE_SECONDS:-900}"
    if [[ -e $stop ]]; then
      push_state "$out/$name.state"; push
      note "INTERRUPTED $step"
      sleep infinity
    fi
    cp "$work/$name.json" "$out/$name.json"
    mv "$work/$name.profile.json" "$big/$name.profile.json"
    mv "$work/$name.postflop.bin" "$big/$name.postflop.bin"
    gzip -c "$big/$name.profile.json" > "$out/$name.profile.json.gz"
    rm -f "$out/$name.state"
    ;;
  score)
    [[ -s $big/$name.profile.json && -s $big/$name.postflop.bin ]]
    (cd "$big" && sha256sum "$name.profile.json" "$name.postflop.bin") > "$out/$name.fc.sha256"
    note "START $step boards=$boards deals=${DEALS:-8192} fit_boards=${FIT_BOARDS:-2048} fit_deals=${FIT_DEALS:-8192}"
    : > "$out/$name.fc.log"
    score "$name.fc" "$out/$name.fc.json" "$big/$name.profile.json" "$big/$name.postflop.bin" "$boards" \
      "${DEALS:-8192}" "${LOOSE:-1024}" "${FIT_BOARDS:-2048}" "${FIT_DEALS:-8192}" "$out/$name.fc.log"
    ;;
  *)
    echo "unknown step $step" >&2
    false
    ;;
  esac
  echo done > "$marker"
  note "END $step"
  push
done
[[ -z $watcher ]] || kill "$watcher" 2>/dev/null || true
tar -czf "$HOME/final.tgz" --exclude='*.state' --exclude='*.state.tmp' -C "$HOME" results
if [[ -z ${LOCAL_SOLVER:-} ]]; then
  sudo shutdown -c > /dev/null 2>&1 || true
  sudo shutdown -h +30 > /dev/null 2>&1 || true
fi
note ALL_DONE
