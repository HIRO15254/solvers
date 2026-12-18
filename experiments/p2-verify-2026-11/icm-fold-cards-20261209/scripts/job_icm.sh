#!/usr/bin/env bash
# Remote job of experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh for stage 2b of the ICM check
# (icm-fold-cards-20261209): the steps cross, solve and solved of yardstick.sh on one cloud machine, with the solver
# arguments of board-cards-20261201/scripts/run.sh. cloud_icm.sh launches it.
#
# Uploaded extras (flat in $HOME): icm-6max-checkdown.toml, icm6-model-i300.profile.json.gz (the plain model's
# solution), t2-v1.bin, t2-ranks-v1.bin, t3-v1-n4096-seed0.bin, t3-disjoint-v1-n4096-seed0.bin and icm-options.env.
#
# icm-options.env (shell assignments):
#   VARIANTS="disjoint-hands board-cards"   (the corrected models; they run side by side, each with an equal share
#                                            of the processors)
#   ITERS=300                               (iterations of a solve; it is evaluated at the start and at the end)
#   DEALS=4194304                           (physical deals of a scoring)
#
# Per VARIANT V, in order; a step whose marker results/V.STEP.done exists is skipped, so a relaunch with RESUME=1
# continues (a solve restarts from its first iteration):
#   cross   results/icm6-model.V.{json,log}: the plain model's solution on physical deals with the best responses
#           of the V model, no fitted responses
#   solve   results/icm6-V-i300.{json,log,profile.json.gz}: ITERS iterations in the V model
#   solved  results/icm6-V.model.{json,log}: the V model's solution on physical deals with the best responses of the
#           plain model, no fitted responses; results/icm6-V.V.{json,log}: its values in the V model (1,024 physical
#           deals, which are not to be read)
# Also results/{progress.txt,setup.log,build.log,machine.txt,V.STEP.time}.
#
# Local dry run (Git Bash): LOCAL_BIN=dir-of-the-examples TABLES=dir HOME=scratch-dir (holding the other extras)
# skips the machine setup and the build; THREADS sets the threads of each variant.
set -Eeuo pipefail
R=$HOME/results
W=$HOME/work
mkdir -p "$R" "$W"
note() { echo "$(date -u +%FT%TZ) $*" >> "$R/progress.txt"; }
fail() { local rc=$?; trap - ERR; note "JOB_FAILED exit=$rc line=${1:-?}"; exit "$rc"; }
trap 'fail $LINENO' ERR
if [[ -f $HOME/resume.tgz ]]; then
  tar -xzf "$HOME/resume.tgz" -C "$HOME"
  sed -i -E 's/(^|[[:space:]])(ALL_DONE|JOB_FAILED)([[:space:]]|$)/\1previous-\2\3/g' "$R/progress.txt" 2>/dev/null || true
fi
source "$HOME/icm-options.env"
note "JOB_START icm variants=$VARIANTS"
timed=()
if [[ -n ${LOCAL_BIN:-} ]]; then
  solver=$LOCAL_BIN/trunk_solve.exe
  scorer=$LOCAL_BIN/l0_real.exe
  tables=$TABLES
else
  sudo apt-get -o DPkg::Lock::Timeout=900 update -qq > "$R/setup.log" 2>&1
  sudo DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=900 install -y -qq build-essential pkg-config \
    time >> "$R/setup.log" 2>&1
  if [[ ! -f $HOME/.cargo/env ]]; then
    curl -sSf https://sh.rustup.rs | sh -s -- -y --default-toolchain 1.97.0 --profile minimal >> "$R/setup.log" 2>&1
  fi
  source "$HOME/.cargo/env"
  mkdir -p "$HOME/src" "$HOME/tables"
  tar -xf "$HOME/src.tar" -C "$HOME/src"
  (cd "$HOME/src" && cargo build --release -p mw-preflop --example trunk_solve --example l0_real > "$R/build.log" 2>&1)
  solver=$HOME/src/target/release/examples/trunk_solve
  scorer=$HOME/src/target/release/examples/l0_real
  { rustc --version; sha256sum "$solver" "$scorer"; } >> "$R/build.log"
  { lscpu; free -g; } > "$R/machine.txt" 2>&1
  tables=$HOME/tables
  for table in t2-v1.bin t2-ranks-v1.bin t3-v1-n4096-seed0.bin t3-disjoint-v1-n4096-seed0.bin; do
    ln -f "$HOME/$table" "$tables/$table"
  done
  timed=(/usr/bin/time -v -o)
fi
config=$HOME/icm-6max-checkdown.toml
plain=$W/icm6-model-i300.profile.json
[[ -s $plain ]] || gzip -dc "$HOME/icm6-model-i300.profile.json.gz" > "$plain"
read -ra variants <<< "$VARIANTS"
threads=${THREADS:-$(( $(nproc) / ${#variants[@]} ))}
flags() {
  case $1 in
    model) ;;
    disjoint-hands) echo "--fold-cards true --disjoint-hands true" ;;
    board-cards) echo "--fold-cards true --disjoint-hands true --board-cards true" ;;
    *) echo "unknown variant $1" >&2; return 2 ;;
  esac
}
# run LABEL LOG COMMAND...: the command under /usr/bin/time when it is there, its output written to LOG.
run() {
  local label=$1 log=$2
  shift 2
  if (( ${#timed[@]} )); then "${timed[@]}" "$R/$label.time" "$@" > "$log" 2>&1; else "$@" > "$log" 2>&1; fi
}
# score LABEL OUTPUT PROFILE VARIANT DEALS: l0_real without fitted responses.
score() {
  # shellcheck disable=SC2046
  run "$1" "$R/$2.log" "$scorer" --config "$config" --profile "json:$3" --tables-dir "$tables" --threads "$threads" \
    --deals "$5" --fit-deals 0 --fit-thresholds none $(flags "$4") --output "$R/$2.json"
}
# step VARIANT STEP COMMAND...: runs the command unless its marker is there.
step() {
  local marker=$R/$1.$2.done
  shift 2
  [[ ! -e $marker ]] || return 0
  note "START ${marker##*/}"
  "$@"
  touch "$marker"
  note "END ${marker##*/}"
}
solve() {
  local name=icm6-$1-i300
  # shellcheck disable=SC2046
  run "$1.solve" "$R/$name.log" "$solver" --config "$config" --leaf-model l0 --tables-dir "$tables" \
    --threads "$threads" --solver-k4-samples 256 --solver-k4-min-samples 16 --seed 1 --iterations "$ITERS" \
    --eval-every "$ITERS" --print-every 20 $(flags "$1") --output "$R/$name.json" \
    --output-profile "$W/$name.profile.json"
  gzip -c "$W/$name.profile.json" > "$R/$name.profile.json.gz.tmp"
  mv "$R/$name.profile.json.gz.tmp" "$R/$name.profile.json.gz"
}
solved() {
  local profile=$W/icm6-$1-i300.profile.json
  [[ -s $profile ]] || gzip -dc "$R/icm6-$1-i300.profile.json.gz" > "$profile"
  score "$1.solved" "icm6-$1.model" "$profile" model "$DEALS"
  score "$1.solved-model" "icm6-$1.$1" "$profile" "$1" 1024
}
variant() {
  step "$1" cross score "$1.cross" "icm6-model.$1" "$plain" "$1" "$DEALS"
  step "$1" solve solve "$1"
  step "$1" solved solved "$1"
}
jobs=()
for v in "${variants[@]}"; do
  flags "$v" > /dev/null
  variant "$v" &
  jobs+=($!)
done
for job in "${jobs[@]}"; do wait "$job"; done
tar -czf "$HOME/final.tgz" -C "$HOME" results
note ALL_DONE
