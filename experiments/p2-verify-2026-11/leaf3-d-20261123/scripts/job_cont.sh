#!/usr/bin/env bash
# Remote job of experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh for the cause checks of U20 on the cash reference
# tree: continue the saved 1000-iteration states of a job_k1.sh run (off and form D) and value classes by their best
# continuation.
#
# Steps (each skipped when results/NAME/STEP.done exists):
#   MODE-1000     reload MODE.state (already at its target), write the profile and the Postflop average, then
#                 node_ev_cards --actor-best-response true (MODE.br.nodeev.json.gz)
#   off-1500      continue off to CONT iterations (evaluated at CONT)
#   d-fixed-1500  continue d to CONT with the last tables (--l1-leaf3-d-last 1000: no refresh after 1000)
#   d-1500        continue d to CONT with refreshes as before (a fresh copy of the 1000-iteration state)
# The 1000-iteration states come from SOURCE_S3 (s3://bucket/prefix of the job_k1.sh run, results/NAME/MODE.state).
# Continued states stay on the instance (not pushed); a relaunch repeats an unfinished step from its 1000 state.
#
# Uploaded extras: exactly one tree NAME.toml, v2-f128-t128-r128.postcard, t2-v1.bin, t3-v1-n4096-seed0.bin and
# k1-options.env (shell assignments: THREADS, SOURCE_S3, CONT=1500, EVAL=1000, MAX_MINUTES, LEAF3_D_EVERY,
# LEAF3_D_SAMPLES, the other LEAF3_D_* of the source run). EVAL is the evaluation interval and is part of the
# state identity: it must equal the source run's --eval-every (job_k1.sh: ITERS).
#
# Outputs: results/NAME/{STEP.json,STEP.log,STEP.time,STEP.done}, outputs/NAME/{MODE.br.nodeev.json.gz,
# STEP.profile.json(.leaf3.json)}.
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
note "JOB_START cont"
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
shopt -s nullglob
trees=("$HOME"/*.toml)
(( ${#trees[@]} == 1 )) || { echo "expected one uploaded tree, found ${#trees[@]}" >&2; false; }
tree=${trees[0]}; name=${tree##*/}; name=${name%.toml}
out=$R/$name; big=$P/$name; work=$HOME/work/$name
mkdir -p "$out" "$big" "$work"
[[ -n ${SOURCE_S3:-} ]] || { echo "SOURCE_S3 is required" >&2; false; }
if [[ -n ${CKPT_S3:-} ]]; then
  aws s3 sync "${CKPT_S3%/}/outputs/" "$P/" --region "$region" --only-show-errors >> "$R/push.log" 2>&1 || true
fi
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
threads=${THREADS:-$(nproc)}
cont=${CONT:-1500}
every=${EVAL:-1000}

# fetch MODE: the 1000-iteration state of the source run into $work/MODE.state.
fetch() {
  rm -f "$work"/*.state "$work"/*.postflop.bin
  aws s3 cp "${SOURCE_S3%/}/results/$name/$1.state" "$work/$1.state" --region "$region" --only-show-errors
}
# solve STEP MODE ITERATIONS [extra trunk_solve arguments...]: run trunk_solve on $work/MODE.state.
solve() {
  local step=$1 mode=$2 iterations=$3; shift 3
  local extra=()
  [[ $mode == off ]] || extra=(--l1-leaf3-transfer d "${d_options[@]}")
  note "START $name $step target=$iterations threads=$threads"
  /usr/bin/time -v -o "$out/$step.time" "$solver" --config "$tree" --leaf-model l1 --ehs2-cache "$ehs2" \
    --l1-cards "recommended:$ehs2" --l1-leaf-flop-groups none --tables-dir "$HOME/tables" --l1-boards 32 \
    --l1-seed 0 --seed 0 --t3-seed 0 --k4-samples 2048 --t3-samples 4096 --solver-k4-samples 256 \
    --solver-k4-min-samples 16 --l1-eval-boards 1024 "${extra[@]}" "$@" --iterations "$iterations" \
    --eval-every "$every" --print-every 100 --threads "$threads" --stop-file "$stop" --state "$work/$mode.state" \
    --state-every 1e9 --output "$work/$step.json" --output-profile "$work/$step.profile.json" \
    --output-postflop "$work/$step.postflop.bin" >> "$out/$step.log" 2>&1
  if [[ -e $stop ]]; then
    push
    note "INTERRUPTED $name $step"
    sleep infinity
  fi
  cp "$work/$step.json" "$out/$step.json"
  cp "$work/$step.profile.json" "$big/$step.profile.json"
  [[ $mode == off ]] || cp "$work/$step.profile.json.leaf3.json" "$big/$step.profile.json.leaf3.json"
}
done_step() { echo done > "$out/$1.done"; note "END $name $1"; push; }
pending() { [[ ! -s $out/$1.done ]]; }

for mode in off d; do
  if pending "$mode-1000" || { [[ $mode == off ]] && pending off-$cont; } ||
    { [[ $mode == d ]] && pending d-fixed-$cont; }; then
    fetch "$mode"
    solve "$mode-1000" "$mode" 1000
    transfer=()
    [[ $mode == off ]] || transfer=(--l1-leaf3-transfer d --l1-leaf3-frozen "$big/$mode-1000.profile.json.leaf3.json")
    note "START $name $mode-1000 best-response values"
    /usr/bin/time -v -o "$out/$mode.br.nodeev.time" "$values" --config "$tree" --ehs2-cache "$ehs2" \
      --l1-cards "recommended:$ehs2" --l1-leaf-flop-groups none --tables-dir "$HOME/tables" "${transfer[@]}" \
      --profile "$big/$mode-1000.profile.json" --postflop "$work/$mode-1000.postflop.bin" --threads "$threads" \
      --actor-best-response true --output "$work/$mode.br.nodeev.json" > "$out/$mode.br.nodeev.log" 2>&1
    gzip -c "$work/$mode.br.nodeev.json" > "$big/$mode.br.nodeev.json.gz"
    rm -f "$work/$mode.br.nodeev.json" "$work/$mode-1000.postflop.bin"
    done_step "$mode-1000"
    if [[ $mode == off ]]; then
      solve "off-$cont" off "$cont"
      done_step "off-$cont"
    else
      solve "d-fixed-$cont" d "$cont" --l1-leaf3-d-last 1000
      done_step "d-fixed-$cont"
    fi
    rm -f "$work"/*.postflop.bin
  fi
done
if pending "d-$cont"; then
  fetch d
  solve "d-$cont" d "$cont"
  rm -f "$work"/*.postflop.bin
  done_step "d-$cont"
fi
rm -f "$work"/*.state
kill "$watcher" 2>/dev/null || true
tar -czf "$HOME/final.tgz" --exclude='*.state' --exclude='*.state.tmp' -C "$HOME" results
sudo shutdown -c > /dev/null 2>&1 || true
sudo shutdown -h +30 > /dev/null 2>&1 || true
note ALL_DONE
