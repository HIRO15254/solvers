#!/usr/bin/env bash
# Remote job of experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh for the leaf3 transfer experiment: the pass-2
# solve of job_w.sh repeated with the experimental leaf mode (--l1-leaf3-transfer) on, and before it a check of the
# mode on a finished solution. Made for Spot instances like job_w.sh (state to S3, a relaunch continues).
#
# Uploaded extras: exactly one tree NAME.toml, v2-f128-t128-r128.postcard, t2-v1.bin, t3-v1-n4096-seed0.bin,
# A.profile.json (the profile of pass 1 of the earlier run: the flop groups of every L1 leaf come from it) and
# leaf3-options.env. Start the launcher with CKPT_S3, INSTANCE_PROFILE and RESUME=1.
#
# leaf3-options.env (shell assignments):
#   THREADS=N               (solver threads; default: all processors)
#   ITERS=1000              (iterations of the solve with the mode on, from scratch)
#   HALF=500                (the iteration whose profile is also kept; 0: none)
#   G_EVERY=50              (the transferred amounts g of every partner leaf are logged every so many iterations)
#   LEAF3_FORM=b0          (transfer form: b0, b, c, or d)
#   LEAF3_D_EVERY, LEAF3_D_ITERATIONS, LEAF3_D_SAMPLES, LEAF3_D_FLOPS, LEAF3_D_BUCKETS, LEAF3_D_BET2, LEAF3_D_RAISE
#                            (optional Form D solver parameters)
#   STATE_SECONDS=900       (interval of the solver's state saves)
#   MAX_MINUTES=N           (this instance shuts itself down, and so terminates, N minutes after the job starts)
#   PREV_STATE_S3=s3://...  (the finished state of the earlier pass 2; empty: no check)
#   PREV_ITERS=2000         (the iteration that state stands at)
#   GATE_MINUTES=0          (after the check, wait this long for CKPT_S3/control/go before the solve; the object
#                            CKPT_S3/control/stop, or no object in time, ends the job without the solve. 0: no wait)
#   SOLVE=1                 (0: only the check)
#
# Steps, each skipped when its marker exists (results/NAME/{C.done,GATE.done,L.done}):
#   C     the earlier state is loaded with the mode off (it is finished, so no iteration is added) and writes its
#         profile and Postflop average again; node_ev_cards of that solution with the mode off and with the mode on
#                                                              -> P.nodeev.json.gz (off), C.nodeev.json.gz (on)
#   GATE  the wait described above (the comparison of the two exports is made where the job was started)
#   L     pass 2 from scratch with the mode on, ITERS iterations -> L.itHALF.profile.json, L.profile.json,
#         L.nodeev.json.gz, L.eval.json, and results/NAME/L.g.jsonl (the log of g)
# Everything else (the solve without evaluation, the stop file on a Spot notice, what goes to ~/results and
# ~/outputs) is as in job_w.sh.
set -Eeuo pipefail
R=$HOME/results
P=$HOME/outputs
mkdir -p "$R" "$P" "$HOME/src" "$HOME/ehs2" "$HOME/tables" "$HOME/work"
[[ ! -f $HOME/leaf3-options.env ]] || source "$HOME/leaf3-options.env"
stamp() { date -u +%FT%TZ; }
note() { echo "$(stamp) $*" >> "$R/progress.txt"; }
fail() { local rc=$?; trap - ERR; note "JOB_FAILED exit=$rc line=${1:-?}"; exit "$rc"; }
trap 'fail $LINENO' ERR
note "JOB_START leaf3"
if [[ -n ${MAX_MINUTES:-} ]]; then
  sudo shutdown -h "+$MAX_MINUTES" > /dev/null 2>&1 || true
  note "shutdown scheduled in $MAX_MINUTES minutes"
fi
imds() { # PATH -> body (empty on any failure)
  local token
  token=$(curl -s -m 2 -X PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 60') || return 0
  curl -s -f -m 2 -H "X-aws-ec2-metadata-token: $token" "http://169.254.169.254/latest/meta-data/$1" || true
}
region=$(imds placement/region)
region=${region:-us-east-2}
{ echo "instance-type $(imds instance-type)"; echo "zone $(imds placement/availability-zone)"; echo "processors $(nproc)"
  lscpu | grep -E 'Model name|Thread|Core|Socket' ; free -g | sed -n 2p; } > "$R/machine.txt" 2>&1 || true
# Fail before the build when the earlier state cannot be read from here.
if [[ -n ${PREV_STATE_S3:-} ]]; then
  aws s3 ls "$PREV_STATE_S3" --region "$region" 2>&1 | awk '{print $1, $2, $3}' > "$R/prev-state.txt"
  [[ -s $R/prev-state.txt ]] || { echo 'the earlier state is not readable' >&2; false; }
fi

# Uploads of this run to S3 (only with CKPT_S3). Never fatal.
push() { # the small results
  [[ -n ${CKPT_S3:-} ]] || return 0
  aws s3 sync "$R/" "${CKPT_S3%/}/results/" --region "$region" --only-show-errors \
    --exclude '*.tmp' --exclude '*.part' --exclude 'ckpt-sync.log' --exclude '*.state' >> "$R/push.log" 2>&1 ||
    echo "$(stamp) push failed" >> "$R/push.log"
}
push_outputs() {
  [[ -n ${CKPT_S3:-} ]] || return 0
  aws s3 sync "$P/" "${CKPT_S3%/}/outputs/" --region "$region" --only-show-errors --exclude '*.tmp' >> "$R/push.log" 2>&1 ||
    echo "$(stamp) push of outputs failed" >> "$R/push.log"
}
push_file() { # FILE under ~/results, at once
  [[ -n ${CKPT_S3:-} && -s $1 ]] || return 0
  local started=$SECONDS
  if aws s3 cp "$1" "${CKPT_S3%/}/results/${1#"$R"/}" --region "$region" --only-show-errors >> "$R/push.log" 2>&1; then
    echo "$(stamp) copied ${1#"$R"/} ($(stat -c %s "$1") bytes) in $(( SECONDS - started )) s" >> "$R/push.log"
  else
    echo "$(stamp) copy of ${1#"$R"/} failed" >> "$R/push.log"
  fi
}

# unattended-upgrades can hold the dpkg lock right after boot: wait for it instead of failing.
sudo apt-get -o DPkg::Lock::Timeout=900 update -qq > "$R/setup.log" 2>&1
sudo DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=900 install -y -qq build-essential pkg-config time >> "$R/setup.log" 2>&1
if [[ ! -f $HOME/.cargo/env ]]; then
  curl -sSf https://sh.rustup.rs | sh -s -- -y --default-toolchain 1.97.0 --profile minimal >> "$R/setup.log" 2>&1
fi
source "$HOME/.cargo/env"
tar -xf "$HOME/src.tar" -C "$HOME/src"
cd "$HOME/src"
cargo build --release -p mw-preflop --example trunk_solve --example node_ev_cards > "$R/build.log" 2>&1
solver=$HOME/src/target/release/examples/trunk_solve
values=$HOME/src/target/release/examples/node_ev_cards
{ rustc --version; sha256sum "$solver" "$values"; } >> "$R/build.log"
ehs2=$HOME/ehs2/v2-f128-t128-r128.postcard
[[ -s $ehs2 ]] || cp "$HOME/v2-f128-t128-r128.postcard" "$ehs2"
for table in t2-v1.bin t3-v1-n4096-seed0.bin; do
  if [[ -s $HOME/$table && ! -s $HOME/tables/$table ]]; then cp "$HOME/$table" "$HOME/tables/$table"; fi
done
sha256sum "$ehs2" "$HOME"/tables/* > "$R/tables.sha256" 2>&1 || true
shopt -s nullglob
trees=("$HOME"/*.toml)
(( ${#trees[@]} == 1 )) || { echo "expected one uploaded tree, found ${#trees[@]}" >&2; false; }
tree=${trees[0]}; name=${tree##*/}; name=${name%.toml}
out=$R/$name; big=$P/$name; work=$HOME/work/$name
mkdir -p "$out" "$big" "$work"
# A relaunched instance gets the outputs made so far back.
if [[ -n ${CKPT_S3:-} ]]; then
  aws s3 sync "${CKPT_S3%/}/outputs/" "$P/" --region "$region" --only-show-errors >> "$R/push.log" 2>&1 ||
    echo "$(stamp) restore of outputs failed" >> "$R/push.log"
fi
# The profile of pass 1 at the path the earlier run used (job_w.sh), so that the same flop groups are read.
[[ -s $big/A.profile.json ]] || cp "$HOME/A.profile.json" "$big/A.profile.json"
sha256sum "$big/A.profile.json" > "$out/A.profile.sha256"
# Solver states go to results (and so to S3) only when S3 is in use: they are too large for the launcher's download.
state_dir=$work
[[ -z ${CKPT_S3:-} ]] || state_dir=$out
stop=$work/STOP
rm -f "$stop"
common=(--config "$tree" --leaf-model l1 --ehs2-cache "$ehs2" --l1-cards "recommended:$ehs2"
  --tables-dir "$HOME/tables" --l1-boards 32 --l1-seed 0 --seed 0 --t3-seed 0 --k4-samples 2048 --t3-samples 4096
  --solver-k4-samples 256 --solver-k4-min-samples 16 --l1-eval-boards 1024)
form=${LEAF3_FORM:-b0}
[[ $form == b0 || $form == b || $form == c || $form == d ]] || { echo "invalid LEAF3_FORM: $form" >&2; exit 1; }
transfer=(--l1-leaf3-transfer "$form")
d_options=()
[[ -z ${LEAF3_D_EVERY:-} ]] || d_options+=(--l1-leaf3-d-every "$LEAF3_D_EVERY")
[[ -z ${LEAF3_D_ITERATIONS:-} ]] || d_options+=(--l1-leaf3-d-iterations "$LEAF3_D_ITERATIONS")
[[ -z ${LEAF3_D_SAMPLES:-} ]] || d_options+=(--l1-leaf3-d-samples "$LEAF3_D_SAMPLES")
[[ -z ${LEAF3_D_FLOPS:-} ]] || d_options+=(--l1-leaf3-d-flops "$LEAF3_D_FLOPS")
[[ -z ${LEAF3_D_BUCKETS:-} ]] || d_options+=(--l1-leaf3-d-buckets "$LEAF3_D_BUCKETS")
[[ -z ${LEAF3_D_BET2:-} ]] || d_options+=(--l1-leaf3-d-bet2 "$LEAF3_D_BET2")
[[ -z ${LEAF3_D_RAISE:-} ]] || d_options+=(--l1-leaf3-d-raise "$LEAF3_D_RAISE")
threads=${THREADS:-$(nproc)}
own="own:49:$big/A.profile.json"

# A Spot interruption notice asks the solver to stop after the current iteration.
( while :; do
    if [[ -n $(imds spot/instance-action) ]]; then note 'SPOT_NOTICE'; touch "$stop"; break; fi
    sleep 5
  done ) &
watcher=$!
trap 'kill $watcher 2>/dev/null || true' EXIT

reached() { # OUTPUT.json -> "ITERATIONS STOPPED(0|1)"
  python3 -c 'import json,sys; j=json.load(open(sys.argv[1])); print(j["iterations"], int(bool(j.get("stopped_by_stop_file"))))' "$1"
}
# solve PASS TARGET LOGNAME [SOLVER ARGS...]: one solver run of a pass towards TARGET iterations (continues its state).
solve() {
  local pass=$1 target=$2 log=$3 done_at stopped
  shift 3
  note "START $name $log target=$target threads=$threads"
  /usr/bin/time -v -o "$out/$log.time" "$solver" "${common[@]}" --l1-leaf-flop-groups "$own" "$@" \
    --iterations "$target" --eval-every 0 --print-every "${PRINT_EVERY:-100}" --threads "$threads" \
    --stop-file "$stop" --state "$state_dir/$pass.state" --state-every "${STATE_SECONDS:-900}" \
    --output "$work/$pass.json" --output-profile "$work/$pass.profile.json" \
    --output-postflop "$work/$pass.postflop.bin" >> "$out/$log.log" 2>&1
  read -r done_at stopped <<< "$(reached "$work/$pass.json")"
  note "END $name $log iterations=$done_at stopped=$stopped"
  if [[ -e $stop ]]; then
    # Interrupted: the state on disk is the newest; get it to S3 and wait for the instance to go.
    push_file "$state_dir/$pass.state"; push
    note "INTERRUPTED $name $log iterations=$done_at"
    sleep infinity
  fi
  (( done_at >= target )) || { echo "$log ended at $done_at of $target iterations" >&2; false; }
}
# node_values LABEL PROFILE POSTFLOP [ARGS...]: per-class action values at every Preflop decision.
node_values() {
  local label=$1 profile=$2 postflop=$3
  shift 3
  /usr/bin/time -v -o "$out/$label.nodeev.time" "$values" --config "$tree" --ehs2-cache "$ehs2" \
    --l1-cards "recommended:$ehs2" --l1-leaf-flop-groups "$own" --tables-dir "$HOME/tables" "$@" \
    --profile "$profile" --postflop "$postflop" --threads "$threads" --output "$work/$label.nodeev.json" > "$out/$label.nodeev.log" 2>&1
  gzip -c "$work/$label.nodeev.json" > "$big/$label.nodeev.json.gz.tmp"
  mv "$big/$label.nodeev.json.gz.tmp" "$big/$label.nodeev.json.gz"
  rm -f "$work/$label.nodeev.json"
  push_outputs
}
# evaluate LABEL PROFILE POSTFLOP [ARGS...]: one evaluation in evaluation mode.
evaluate() {
  local label=$1 profile=$2 postflop=$3
  shift 3
  /usr/bin/time -v -o "$out/$label.eval.time" "$solver" "${common[@]}" --l1-leaf-flop-groups "$own" "$@" \
    --threads "$threads" --evaluate-profile "$profile" --evaluate-postflop "$postflop" \
    --output "$out/$label.eval.json" > "$out/$label.eval.log" 2>&1
}

if [[ -n ${PREV_STATE_S3:-} && ! -s $out/C.done ]]; then
  prev=${PREV_ITERS:-2000}
  note "START $name check"
  # The state stays in ~/work: it is a copy and must not go back to S3 under this run's prefix.
  aws s3 cp "$PREV_STATE_S3" "$work/P.state" --region "$region" --only-show-errors >> "$R/push.log" 2>&1
  # Mode off, the options of the earlier run: a state that does not match is refused, a finished one adds nothing.
  /usr/bin/time -v -o "$out/P.time" timeout 30m "$solver" "${common[@]}" --l1-leaf-flop-groups "$own" \
    --iterations "$prev" --eval-every 0 --print-every 100 --threads "$threads" \
    --state "$work/P.state" --state-every 86400 \
    --output "$work/P.json" --output-profile "$work/P.profile.json" \
    --output-postflop "$work/P.postflop.bin" >> "$out/P.log" 2>&1
  read -r at _ <<< "$(reached "$work/P.json")"
  (( at == prev )) || { echo "the earlier state stands at iteration $at, expected $prev" >&2; false; }
  cp "$work/P.json" "$out/P.json"
  sha256sum "$work/P.profile.json" "$work/P.postflop.bin" > "$out/P.sha256"
  rm -f "$work/P.state"
  note "LOADED $name earlier state at iteration $at"
  node_values P "$work/P.profile.json" "$work/P.postflop.bin"
  note "OUTPUT $name P (mode off)"
  if [[ $form == b0 ]]; then
    node_values C "$work/P.profile.json" "$work/P.postflop.bin" "${transfer[@]}"
    note "OUTPUT $name C (mode on)"
  else
    note "SKIP $name C: earlier off-mode profile has no frozen $form cache"
  fi
  rm -f "$work/P.postflop.bin"
  echo done > "$out/C.done"; push
fi

go=1
[[ ${SOLVE:-1} == 1 ]] || go=0
if [[ $go == 1 && ${GATE_MINUTES:-0} != 0 && ! -s $out/GATE.done ]]; then
  [[ -n ${CKPT_S3:-} ]] || { echo 'GATE_MINUTES needs CKPT_S3' >&2; false; }
  note "GATE waiting up to $GATE_MINUTES minutes for control/go"
  go=0; deadline=$(( SECONDS + GATE_MINUTES * 60 ))
  while (( SECONDS < deadline )); do
    if aws s3 ls "${CKPT_S3%/}/control/stop" --region "$region" > /dev/null 2>&1; then note 'GATE stop'; break; fi
    if aws s3 ls "${CKPT_S3%/}/control/go" --region "$region" > /dev/null 2>&1; then note 'GATE go'; go=1; break; fi
    [[ ! -e $stop ]] || { note 'INTERRUPTED at the gate'; push; sleep infinity; }
    sleep 20
  done
  if [[ $go == 1 ]]; then echo done > "$out/GATE.done"; else note 'GATE closed: no solve'; fi
  push
fi

if [[ $go == 1 && ! -s $out/L.done ]]; then
  iters=${ITERS:-1000}; half=${HALF:-500}
  glog=(--l1-leaf3-log "$out/L.g.jsonl" --l1-leaf3-log-every "${G_EVERY:-50}")
  if (( half > 0 && half < iters )) && [[ ! -s $out/L1.done ]]; then
    # The profile at HALF: the solver stops there and the next run continues from its state.
    solve L "$half" L1 "${transfer[@]}" "${glog[@]}" "${d_options[@]}"
    read -r at _ <<< "$(reached "$work/L.json")"
    if (( at == half )); then
      cp "$work/L.profile.json" "$big/L.it$half.profile.json"; cp "$work/L.json" "$out/L.it$half.json"
      if [[ $form != b0 ]]; then cp "$work/L.profile.json.leaf3.json" "$big/L.it$half.profile.json.leaf3.json"; fi
      push_outputs; push_file "$state_dir/L.state"; push
      note "PROFILE $name L.it$half"
    else
      note "MISSED $name L.it$half: the restored state stands at iteration $at"
    fi
    echo done > "$out/L1.done"; push
  fi
  solve L "$iters" L "${transfer[@]}" "${glog[@]}" "${d_options[@]}"
  cp "$work/L.json" "$out/L.json"; cp "$work/L.profile.json" "$big/L.profile.json"
  frozen=()
  if [[ $form != b0 ]]; then
    cp "$work/L.profile.json.leaf3.json" "$big/L.profile.json.leaf3.json"
    frozen=(--l1-leaf3-frozen "$big/L.profile.json.leaf3.json")
  fi
  push_outputs; push_file "$state_dir/L.state"; push
  note "PROFILE $name L"
  node_values L "$big/L.profile.json" "$work/L.postflop.bin" "${transfer[@]}" "${frozen[@]}"
  note "OUTPUT $name L"
  note "START $name evaluation"
  evaluate L "$big/L.profile.json" "$work/L.postflop.bin" "${transfer[@]}" "${frozen[@]}"
  note "END $name evaluation"
  echo done > "$out/L.done"; push
fi
kill "$watcher" 2>/dev/null || true
# Solver states stay out of the downloaded archive (with S3 they are in the bucket).
tar -czf "$HOME/final.tgz" --exclude='*.state' --exclude='*.state.tmp' -C "$HOME" results outputs
# Without a launcher to delete it, the instance ends itself soon after the work.
sudo shutdown -c > /dev/null 2>&1 || true
sudo shutdown -h +30 > /dev/null 2>&1 || true
note ALL_DONE
