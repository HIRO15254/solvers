#!/usr/bin/env bash
# Remote job of experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh: scores the solutions of job_final.sh on
# physical deals (stage 3 of the ICM check). The scoring steps and the choice of their size are those of
# fold-cards-m6-20261129/scripts/job_k1_fold_cards.sh.
#
# STEPS (score-options.env) lists what this instance does, in order; a step is skipped when its marker
# results/STEP.done exists:
#   score:NAME   scores SOLUTIONS/p2v-NAME/outputs/final/B.{profile.json,postflop.bin} with the card corrections
#                in the evaluating model, whatever model solved it: the model's value next to the value on physical
#                deals, the gain on physical deals of the model's best responses (each half of the boards read on
#                the other half) and of the responses fitted to physical deals on other boards. A pilot on
#                PILOT_BOARDS boards times one board, then the first entry of SIZES whose predicted time fits in
#                this step's share of what is left of MAX_MINUTES is scored (the last entry if none fits)
#   plain:NAME   the value of the same solution in the model without the corrections, on the boards of score:NAME
#                (no deals): with the physical value of score:NAME it gives that model's error
# Before them, a smoke step scores the first solution on a few boards.
#
# Uploaded extras: exactly one tree NAME.toml, v2-f128-t128-r128.postcard, t2-v1.bin, t2-ranks-v1.bin,
# t3-v1-n4096-seed0.bin, t3-disjoint-v1-n4096-seed0.bin and score-options.env. Start the launcher with
# INSTANCE_PROFILE (read access to SOLUTIONS).
#
# score-options.env (shell assignments):
#   STEPS="score:final-on score:final-off plain:final-off"
#   SOLUTIONS=s3://bucket   S3_REGION=us-east-2
#   DEALS=8192 LOOSE=1024   (deals per board, and those of them that give the loose value)
#   SIZES="4096 2048 8192;2048 1024 8192;1024 512 8192;512 256 4096"   (BOARDS FIT_BOARDS FIT_DEALS, in order)
#   PILOT_BOARDS=64 PILOT_FIT_BOARDS=32
#   MAX_MINUTES=N           (this instance shuts itself down N minutes after the job starts)
#   DEADLINE=EPOCH          (seconds; the launcher stops then: an instance relaunched after a reclaim has only what
#                            is left until it, which replaces MAX_MINUTES)
#   MARGIN_MINUTES=15       (kept free at the end of MAX_MINUTES)
#
# Outputs: results/{smoke.log,NAME.{sha256,pilot.{json,log},real.{json,log,time,size},plain.{json,log,time}}}.
set -Eeuo pipefail
R=$HOME/results
mkdir -p "$R" "$HOME/src" "$HOME/ehs2" "$HOME/tables" "$HOME/work"
source "$HOME/score-options.env"
: "${STEPS:?}" "${SOLUTIONS:?}"
stamp() { date -u +%FT%TZ; }
note() { echo "$(stamp) $*" >> "$R/progress.txt"; }
fail() { local rc=$?; trap - ERR; note "JOB_FAILED exit=$rc line=${1:-?}"; exit "$rc"; }
trap 'fail $LINENO' ERR
if [[ -f $HOME/resume.tgz ]]; then
  tar -xzf "$HOME/resume.tgz" -C "$HOME"
  sed -i -E 's/(^|[[:space:]])(ALL_DONE|JOB_FAILED)([[:space:]]|$)/\1previous-\2\3/g' "$R/progress.txt" 2>/dev/null || true
fi
job_start=$(date +%s)
[[ -z ${DEADLINE:-} ]] || MAX_MINUTES=$(( (DEADLINE - job_start) / 60 ))
note "JOB_START score steps=$STEPS"
if [[ -n ${MAX_MINUTES:-} ]]; then
  sudo shutdown -h "+$MAX_MINUTES" > /dev/null 2>&1 || true
  note "shutdown scheduled in $MAX_MINUTES minutes"
fi
imds() {
  local token
  token=$(curl -s -m 2 -X PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 60') || return 0
  curl -s -f -m 2 -H "X-aws-ec2-metadata-token: $token" "http://169.254.169.254/latest/meta-data/$1" || true
}
{ echo "instance-type $(imds instance-type)"; echo "zone $(imds placement/availability-zone)"; echo "processors $(nproc)"
  free -g | sed -n 2p; } > "$R/machine.txt" 2>&1 || true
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
ehs2=$HOME/ehs2/v2-f128-t128-r128.postcard
[[ -s $ehs2 ]] || cp "$HOME/v2-f128-t128-r128.postcard" "$ehs2"
for table in t2-v1.bin t2-ranks-v1.bin t3-v1-n4096-seed0.bin t3-disjoint-v1-n4096-seed0.bin; do
  if [[ -s $HOME/$table && ! -s $HOME/tables/$table ]]; then cp "$HOME/$table" "$HOME/tables/$table"; fi
done
shopt -s nullglob
trees=("$HOME"/*.toml)
(( ${#trees[@]} == 1 )) || { echo "expected one uploaded tree, found ${#trees[@]}" >&2; false; }
tree=${trees[0]}
deals=${DEALS:-8192}
loose=${LOOSE:-1024}
common=(--config "$tree" --leaf-model l1 --ehs2-cache "$ehs2" --l1-cards "recommended:$ehs2"
  --tables-dir "$HOME/tables" --l1-eval-sampling stratified --t3-seed 0 --k4-samples 2048 --t3-samples 4096
  --threads "$(nproc)" --l1-seed 0 --seed 0 --l1-boards 32 --solver-k4-samples 256 --solver-k4-min-samples 16
  --l1-eval-seed 0 --l1-eval-control false --l1-eval-regression false)
# fetch NAME: the solution of run NAME, checked against the hashes its job recorded.
fetch() {
  local name=$1 dir=$HOME/work/$1 file
  mkdir -p "$dir"
  for file in A.profile.json B.profile.json B.postflop.bin; do
    [[ -s $dir/$file ]] || aws s3 cp "${SOLUTIONS%/}/p2v-$name/outputs/final/$file" "$dir/$file" \
      --region "${S3_REGION:-us-east-2}" --only-show-errors
  done
  aws s3 cp "${SOLUTIONS%/}/p2v-$name/results/final/B.sha256" "$R/$name.sha256" --region "${S3_REGION:-us-east-2}" \
    --only-show-errors
  (cd "$dir" && sha256sum -c "$R/$name.sha256") >> "$R/fetch.log" 2>&1
}
# score LABEL NAME OUTPUT BOARDS FIT_BOARDS FIT_DEALS LOG: physical deals, the corrections in the model.
score() {
  local dir=$HOME/work/$2
  /usr/bin/time -v -o "$R/$1.time" "$solver" "${common[@]}" --l1-leaf-flop-groups "own:49:$dir/A.profile.json" \
    --fold-cards true --disjoint-hands true --board-cards true \
    --evaluate-profile "$dir/B.profile.json" --evaluate-postflop "$dir/B.postflop.bin" --l1-eval-boards "$4" \
    --real-deals "$deals" --real-loose-deals "$loose" --real-seed 0 --real-fit-boards "$5" --real-fit-deals "$6" \
    --real-fit-seed 1 --output "$3" >> "$7" 2>&1
  [[ -s $3 ]]
}
# The seconds of a scoring log that grow with the boards (the model's evaluation and the deals) and of the fit.
phases() {
  local model
  model=$(sed -nE 's/^Evaluation:.* evaluation ([0-9.]+)s$/\1/p' "$1" | tail -1)
  sed -nE 's/^Real deals:.*; ([0-9.]+)s; mean attempts [0-9.]+; fit ([0-9.]+)s.*/\1 \2/p' "$1" | tail -1 |
    awk -v m="${model:-0}" '{ print $1 + m, $2 }'
}
pilot_boards=${PILOT_BOARDS:-64}
pilot_fit_boards=${PILOT_FIT_BOARDS:-32}
sizes=${SIZES:-4096 2048 8192;2048 1024 8192;1024 512 8192;512 256 4096}
pilot_fit_deals=${sizes%%;*}; pilot_fit_deals=${pilot_fit_deals##* }

read -ra steps <<< "$STEPS"
first=${steps[0]#*:}
if [[ ! -s $R/smoke.done ]]; then
  note "START smoke"
  fetch "$first"
  : > "$R/smoke.log"
  deals=256 loose=64 score smoke "$first" "$HOME/work/smoke.json" 16 16 256 "$R/smoke.log"
  rm -f "$R/smoke.time"
  echo done > "$R/smoke.done"
  note "END smoke"
fi
scorings=0
for step in "${steps[@]}"; do
  [[ $step != score:* || -s $R/${step//:/-}.done ]] || scorings=$(( scorings + 1 ))
done
for step in "${steps[@]}"; do
  marker=$R/${step//:/-}.done
  [[ ! -s $marker ]] || continue
  IFS=: read -r kind name <<< "$step"
  fetch "$name"
  dir=$HOME/work/$name
  case $kind in
  score)
    if [[ ! -s $R/$name.pilot.done ]]; then
      note "START pilot:$name boards=$pilot_boards fit_boards=$pilot_fit_boards fit_deals=$pilot_fit_deals"
      : > "$R/$name.pilot.log"
      before=$(date +%s)
      score "$name.pilot" "$name" "$R/$name.pilot.json" "$pilot_boards" "$pilot_fit_boards" "$pilot_fit_deals" \
        "$R/$name.pilot.log"
      read -r eval_seconds fit_seconds <<< "$(phases "$R/$name.pilot.log")"
      [[ -n ${fit_seconds:-} ]]
      echo "$(( $(date +%s) - before )) $eval_seconds $fit_seconds" > "$R/$name.pilot.done"
      rm -f "$R/$name.pilot.time"
      note "END pilot:$name wall=$(( $(date +%s) - before ))s eval=${eval_seconds}s fit=${fit_seconds}s"
    fi
    read -r pilot_wall eval_seconds fit_seconds < "$R/$name.pilot.done"
    left=999999999
    [[ -z ${MAX_MINUTES:-} ]] ||
      left=$(( ((MAX_MINUTES - ${MARGIN_MINUTES:-15}) * 60 - ($(date +%s) - job_start)) / scorings ))
    scorings=$(( scorings - 1 ))
    chosen=; predicted=
    IFS=';' read -ra entries <<< "$sizes"
    for entry in "${entries[@]}"; do
      read -r boards fit_boards fit_deals <<< "$entry"
      predicted=$(awk -v w="$pilot_wall" -v e="$eval_seconds" -v f="$fit_seconds" -v pb="$pilot_boards" \
        -v pf="$pilot_fit_boards" -v pd="$pilot_fit_deals" -v b="$boards" -v fb="$fit_boards" -v fd="$fit_deals" \
        'BEGIN { printf "%d", 300 + 1.15 * ((w - e - f) + b * e / pb + fb * (f / pf) * (fd / pd)) }')
      chosen="$boards $fit_boards $fit_deals"
      note "size $chosen predicted=${predicted}s left=${left}s"
      (( predicted > left )) || break
    done
    read -r boards fit_boards fit_deals <<< "$chosen"
    echo "$chosen predicted=$predicted left=$left" > "$R/$name.real.size"
    note "START $step boards=$boards deals=$deals loose=$loose fit_boards=$fit_boards fit_deals=$fit_deals"
    : > "$R/$name.real.log"
    score "$name.real" "$name" "$R/$name.real.json" "$boards" "$fit_boards" "$fit_deals" "$R/$name.real.log"
    ;;
  plain)
    read -r boards _ < "$R/$name.real.size"
    note "START $step boards=$boards"
    /usr/bin/time -v -o "$R/$name.plain.time" "$solver" "${common[@]}" \
      --l1-leaf-flop-groups "own:49:$dir/A.profile.json" --fold-cards false --disjoint-hands false \
      --board-cards false --evaluate-profile "$dir/B.profile.json" --evaluate-postflop "$dir/B.postflop.bin" \
      --l1-eval-boards "$boards" --output "$R/$name.plain.json" > "$R/$name.plain.log" 2>&1
    ;;
  *)
    echo "unknown step $step" >&2
    false
    ;;
  esac
  echo done > "$marker"
  note "END $step"
done
tar -czf "$HOME/final.tgz" -C "$HOME" results
sudo shutdown -c > /dev/null 2>&1 || true
sudo shutdown -h +30 > /dev/null 2>&1 || true
note ALL_DONE
