#!/usr/bin/env bash
# Remote job of experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh for the two-pass solve of one tree, made for
# Spot instances: evaluation is kept out of the solve, the state goes to S3, and a relaunch continues where the
# last saved state stands.
#
# Uploaded extras: exactly one tree NAME.toml, v2-f128-t128-r128.postcard, optionally t2-v1.bin and
# t3-v1-n4096-seed0.bin (else built here), optionally w-options.env. Start the launcher with CKPT_S3,
# INSTANCE_PROFILE and RESUME=1 for a run that has to survive an interruption.
#
# w-options.env (shell assignments, all optional):
#   MODE=full|timing        (full)
#   THREADS=N               (full: solver threads; default: all processors)
#   ITERS_A=2000 ITERS_B=2000 HALF_B=1000   (pass 1, pass 2, and the iteration of pass 2 whose outputs are kept)
#   STATE_SECONDS=900       (interval of the solver's state saves)
#   MAX_MINUTES=N           (this instance shuts itself down, and so terminates, N minutes after the job starts)
#   TIMING_THREADS="32 16"  (timing: one run per count; default: all processors)
#   TIMING_ITERS=20
#   TIMING_EXTRAS=1         (timing: with the outputs of the last count also the upload time of the state, the
#                            action values and one evaluation)
#
# Full mode, each step skipped when its marker exists (results/NAME/{A,B1,B}.done):
#   A      pass 1, ITERS_A iterations, no per-leaf flop groups           -> A.profile.json, A.nodeev.json.gz
#   B1     pass 2 to HALF_B, per-leaf flop groups from A.profile.json    -> B.itHALF.profile.json, B.itHALF.nodeev.json.gz
#   B      pass 2 continued from the same state to ITERS_B               -> B.profile.json, B.nodeev.json.gz,
#          and one evaluation of the final solution (evaluation mode)    -> B.eval.json
#   (*.nodeev.json.gz: node_ev_cards, the per-class action values at every Preflop decision)
# The solve itself runs with --eval-every 0: no evaluation inside it, so a stop saves the state at once.
# A Spot interruption notice creates the solver's stop file; the solver ends the iteration, saves its state, the
# state is copied to S3 at once, and the job waits for the instance to go. Without the notice the loss is what
# came after the last state that reached S3 (STATE_SECONDS plus the sync interval plus the upload).
# ~/results holds what is small (logs, time files, markers; the launcher downloads it every few minutes).
# ~/outputs holds the profiles and action values (tens of MB each): with S3 they go to PREFIX/outputs/ when they
# are made and are fetched from there; they are also in the final archive. The Postflop averages stay in ~/work.
set -Eeuo pipefail
R=$HOME/results
P=$HOME/outputs
mkdir -p "$R" "$P" "$HOME/src" "$HOME/ehs2" "$HOME/tables" "$HOME/work"
[[ ! -f $HOME/w-options.env ]] || source "$HOME/w-options.env"
MODE=${MODE:-full}
stamp() { date -u +%FT%TZ; }
note() { echo "$(stamp) $*" >> "$R/progress.txt"; }
fail() { local rc=$?; trap - ERR; note "JOB_FAILED exit=$rc line=${1:-?}"; exit "$rc"; }
trap 'fail $LINENO' ERR
note "JOB_START mode=$MODE"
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
# A relaunched instance gets the outputs made so far back (pass 2 reads the profile of pass 1).
if [[ -n ${CKPT_S3:-} ]]; then
  aws s3 sync "${CKPT_S3%/}/outputs/" "$P/" --region "$region" --only-show-errors >> "$R/push.log" 2>&1 ||
    echo "$(stamp) restore of outputs failed" >> "$R/push.log"
fi
# Solver states go to results (and so to S3) only when S3 is in use: they are too large for the launcher's download.
state_dir=$work
[[ -z ${CKPT_S3:-} || $MODE == timing ]] || state_dir=$out
stop=$work/STOP
rm -f "$stop"
common=(--config "$tree" --leaf-model l1 --ehs2-cache "$ehs2" --l1-cards "recommended:$ehs2"
  --tables-dir "$HOME/tables" --l1-boards 32 --l1-seed 0 --seed 0 --t3-seed 0 --k4-samples 2048 --t3-samples 4096
  --solver-k4-samples 256 --solver-k4-min-samples 16 --l1-eval-boards 1024)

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
# solve PASS TARGET GROUPS THREADS LOGNAME: one solver run of a pass towards TARGET iterations (continues its state).
solve() {
  local pass=$1 target=$2 groups=$3 threads=$4 log=$5 done_at stopped
  note "START $name $log target=$target threads=$threads"
  /usr/bin/time -v -o "$out/$log.time" "$solver" "${common[@]}" --l1-leaf-flop-groups "$groups" \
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
# node_values LABEL GROUPS THREADS PROFILE POSTFLOP: per-class action values at every Preflop decision.
node_values() {
  local label=$1 groups=$2 threads=$3
  /usr/bin/time -v -o "$out/$label.nodeev.time" "$values" --config "$tree" --ehs2-cache "$ehs2" \
    --l1-cards "recommended:$ehs2" --l1-leaf-flop-groups "$groups" --tables-dir "$HOME/tables" \
    --profile "$4" --postflop "$5" --threads "$threads" --output "$work/$label.nodeev.json" > "$out/$label.nodeev.log" 2>&1
  gzip -c "$work/$label.nodeev.json" > "$big/$label.nodeev.json.gz.tmp"
  mv "$big/$label.nodeev.json.gz.tmp" "$big/$label.nodeev.json.gz"
  rm -f "$work/$label.nodeev.json"
  push_outputs
}
# evaluate LABEL GROUPS THREADS PROFILE POSTFLOP: one evaluation in evaluation mode.
evaluate() {
  local label=$1 groups=$2 threads=$3
  /usr/bin/time -v -o "$out/$label.eval.time" "$solver" "${common[@]}" --l1-leaf-flop-groups "$groups" \
    --threads "$threads" --evaluate-profile "$4" --evaluate-postflop "$5" \
    --output "$out/$label.eval.json" > "$out/$label.eval.log" 2>&1
}

if [[ $MODE == timing ]]; then
  last=
  for threads in ${TIMING_THREADS:-$(nproc)}; do
    pass=T$threads; last=$threads
    rm -f "$state_dir/$pass.state"
    PRINT_EVERY=5 solve "$pass" "${TIMING_ITERS:-20}" none "$threads" "$pass"
    cp "$work/$pass.json" "$out/$pass.json"
    ls -l "$state_dir/$pass.state" "$work/$pass.postflop.bin" "$work/$pass.profile.json" > "$out/$pass.sizes.txt"
    note "TIMED $name threads=$threads"
  done
  if [[ ${TIMING_EXTRAS:-0} == 1 ]]; then
    pass=T$last
    if [[ -n ${CKPT_S3:-} ]]; then
      # How long the state takes to reach S3 (the copy is removed again).
      started=$SECONDS
      aws s3 cp "$state_dir/$pass.state" "${CKPT_S3%/}/timing/$pass.state" --region "$region" --only-show-errors >> "$R/push.log" 2>&1 || true
      echo "$(stamp) state of $(stat -c %s "$state_dir/$pass.state") bytes copied to S3 in $(( SECONDS - started )) s" >> "$R/push.log"
      aws s3 rm "${CKPT_S3%/}/timing/$pass.state" --region "$region" --only-show-errors >> "$R/push.log" 2>&1 || true
    fi
    cp "$work/$pass.profile.json" "$big/$pass.profile.json"; push_outputs
    note "START $name values"
    node_values "$pass" none "$last" "$big/$pass.profile.json" "$work/$pass.postflop.bin"
    note "START $name evaluation"
    evaluate "$pass" none "$last" "$big/$pass.profile.json" "$work/$pass.postflop.bin"
    note "END $name extras"
  fi
  rm -f "$state_dir"/T*.state
else
  threads=${THREADS:-$(nproc)}
  half=${HALF_B:-1000}
  own="own:49:$big/A.profile.json"
  # Each step ends with its marker. A relaunch repeats an unmarked step from the state that reached S3; a solver
  # run on a finished state adds nothing and writes the same outputs again.
  if [[ ! -s $out/A.done ]]; then
    solve A "${ITERS_A:-2000}" none "$threads" A
    cp "$work/A.json" "$out/A.json"; cp "$work/A.profile.json" "$big/A.profile.json"
    push_outputs; push_file "$state_dir/A.state"; push
    note "PROFILE $name A"
    node_values A none "$threads" "$big/A.profile.json" "$work/A.postflop.bin"
    echo done > "$out/A.done"; push
    note "OUTPUT $name A"
  fi
  # Pass 2 needs only the profile of pass 1.
  rm -f "$state_dir/A.state" "$work/A.postflop.bin"
  [[ -z ${CKPT_S3:-} ]] || aws s3 rm "${CKPT_S3%/}/results/$name/A.state" --region "$region" --only-show-errors >> "$R/push.log" 2>&1 || true
  if [[ ! -s $out/B1.done ]]; then
    solve B "$half" "$own" "$threads" B1
    read -r at _ <<< "$(reached "$work/B.json")"
    if (( at == half )); then
      cp "$work/B.profile.json" "$big/B.it$half.profile.json"; cp "$work/B.json" "$out/B.it$half.json"
      push_outputs; push_file "$state_dir/B.state"; push
      note "PROFILE $name B.it$half"
      node_values "B.it$half" "$own" "$threads" "$big/B.it$half.profile.json" "$work/B.postflop.bin"
      note "OUTPUT $name B.it$half"
    else
      note "MISSED $name B.it$half: the restored state stands at iteration $at"
    fi
    echo done > "$out/B1.done"; push
  fi
  if [[ ! -s $out/B.done ]]; then
    solve B "${ITERS_B:-2000}" "$own" "$threads" B
    cp "$work/B.json" "$out/B.json"; cp "$work/B.profile.json" "$big/B.profile.json"
    push_outputs; push_file "$state_dir/B.state"; push
    note "PROFILE $name B"
    node_values B "$own" "$threads" "$big/B.profile.json" "$work/B.postflop.bin"
    note "OUTPUT $name B"
    note "START $name evaluation"
    evaluate B "$own" "$threads" "$big/B.profile.json" "$work/B.postflop.bin"
    note "END $name evaluation"
    echo done > "$out/B.done"; push
  fi
fi
kill "$watcher" 2>/dev/null || true
# Solver states stay out of the downloaded archive (with S3 they are in the bucket).
tar -czf "$HOME/final.tgz" --exclude='*.state' --exclude='*.state.tmp' -C "$HOME" results outputs
# Without a launcher to delete it, the instance ends itself soon after the work.
sudo shutdown -c > /dev/null 2>&1 || true
sudo shutdown -h +30 > /dev/null 2>&1 || true
note ALL_DONE
