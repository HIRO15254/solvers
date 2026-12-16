#!/usr/bin/env bash
# Remote job of experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh for the cloud stage of the three-player flop
# policy (leaf3-m3-20261129): the cash General tree solved from scratch with the in-training three-player flop form
# and the mixed value (--l1-leaf3-d-own), then NashConv (the solver's evaluation at the last iteration), the share of
# Preflop lines that end in a flop with three or more players and, with VALUES=1, the per-class action values of
# every Preflop decision (node_ev_cards).
# A copy of ../../leaf3-d-20261123/scripts/job_k1.sh with LEAF3_D_OWN and, so that today's code reproduces that
# run's model, the bucketing of that run (--l1-relative-population board) and the bunching modes off.
#
# Uploaded extras: exactly one tree NAME.toml, v2-f128-t128-r128.postcard, t2-v1.bin, t3-v1-n4096-seed0.bin and
# k1-options.env. Start the launcher with CKPT_S3, INSTANCE_PROFILE and RESUME=1 (states go to S3, a relaunch
# continues).
#
# k1-options.env (shell assignments):
#   THREADS=N          (solver threads; default: all processors)
#   ITERS=1000         (iterations of each solve)
#   MODES="off d"      (the leaf3 modes, solved in this order)
#   LEAF3_D_EVERY, LEAF3_D_ITERATIONS, LEAF3_D_SAMPLES, LEAF3_D_FLOPS, LEAF3_D_BUCKETS, LEAF3_D_BET2, LEAF3_D_RAISE,
#   LEAF3_D_OWN
#   STATE_SECONDS=900  (interval of the solver's state saves)
#   MAX_MINUTES=N      (this instance shuts itself down N minutes after the job starts)
#   VALUES=0           (1: node_ev_cards after each solve, from the solve's Postflop average)
#
# Outputs: results/NAME/{MODE.json,MODE.log,MODE.time,MODE.done,ends.md},
# outputs/NAME/{MODE.profile.json(.leaf3.json),MODE.nodeev.json.gz}.
set -Eeuo pipefail
R=$HOME/results
P=$HOME/outputs
mkdir -p "$R" "$P" "$HOME/src" "$HOME/ehs2" "$HOME/tables" "$HOME/work"
[[ ! -f $HOME/k1-options.env ]] || source "$HOME/k1-options.env"
stamp() { date -u +%FT%TZ; }
note() { echo "$(stamp) $*" >> "$R/progress.txt"; }
fail() { local rc=$?; trap - ERR; note "JOB_FAILED exit=$rc line=${1:-?}"; exit "$rc"; }
trap 'fail $LINENO' ERR
if [[ -f $HOME/resume.tgz ]]; then
  tar -xzf "$HOME/resume.tgz" -C "$HOME"
  sed -i -E 's/(^|[[:space:]])(ALL_DONE|JOB_FAILED)([[:space:]]|$)/\1previous-\2\3/g' "$R/progress.txt" 2>/dev/null || true
fi
note "JOB_START m3"
if [[ -n ${MAX_MINUTES:-} ]]; then
  sudo shutdown -h "+$MAX_MINUTES" > /dev/null 2>&1 || true
  note "shutdown scheduled in $MAX_MINUTES minutes"
fi
imds() {
  local token
  token=$(curl -s -m 2 -X PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 60') || return 0
  curl -s -f -m 2 -H "X-aws-ec2-metadata-token: $token" "http://169.254.169.254/latest/meta-data/$1" || true
}
region=$(imds placement/region)
region=${region:-us-east-2}
{ echo "instance-type $(imds instance-type)"; echo "zone $(imds placement/availability-zone)"; echo "processors $(nproc)"
  free -g | sed -n 2p; } > "$R/machine.txt" 2>&1 || true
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

sudo apt-get -o DPkg::Lock::Timeout=900 update -qq > "$R/setup.log" 2>&1
sudo DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=900 install -y -qq build-essential pkg-config time >> "$R/setup.log" 2>&1
if [[ ! -f $HOME/.cargo/env ]]; then
  curl -sSf https://sh.rustup.rs | sh -s -- -y --default-toolchain 1.97.0 --profile minimal >> "$R/setup.log" 2>&1
fi
source "$HOME/.cargo/env"
tar -xf "$HOME/src.tar" -C "$HOME/src"
cd "$HOME/src"
cargo build --release -p mw-preflop --example trunk_solve --example line_ends --example node_ev_cards > "$R/build.log" 2>&1
solver=$HOME/src/target/release/examples/trunk_solve
ends=$HOME/src/target/release/examples/line_ends
values=$HOME/src/target/release/examples/node_ev_cards
{ rustc --version; sha256sum "$solver" "$ends" "$values"; } >> "$R/build.log"
ehs2=$HOME/ehs2/v2-f128-t128-r128.postcard
[[ -s $ehs2 ]] || cp "$HOME/v2-f128-t128-r128.postcard" "$ehs2"
for table in t2-v1.bin t3-v1-n4096-seed0.bin; do
  if [[ -s $HOME/$table && ! -s $HOME/tables/$table ]]; then cp "$HOME/$table" "$HOME/tables/$table"; fi
done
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
( while :; do
    if [[ -n $(imds spot/instance-action) ]]; then note 'SPOT_NOTICE'; touch "$stop"; break; fi
    sleep 5
  done ) &
watcher=$!
trap 'kill $watcher 2>/dev/null || true' EXIT

d_options=()
[[ -z ${LEAF3_D_EVERY:-} ]] || d_options+=(--l1-leaf3-d-every "$LEAF3_D_EVERY")
[[ -z ${LEAF3_D_ITERATIONS:-} ]] || d_options+=(--l1-leaf3-d-iterations "$LEAF3_D_ITERATIONS")
[[ -z ${LEAF3_D_SAMPLES:-} ]] || d_options+=(--l1-leaf3-d-samples "$LEAF3_D_SAMPLES")
[[ -z ${LEAF3_D_FLOPS:-} ]] || d_options+=(--l1-leaf3-d-flops "$LEAF3_D_FLOPS")
[[ -z ${LEAF3_D_BUCKETS:-} ]] || d_options+=(--l1-leaf3-d-buckets "$LEAF3_D_BUCKETS")
[[ -z ${LEAF3_D_BET2:-} ]] || d_options+=(--l1-leaf3-d-bet2 "$LEAF3_D_BET2")
[[ -z ${LEAF3_D_RAISE:-} ]] || d_options+=(--l1-leaf3-d-raise "$LEAF3_D_RAISE")
[[ -z ${LEAF3_D_OWN:-} ]] || d_options+=(--l1-leaf3-d-own "$LEAF3_D_OWN")
iters=${ITERS:-1000}
threads=${THREADS:-$(nproc)}
for mode in ${MODES:-off d}; do
  [[ ! -s $out/$mode.done ]] || continue
  extra=()
  [[ $mode == off ]] || extra=(--l1-leaf3-transfer "$mode" "${d_options[@]}")
  note "START $name $mode target=$iters threads=$threads"
  /usr/bin/time -v -o "$out/$mode.time" "$solver" --config "$tree" --leaf-model l1 --ehs2-cache "$ehs2" \
    --l1-cards "recommended:$ehs2" --l1-relative-population board --fold-cards false --disjoint-hands false \
    --board-cards false --l1-leaf-flop-groups none --tables-dir "$HOME/tables" --l1-boards 32 \
    --l1-seed 0 --seed 0 --t3-seed 0 --k4-samples 2048 --t3-samples 4096 --solver-k4-samples 256 \
    --solver-k4-min-samples 16 --l1-eval-boards 1024 "${extra[@]}" --iterations "$iters" --eval-every "$iters" \
    --print-every 100 --threads "$threads" --stop-file "$stop" --state "$state_dir/$mode.state" \
    --state-every "${STATE_SECONDS:-900}" --output "$work/$mode.json" --output-profile "$work/$mode.profile.json" \
    --output-postflop "$work/$mode.postflop.bin" >> "$out/$mode.log" 2>&1
  if [[ -e $stop ]]; then
    push_state "$state_dir/$mode.state"; push
    note "INTERRUPTED $name $mode"
    sleep infinity
  fi
  cp "$work/$mode.json" "$out/$mode.json"
  cp "$work/$mode.profile.json" "$big/$mode.profile.json"
  transfer=()
  if [[ $mode != off ]]; then
    cp "$work/$mode.profile.json.leaf3.json" "$big/$mode.profile.json.leaf3.json"
    transfer=(--l1-leaf3-transfer "$mode" --l1-leaf3-frozen "$big/$mode.profile.json.leaf3.json")
  fi
  push
  if [[ ${VALUES:-0} == 1 ]]; then
    note "START $name $mode values"
    /usr/bin/time -v -o "$out/$mode.nodeev.time" "$values" --config "$tree" --ehs2-cache "$ehs2" \
      --l1-cards "recommended:$ehs2" --l1-relative-population board --l1-leaf-flop-groups none \
      --tables-dir "$HOME/tables" "${transfer[@]}" \
      --profile "$big/$mode.profile.json" --postflop "$work/$mode.postflop.bin" --threads "$threads" \
      --output "$work/$mode.nodeev.json" > "$out/$mode.nodeev.log" 2>&1
    gzip -c "$work/$mode.nodeev.json" > "$big/$mode.nodeev.json.gz"
    rm -f "$work/$mode.nodeev.json"
  fi
  rm -f "$work/$mode.postflop.bin"
  echo done > "$out/$mode.done"
  note "END $name $mode"
  push
done
specs=()
for mode in ${MODES:-off d}; do specs+=(--profile "$mode=$big/$mode.profile.json"); done
"$ends" --config "$tree" --tables-dir "$HOME/tables" "${specs[@]}" > "$out/ends.md" 2> "$out/ends.log"
push
kill "$watcher" 2>/dev/null || true
tar -czf "$HOME/final.tgz" --exclude='*.state' --exclude='*.state.tmp' -C "$HOME" results
sudo shutdown -c > /dev/null 2>&1 || true
sudo shutdown -h +30 > /dev/null 2>&1 || true
note ALL_DONE
