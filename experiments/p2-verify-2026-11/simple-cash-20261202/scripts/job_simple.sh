#!/usr/bin/env bash
# Remote job of experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh for the Simple tree (simple-cash-20261202):
# one uploaded tree solved in the product's trunk model, the per-class action values of every Preflop decision of
# the solution, and its scoring on physical deals. A copy of fold-cards-m6-20261129/scripts/job_k1_fold_cards.sh
# with the model flags of MODEL in every step and a values step.
#
# STEPS (simple-options.env) lists what this instance does, in order. A step is skipped when its marker
# results/TREE/STEP.done exists, so a relaunch continues:
#   solve:NAME:SEED  ITERS iterations with --seed/--l1-seed SEED; the state lives in results/ (it reaches S3 with
#                    CKPT_S3) and a Spot notice saves it
#   values:NAME      node_ev_cards on outputs/NAME/NAME.{profile.json,postflop.bin}: per-class action values of every
#                    Preflop decision, in the same model
#   score:NAME       scores outputs/NAME/NAME.{profile.json,postflop.bin} on physical deals with --seed/--l1-seed
#                    SCORE_SEED: a pilot on PILOT_BOARDS boards times one board, then the first entry of SIZES whose
#                    predicted time fits in what is left of MAX_MINUTES is scored (the last entry if none fits)
# Before them, a smoke step solves 2 iterations, takes their values and scores them on a few boards: a wrong flag
# or file fails there.
#
# Uploaded extras: exactly one tree TREE.toml, v2-f128-t128-r128.postcard, t2-v1.bin, t3-v1-n4096-seed0.bin,
# t3-disjoint-v1-n4096-seed0.bin, t2-ranks-v1.bin and simple-options.env (the two tables of the model with
# bunching are built on the machine when they are not uploaded). Start the launcher with CKPT_S3,
# INSTANCE_PROFILE and RESUME=1.
#
# simple-options.env (shell assignments):
#   STEPS="solve:simple-s0:0 values:simple-s0 score:simple-s0"
#   MODEL="--fold-cards true --disjoint-hands true --board-cards true"  (the trunk model of every step; this
#                        default is the product's chip EV default, `[solver] bunching = true`)
#   THREADS=N            (solver threads; default: all processors)
#   ITERS=2000           (iterations of a solve)
#   L1_BOARDS=32         (training boards per iteration of a solve; boards64-simple-20261208 uses 64)
#   EVAL_EVERY=1000      (a solve's evaluation interval)
#   EVAL_BOARDS=4096     (evaluation boards of a solve)
#   SCORE_SEED=0         (--seed and --l1-seed of a scoring)
#   DEALS=8192           (deals drawn per evaluation board of a scoring)
#   LOOSE=1024           (of them, the deals that give the loose value)
#   SIZES="4096 2048 16384;4096 2048 8192;2048 1024 8192;1024 512 8192"  (BOARDS FIT_BOARDS FIT_DEALS, in order)
#   PILOT_BOARDS=64, PILOT_FIT_BOARDS=32
#   STATE_SECONDS=1200   (interval of the solver's state saves)
#   MAX_MINUTES=N        (this instance shuts itself down N minutes after the job starts)
#   MARGIN_MINUTES=25    (kept free at the end of MAX_MINUTES when a scoring size is chosen)
#
# Outputs: results/TREE/{smoke.log,NAME.{json,log,time,profile.json.gz,nodeev.json.gz,nodeev.log},
# NAME.pilot.{json,log},NAME.real.{json,log,time,size,sha256}}, outputs/NAME/NAME.{profile.json,postflop.bin}.
#
# Local dry run (Git Bash): LOCAL_SOLVER=path/trunk_solve.exe LOCAL_VALUES=path/node_ev_cards.exe
# EHS2=path/v2-f128-t128-r128.postcard TABLES=dir HOME=scratch-dir (holding the tree and simple-options.env)
# skips the machine setup, the build and the shutdown.
set -Eeuo pipefail
R=$HOME/results
P=$HOME/outputs
mkdir -p "$R" "$P" "$HOME/work"
[[ ! -f $HOME/simple-options.env ]] || source "$HOME/simple-options.env"
stamp() { date -u +%FT%TZ; }
note() { echo "$(stamp) $*" >> "$R/progress.txt"; }
fail() { local rc=$?; trap - ERR; note "JOB_FAILED exit=$rc line=${1:-?}"; exit "$rc"; }
trap 'fail $LINENO' ERR
if [[ -f $HOME/resume.tgz ]]; then
  tar -xzf "$HOME/resume.tgz" -C "$HOME"
  sed -i -E 's/(^|[[:space:]])(ALL_DONE|JOB_FAILED)([[:space:]]|$)/\1previous-\2\3/g' "$R/progress.txt" 2>/dev/null || true
fi
job_start=$(date +%s)
note "JOB_START simple steps=${STEPS:-}"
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
  ev_tool=$LOCAL_VALUES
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
  (cd "$HOME/src" && cargo build --release -p mw-preflop --example trunk_solve --example node_ev_cards \
    > "$R/build.log" 2>&1)
  solver=$HOME/src/target/release/examples/trunk_solve
  ev_tool=$HOME/src/target/release/examples/node_ev_cards
  { rustc --version; sha256sum "$solver" "$ev_tool"; } >> "$R/build.log"
  ehs2=$HOME/ehs2/v2-f128-t128-r128.postcard
  [[ -s $ehs2 ]] || cp "$HOME/v2-f128-t128-r128.postcard" "$ehs2"
  tables=$HOME/tables
  for table in t2-v1.bin t3-v1-n4096-seed0.bin t3-disjoint-v1-n4096-seed0.bin t2-ranks-v1.bin; do
    if [[ -s $HOME/$table && ! -s $tables/$table ]]; then cp "$HOME/$table" "$tables/$table"; fi
  done
  timed=(/usr/bin/time -v -o)
fi
shopt -s nullglob
trees=("$HOME"/*.toml)
(( ${#trees[@]} == 1 )) || { echo "expected one uploaded tree, found ${#trees[@]}" >&2; false; }
tree=${trees[0]}; tree_name=${tree##*/}; tree_name=${tree_name%.toml}
out=$R/$tree_name; work=$HOME/work/$tree_name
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
iters=${ITERS:-2000}
deals=${DEALS:-8192}
loose=${LOOSE:-1024}
read -ra model <<< "${MODEL:---fold-cards true --disjoint-hands true --board-cards true}"
common=(--config "$tree" --leaf-model l1 --ehs2-cache "$ehs2" --l1-cards "recommended:$ehs2"
  --l1-leaf-flop-groups none --tables-dir "$tables" --l1-eval-sampling stratified --t3-seed 0 --k4-samples 2048
  --t3-samples 4096 --threads "$threads" "${model[@]}")
# solve LABEL PREFIX SEED ITERATIONS EVAL_EVERY EVAL_BOARDS LOG [flags...]
solve() {
  local label=$1 prefix=$2 seed=$3 n=$4 every=$5 boards=$6 log=$7
  shift 7
  run "$label" "$log" "$solver" "${common[@]}" --l1-seed "$seed" --seed "$seed" --l1-boards "${L1_BOARDS:-32}" \
    --solver-k4-samples 256 --solver-k4-min-samples 16 --iterations "$n" --eval-every "$every" \
    --l1-eval-boards "$boards" --output "$prefix.json" \
    --output-profile "$prefix.profile.json" --output-postflop "$prefix.postflop.bin" "$@"
}
# values LABEL OUTPUT PROFILE POSTFLOP LOG: the same cards, tables and model as the solve.
values() {
  run "$1" "$5" "$ev_tool" --config "$tree" --ehs2-cache "$ehs2" --l1-cards "recommended:$ehs2" \
    --l1-leaf-flop-groups none --tables-dir "$tables" --t3-seed 0 --t3-samples 4096 --k4-samples 2048 \
    --threads "$threads" "${model[@]}" --profile "$3" --postflop "$4" --output "$2"
  [[ -s $2 ]]
}
# score LABEL OUTPUT PROFILE POSTFLOP BOARDS DEALS LOOSE FIT_BOARDS FIT_DEALS LOG
score() {
  run "$1" "${10}" "$solver" "${common[@]}" --l1-seed "${SCORE_SEED:-0}" --seed "${SCORE_SEED:-0}" \
    --evaluate-profile "$3" --evaluate-postflop "$4" --l1-eval-boards "$5" --l1-eval-seed 0 \
    --l1-eval-control false --l1-eval-regression false --real-deals "$6" --real-loose-deals "$7" --real-seed 0 \
    --real-fit-boards "$8" --real-fit-deals "$9" --real-fit-seed 1 --output "$2"
  [[ -s $2 ]]
}

if [[ ! -s $out/smoke.done ]]; then
  note "START smoke"
  : > "$out/smoke.log"
  solve smoke "$work/smoke" 0 2 2 16 "$out/smoke.log" --print-every 1
  values smoke.nodeev "$work/smoke.nodeev.json" "$work/smoke.profile.json" "$work/smoke.postflop.bin" \
    "$out/smoke.log"
  score smoke.real "$work/smoke.real.json" "$work/smoke.profile.json" "$work/smoke.postflop.bin" 16 256 64 16 256 \
    "$out/smoke.log"
  rm -f "$work"/smoke.* "$out"/smoke.time "$out"/smoke.nodeev.time "$out"/smoke.real.time
  echo done > "$out/smoke.done"
  note "END smoke"
  push
fi

# The seconds of the two phases of a scoring log: "Real deals: ...; 12.3s; mean attempts ...; fit 4.5s".
phases() { sed -nE 's/^Real deals:.*; ([0-9.]+)s; mean attempts [0-9.]+; fit ([0-9.]+)s.*/\1 \2/p' "$1" | tail -1; }
pilot_boards=${PILOT_BOARDS:-64}
pilot_fit_boards=${PILOT_FIT_BOARDS:-32}
sizes=${SIZES:-4096 2048 16384;4096 2048 8192;2048 1024 8192;1024 512 8192}
pilot_fit_deals=${sizes%%;*}; pilot_fit_deals=${pilot_fit_deals##* }

for step in ${STEPS:-}; do
  marker=$out/${step//:/-}.done
  [[ ! -s $marker ]] || continue
  IFS=: read -r kind name seed <<< "$step"
  big=$P/$name
  mkdir -p "$big"
  case $kind in
  solve)
    note "START $step target=$iters threads=$threads"
    solve "$name" "$work/$name" "$seed" "$iters" "${EVAL_EVERY:-1000}" "${EVAL_BOARDS:-4096}" \
      "$out/$name.log" --print-every 100 --stop-file "$stop" --state "$out/$name.state" \
      --state-every "${STATE_SECONDS:-1200}"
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
  values)
    [[ -s $big/$name.profile.json && -s $big/$name.postflop.bin ]]
    note "START $step"
    : > "$out/$name.nodeev.log"
    values "$name.nodeev" "$work/$name.nodeev.json" "$big/$name.profile.json" "$big/$name.postflop.bin" \
      "$out/$name.nodeev.log"
    gzip -c "$work/$name.nodeev.json" > "$out/$name.nodeev.json.gz"
    rm -f "$work/$name.nodeev.json"
    ;;
  score)
    [[ -s $big/$name.profile.json && -s $big/$name.postflop.bin ]]
    (cd "$big" && sha256sum "$name.profile.json" "$name.postflop.bin") > "$out/$name.real.sha256"
    if [[ ! -s $out/$name.pilot.done ]]; then
      note "START pilot:$name boards=$pilot_boards fit_boards=$pilot_fit_boards fit_deals=$pilot_fit_deals"
      : > "$out/$name.pilot.log"
      before=$(date +%s)
      score "$name.pilot" "$out/$name.pilot.json" "$big/$name.profile.json" "$big/$name.postflop.bin" \
        "$pilot_boards" "$deals" "$loose" "$pilot_fit_boards" "$pilot_fit_deals" "$out/$name.pilot.log"
      read -r eval_seconds fit_seconds <<< "$(phases "$out/$name.pilot.log")"
      [[ -n ${fit_seconds:-} ]]
      echo "$(( $(date +%s) - before )) $eval_seconds $fit_seconds" > "$out/$name.pilot.done"
      rm -f "$out/$name.pilot.time"
      note "END pilot:$name wall=$(( $(date +%s) - before ))s eval=${eval_seconds}s fit=${fit_seconds}s"
      push
    fi
    read -r pilot_wall eval_seconds fit_seconds < "$out/$name.pilot.done"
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
    echo "$chosen predicted=$predicted left=$left" > "$out/$name.real.size"
    note "START $step boards=$boards deals=$deals loose=$loose fit_boards=$fit_boards fit_deals=$fit_deals"
    : > "$out/$name.real.log"
    score "$name.real" "$out/$name.real.json" "$big/$name.profile.json" "$big/$name.postflop.bin" "$boards" \
      "$deals" "$loose" "$fit_boards" "$fit_deals" "$out/$name.real.log"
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
