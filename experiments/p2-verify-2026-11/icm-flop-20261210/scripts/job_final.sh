#!/usr/bin/env bash
# Remote job of experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh: the two-pass solve of one final table with flop
# leaves, with or without the card corrections (stage 3 of the ICM check). It is job_w.sh of
# w-wizard-icm-20261119 with the model flags, a smoke step, and the Postflop average kept for a later scoring.
#
# Uploaded extras: exactly one tree NAME.toml, v2-f128-t128-r128.postcard, t2-v1.bin, t2-ranks-v1.bin,
# t3-v1-n4096-seed0.bin, t3-disjoint-v1-n4096-seed0.bin and final-options.env. Start the launcher with CKPT_S3,
# INSTANCE_PROFILE and RESUME=1: the solver's state and the outputs live in S3, so a relaunch continues.
#
# final-options.env (shell assignments):
#   FOLD=true|false         (true: --fold-cards, --disjoint-hands and --board-cards, the product default)
#   THREADS=N               (solver threads; default: all processors)
#   ITERS_A=1000 ITERS_B=1000   (pass 1 without per-leaf flop groups, pass 2 with the groups of pass 1's profile)
#   STATE_SECONDS=1200      (interval of the solver's state saves)
#   MAX_MINUTES=N           (this instance shuts itself down N minutes after the job starts)
#   LEAF3=off|three         (three: after B, pass 2 again with --l1-leaf3-transfer three, step C; default off)
#   LEAF3_D_EVERY=100 LEAF3_D_SAMPLES=4000   (the three-player tables of step C: refresh interval, evaluation samples)
#   C_POINTS="1000 2000"    (iterations of step C that are kept and measured, ascending; default: ITERS_B alone)
#   C_TAIL=N                (N > 0: for every point P of C_POINTS also a branch FP: from step C's state at P - N,
#                            N more iterations with the three-player tables of P - N held fixed; default 0)
#   KEEP_STATE=1|0          (1: step C's states stay in S3 after the job, for a later continuation; default 0)
#   SMOKE_VALUES=1|0        (0: the smoke step skips the action values, which take as long as on a full solve:
#                            1 h 46 min each on a tree with 387 flop leaves, 2026-12-10; default 1)
#
# Steps, each skipped when its marker results/NAME/STEP.done exists:
#   smoke  2 iterations of each pass and the action values on them: a wrong flag or file fails here (its states
#          stay on the machine)
#   A      pass 1                         -> outputs/NAME/A.profile.json
#   B      pass 2, from 0 iterations      -> outputs/NAME/B.{profile.json,postflop.bin,nodeev.json.gz},
#          and one evaluation in the model (1024 boards) -> results/NAME/B.eval.json
#   C      (LEAF3=three) pass 2 with the three-player flop values, from 0 iterations, same flop groups as B
#          -> outputs/NAME/C.{profile.json,profile.json.leaf3.json,nodeev.json.gz}, results/NAME/C.eval.json;
#          a point P of C_POINTS other than ITERS_B is kept the same way as CP, its branch as FP
# final.tgz holds results/ and the profiles and action values; B.postflop.bin stays in S3 (CKPT_S3/outputs/);
# C.postflop.bin is not kept.
set -Eeuo pipefail
R=$HOME/results
P=$HOME/outputs
mkdir -p "$R" "$P" "$HOME/src" "$HOME/ehs2" "$HOME/tables" "$HOME/work"
source "$HOME/final-options.env"
: "${FOLD:?FOLD=true|false}"
stamp() { date -u +%FT%TZ; }
note() { echo "$(stamp) $*" >> "$R/progress.txt"; }
fail() { local rc=$?; trap - ERR; note "JOB_FAILED exit=$rc line=${1:-?}"; exit "$rc"; }
trap 'fail $LINENO' ERR
if [[ -f $HOME/resume.tgz ]]; then
  tar -xzf "$HOME/resume.tgz" -C "$HOME"
  sed -i -E 's/(^|[[:space:]])(ALL_DONE|JOB_FAILED)([[:space:]]|$)/\1previous-\2\3/g' "$R/progress.txt" 2>/dev/null || true
fi
note "JOB_START final fold=$FOLD"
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
    --exclude '*.tmp' --exclude '*.part' --exclude 'ckpt-sync.log' --exclude '*.state' >> "$R/push.log" 2>&1 ||
    echo "$(stamp) push failed" >> "$R/push.log"
}
push_outputs() {
  [[ -n ${CKPT_S3:-} ]] || return 0
  aws s3 sync "$P/" "${CKPT_S3%/}/outputs/" --region "$region" --only-show-errors --exclude '*.tmp' >> "$R/push.log" 2>&1 ||
    echo "$(stamp) push of outputs failed" >> "$R/push.log"
}
push_file() {
  [[ -n ${CKPT_S3:-} && -s $1 && $1 == "$R"/* ]] || return 0
  aws s3 cp "$1" "${CKPT_S3%/}/results/${1#"$R"/}" --region "$region" --only-show-errors >> "$R/push.log" 2>&1 ||
    echo "$(stamp) copy of ${1#"$R"/} failed" >> "$R/push.log"
}

# The Ubuntu archive answered 521 and 503 for minutes at a time on 2026-11-29: retry the packages, the third time
# from another mirror of the same signed archive.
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
(cd "$HOME/src" && cargo build --release -p mw-preflop --example trunk_solve --example node_ev_cards > "$R/build.log" 2>&1)
solver=$HOME/src/target/release/examples/trunk_solve
values=$HOME/src/target/release/examples/node_ev_cards
{ rustc --version; sha256sum "$solver" "$values"; } >> "$R/build.log"
ehs2=$HOME/ehs2/v2-f128-t128-r128.postcard
[[ -s $ehs2 ]] || cp "$HOME/v2-f128-t128-r128.postcard" "$ehs2"
for table in t2-v1.bin t2-ranks-v1.bin t3-v1-n4096-seed0.bin t3-disjoint-v1-n4096-seed0.bin; do
  if [[ -s $HOME/$table && ! -s $HOME/tables/$table ]]; then cp "$HOME/$table" "$HOME/tables/$table"; fi
done
sha256sum "$ehs2" "$HOME"/tables/* > "$R/tables.sha256" 2>&1 || true
shopt -s nullglob
trees=("$HOME"/*.toml)
(( ${#trees[@]} == 1 )) || { echo "expected one uploaded tree, found ${#trees[@]}" >&2; false; }
tree=${trees[0]}; name=${tree##*/}; name=${name%.toml}
out=$R/$name; big=$P/$name; work=$HOME/work/$name
mkdir -p "$out" "$big" "$work"
if [[ -n ${CKPT_S3:-} ]]; then
  aws s3 sync "${CKPT_S3%/}/outputs/" "$P/" --region "$region" --only-show-errors --exclude '*.postflop.bin' \
    >> "$R/push.log" 2>&1 || echo "$(stamp) restore of outputs failed" >> "$R/push.log"
fi
# Solver states go to results (and so to S3) only when S3 is in use: they are too large for the launcher's download.
state_dir=$work
[[ -z ${CKPT_S3:-} ]] || state_dir=$out
stop=$work/STOP
rm -f "$stop"
threads=${THREADS:-$(nproc)}
model=(--fold-cards "$FOLD" --disjoint-hands "$FOLD" --board-cards "$FOLD")
cards=(--config "$tree" --ehs2-cache "$ehs2" --l1-cards "recommended:$ehs2" --tables-dir "$HOME/tables" --t3-seed 0
  --k4-samples 2048 --t3-samples 4096 --threads "$threads" "${model[@]}")
common=("${cards[@]}" --leaf-model l1 --l1-boards 32 --l1-seed 0 --seed 0 --solver-k4-samples 256
  --solver-k4-min-samples 16 --l1-eval-sampling stratified --l1-eval-boards 1024)

( while :; do
    if [[ -n $(imds spot/instance-action) ]]; then note 'SPOT_NOTICE'; touch "$stop"; break; fi
    sleep 5
  done ) &
watcher=$!
trap 'kill $watcher 2>/dev/null || true' EXIT

reached() { # OUTPUT.json -> "ITERATIONS STOPPED(0|1)"
  python3 -c 'import json,sys; j=json.load(open(sys.argv[1])); print(j["iterations"], int(bool(j.get("stopped_by_stop_file"))))' "$1"
}
# solve PASS TARGET GROUPS LOGNAME [FLAGS...]: one solver run of a pass towards TARGET iterations (continues its
# state).
solve() {
  local pass=$1 target=$2 groups=$3 log=$4 done_at stopped
  shift 4
  note "START $name $log target=$target threads=$threads"
  /usr/bin/time -v -o "$out/$log.time" "$solver" "${common[@]}" --l1-leaf-flop-groups "$groups" "$@" \
    --iterations "$target" --eval-every 0 --print-every "${PRINT_EVERY:-100}" \
    --stop-file "$stop" --state "$state_dir/$pass.state" --state-every "${STATE_SECONDS:-1200}" \
    --output "$work/$pass.json" --output-profile "$work/$pass.profile.json" \
    --output-postflop "$work/$pass.postflop.bin" >> "$out/$log.log" 2>&1
  read -r done_at stopped <<< "$(reached "$work/$pass.json")"
  note "END $name $log iterations=$done_at stopped=$stopped"
  if [[ -e $stop ]]; then
    push_file "$state_dir/$pass.state"; push
    note "INTERRUPTED $name $log iterations=$done_at"
    sleep infinity
  fi
  (( done_at >= target )) || { echo "$log ended at $done_at of $target iterations" >&2; false; }
}
# node_values LABEL GROUPS PROFILE POSTFLOP OUTPUT [FLAGS...]: per-class action values at every Preflop decision.
node_values() {
  local label=$1 groups=$2 profile=$3 postflop=$4 output=$5
  shift 5
  /usr/bin/time -v -o "$out/$label.nodeev.time" "$values" "${cards[@]}" --l1-leaf-flop-groups "$groups" "$@" \
    --profile "$profile" --postflop "$postflop" --output "$output" > "$out/$label.nodeev.log" 2>&1
}

if [[ ! -s $out/smoke.done ]]; then
  note "START smoke"
  state_dir=$work PRINT_EVERY=1 solve S 2 none smoke
  state_dir=$work PRINT_EVERY=1 solve T 2 "own:49:$work/S.profile.json" smoke
  if [[ ${SMOKE_VALUES:-1} == 1 ]]; then
    node_values smoke "own:49:$work/S.profile.json" "$work/T.profile.json" "$work/T.postflop.bin" "$work/T.nodeev.json"
    [[ -s $work/T.nodeev.json ]]
  fi
  if [[ ${LEAF3:-off} != off ]]; then
    state_dir=$work PRINT_EVERY=1 solve U 2 "own:49:$work/S.profile.json" smoke --l1-leaf3-transfer "$LEAF3" \
      --l1-leaf3-d-every 2 --l1-leaf3-d-iterations 20000 --l1-leaf3-d-samples 100
    [[ -s $work/U.profile.json.leaf3.json ]]
    if (( ${C_TAIL:-0} > 0 )); then
      cp "$work/U.state" "$work/V.state"
      state_dir=$work PRINT_EVERY=1 solve V 4 "own:49:$work/S.profile.json" smoke --l1-leaf3-transfer "$LEAF3" \
        --l1-leaf3-d-every 2 --l1-leaf3-d-iterations 20000 --l1-leaf3-d-samples 100 --l1-leaf3-d-last 2
      cmp "$work/U.profile.json.leaf3.json" "$work/V.profile.json.leaf3.json"
    fi
    if [[ ${SMOKE_VALUES:-1} == 1 ]]; then
      node_values smoke "own:49:$work/S.profile.json" "$work/U.profile.json" "$work/U.postflop.bin" \
        "$work/U.nodeev.json" --l1-leaf3-transfer "$LEAF3" --l1-leaf3-frozen "$work/U.profile.json.leaf3.json"
      [[ -s $work/U.nodeev.json ]]
    fi
  fi
  rm -f "$state_dir"/{S,T,U,V}.state "$work"/{S,T,U,V}.* "$out"/smoke.time "$out"/smoke.nodeev.time
  echo done > "$out/smoke.done"
  note "END smoke"
  push
fi
own="own:49:$big/A.profile.json"
if [[ ! -s $out/A.done ]]; then
  solve A "${ITERS_A:-1000}" none A
  cp "$work/A.json" "$out/A.json"; cp "$work/A.profile.json" "$big/A.profile.json"
  push_outputs
  echo done > "$out/A.done"; push
  note "OUTPUT $name A"
fi
rm -f "$state_dir/A.state" "$work/A.postflop.bin"
[[ -z ${CKPT_S3:-} ]] || aws s3 rm "${CKPT_S3%/}/results/$name/A.state" --region "$region" --only-show-errors >> "$R/push.log" 2>&1 || true
if [[ ! -s $out/B.done ]]; then
  solve B "${ITERS_B:-1000}" "$own" B
  cp "$work/B.json" "$out/B.json"; cp "$work/B.profile.json" "$big/B.profile.json"
  cp "$work/B.postflop.bin" "$big/B.postflop.bin"
  (cd "$big" && sha256sum B.profile.json B.postflop.bin) > "$out/B.sha256"
  push_outputs; push
  note "PROFILE $name B"
  node_values B "$own" "$big/B.profile.json" "$big/B.postflop.bin" "$work/B.nodeev.json"
  gzip -c "$work/B.nodeev.json" > "$big/B.nodeev.json.gz.tmp"
  mv "$big/B.nodeev.json.gz.tmp" "$big/B.nodeev.json.gz"
  push_outputs
  note "START $name evaluation"
  /usr/bin/time -v -o "$out/B.eval.time" "$solver" "${common[@]}" --l1-leaf-flop-groups "$own" \
    --evaluate-profile "$big/B.profile.json" --evaluate-postflop "$big/B.postflop.bin" \
    --output "$out/B.eval.json" > "$out/B.eval.log" 2>&1
  note "END $name evaluation"
  rm -f "$state_dir/B.state"
  [[ -z ${CKPT_S3:-} ]] || aws s3 rm "${CKPT_S3%/}/results/$name/B.state" --region "$region" --only-show-errors >> "$R/push.log" 2>&1 || true
  echo done > "$out/B.done"; push
fi
if [[ ${LEAF3:-off} != off ]]; then
  three=(--l1-leaf3-transfer "$LEAF3" --l1-leaf3-d-every "${LEAF3_D_EVERY:-100}"
    --l1-leaf3-d-samples "${LEAF3_D_SAMPLES:-4000}")
  base=${ITERS_B:-1000}
  tail=${C_TAIL:-0}
  # snapshot LABEL PASS: keeps the outputs of PASS's last solver run as LABEL, with their action values and one
  # evaluation in the model. PASS's Postflop average must still be the one of that run.
  snapshot() {
    local label=$1 pass=$2 frozen
    cp "$work/$pass.json" "$out/$label.json"; cp "$work/$pass.profile.json" "$big/$label.profile.json"
    cp "$work/$pass.profile.json.leaf3.json" "$big/$label.profile.json.leaf3.json"
    push_outputs; push
    note "PROFILE $name $label"
    frozen=(--l1-leaf3-transfer "$LEAF3" --l1-leaf3-frozen "$big/$label.profile.json.leaf3.json")
    node_values "$label" "$own" "$big/$label.profile.json" "$work/$pass.postflop.bin" "$work/$label.nodeev.json" \
      "${frozen[@]}"
    gzip -c "$work/$label.nodeev.json" > "$big/$label.nodeev.json.gz.tmp"
    mv "$big/$label.nodeev.json.gz.tmp" "$big/$label.nodeev.json.gz"
    push_outputs
    note "START $name evaluation $label"
    /usr/bin/time -v -o "$out/$label.eval.time" "$solver" "${common[@]}" --l1-leaf-flop-groups "$own" "${frozen[@]}" \
      --evaluate-profile "$big/$label.profile.json" --evaluate-postflop "$work/$pass.postflop.bin" \
      --output "$out/$label.eval.json" > "$out/$label.eval.log" 2>&1
    note "END $name evaluation $label"
    echo done > "$out/$label.done"; push
  }
  drop_state() { # a state under results, here and in S3
    rm -f "$1"
    [[ -z ${CKPT_S3:-} || $1 != "$R"/* ]] ||
      aws s3 rm "${CKPT_S3%/}/results/${1#"$R"/}" --region "$region" --only-show-errors >> "$R/push.log" 2>&1 || true
  }
  for point in ${C_POINTS:-$base}; do
    label=C$point; (( point != base )) || label=C
    branch=F$point; from=$(( point - tail ))
    if [[ ! -s $out/$label.done ]]; then
      if (( tail > 0 )) && [[ ! -s $out/C$from.state ]]; then
        solve C "$from" "$own" "C$from" "${three[@]}"
        cp "$state_dir/C.state" "$out/C$from.state.tmp"
        mv "$out/C$from.state.tmp" "$out/C$from.state"
        push_file "$out/C$from.state"
      fi
      solve C "$point" "$own" "$label" "${three[@]}"
      snapshot "$label" C
    fi
    if (( tail > 0 )) && [[ ! -s $out/$branch.done ]]; then
      [[ -s $state_dir/$branch.state ]] || cp "$out/C$from.state" "$state_dir/$branch.state"
      solve "$branch" "$point" "$own" "$branch" "${three[@]}" --l1-leaf3-d-last "$from"
      snapshot "$branch" "$branch"
      drop_state "$state_dir/$branch.state"
      rm -f "$work/$branch.postflop.bin"
    fi
  done
  if [[ ${KEEP_STATE:-0} != 1 ]]; then
    drop_state "$state_dir/C.state"
    for point in ${C_POINTS:-$base}; do
      (( tail == 0 )) || drop_state "$out/C$(( point - tail )).state"
    done
  fi
fi
kill "$watcher" 2>/dev/null || true
tar -czf "$HOME/final.tgz" --exclude='*.state' --exclude='*.state.tmp' --exclude='*.postflop.bin' -C "$HOME" results outputs
sudo shutdown -c > /dev/null 2>&1 || true
sudo shutdown -h +30 > /dev/null 2>&1 || true
note ALL_DONE
