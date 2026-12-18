#!/usr/bin/env bash
# aws_run.sh extras: product *.toml, the 128-bucket EHS2 table, optional T2/T3 tables,
# and diag-NAME.tgz for each config. Use a unique S3 prefix for each compatible run.
set -Eeuo pipefail
R=$HOME/results
mkdir -p "$R" "$HOME/src" "$HOME/work" "$HOME/cache/ehs2" "$HOME/cache/p2-trunk"
sync_pid=
stop_sync() {
  if [[ -n $sync_pid ]]; then
    kill "$sync_pid" 2>/dev/null || true
    wait "$sync_pid" 2>/dev/null || true
    sync_pid=
  fi
}
fail() { local rc=$?; trap - ERR; stop_sync; echo "$(date -u +%FT%TZ) JOB_FAILED exit=$rc line=${1:-?}" >> "$R/progress.txt"; exit "$rc"; }
trap 'fail $LINENO' ERR
if [[ -f $HOME/resume.tgz ]]; then
  tar -xzf "$HOME/resume.tgz" -C "$HOME"
  sed -i -E 's/(^|[[:space:]])(ALL_DONE|JOB_FAILED)([[:space:]]|$)/\1previous-\2\3/g' "$R/progress.txt" 2>/dev/null || true
fi
echo "$(date -u +%FT%TZ) JOB_START" >> "$R/progress.txt"
sudo apt-get update -qq > "$R/setup.log" 2>&1
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq build-essential pkg-config time >> "$R/setup.log" 2>&1
if [[ ! -f $HOME/.cargo/env ]]; then
  curl -sSf https://sh.rustup.rs | sh -s -- -y --default-toolchain 1.97.0 --profile minimal >> "$R/setup.log" 2>&1
fi
source "$HOME/.cargo/env"
tar -xf "$HOME/src.tar" -C "$HOME/src"
cd "$HOME/src"
cargo build --release -p cli --bin solvers > "$R/build.log" 2>&1
cargo build --release -p mw-preflop --example trunk_export --example l1_leaf_diag >> "$R/build.log" 2>&1
solver=$HOME/src/target/release/solvers
exporter=$HOME/src/target/release/examples/trunk_export
diag=$HOME/src/target/release/examples/l1_leaf_diag
rustc --version >> "$R/build.log"
sha256sum "$solver" "$exporter" "$diag" >> "$R/build.log"
cp "$HOME/v2-f128-t128-r128.postcard" "$HOME/cache/ehs2/v2-f128-t128-r128.postcard"
for table in t2-v1.bin t3-v1-n4096-seed0.bin; do
  if [[ -f $HOME/$table ]]; then cp "$HOME/$table" "$HOME/cache/p2-trunk/$table"; fi
done
shopt -s nullglob
trees=("$HOME"/*.toml)
(( ${#trees[@]} > 0 )) || { echo 'No uploaded *.toml configs' >&2; false; }
for config in "${trees[@]}"; do
  name=${config##*/}; name=${name%.toml}
  out=$R/$name; work=$HOME/work/$name; input=$work/input
  mkdir -p "$out" "$work" "$input" "$out/export" "$work/export"
  if [[ -n ${CKPT_S3:-} ]]; then
    if ! aws s3 cp "$CKPT_S3/work/$name/" "$work/" --recursive --region us-east-2 --exclude '*.tmp' >> "$out/work-sync.log" 2>&1; then
      echo "$(date -u +%FT%TZ) work restore failed or prefix empty" >> "$out/work-sync.log"
    fi
  fi
  tar -xzf "$HOME/diag-$name.tgz" -C "$input"
  run=$work/run
  sync_work() {
    local part=$1
    [[ -d $work/$part ]] || return 0
    if ! flock "$work/sync.lock" aws s3 sync "$work/$part/" "$CKPT_S3/work/$name/$part/" \
        --region us-east-2 --exclude '*.tmp' --exclude 'run.lock' >> "$out/work-sync.log" 2>&1; then
      echo "$(date -u +%FT%TZ) work sync failed: $part" >> "$out/work-sync.log"
    fi
  }
  # A completed solve needs either its checkpoint or all exports for diagnosis.
  if [[ -f $out/solve.done && ! -s $run/checkpoint.mwckpt && ! ( -s $work/export/postflop.bin && -s $out/export/profile.json && -s $out/pass1.profile.json ) ]]; then
    rm -f "$out/solve.done"
  fi
  if [[ -n ${CKPT_S3:-} ]]; then
    (
      trap - ERR
      while sleep "${CKPT_SYNC_SECONDS:-300}"; do sync_work run; done
    ) &
    sync_pid=$!
  fi
  if [[ ! -f $out/solve.done ]]; then
    k=1
    while [[ -e $out/solve-$k.log || -e $out/solve-$k.time ]]; do ((k+=1)); done
    if [[ -f $run/checkpoint.mwckpt ]]; then
      cmd=("$solver" --cache-dir "$HOME/cache" resume "$run")
    else
      # solve refuses a populated directory. Preserve the interrupted pre-checkpoint
      # run outside results, and do not move it while another process holds its lock.
      if [[ -d $run ]]; then
        exec {lock_fd}>"$run/run.lock"
        flock -n "$lock_fd" || { echo "run is locked: $run" >&2; false; }
        old=$(mktemp -d "$work/pre-checkpoint.XXXXXXXX")
        mv "$run" "$old/run"
        flock -u "$lock_fd"
        exec {lock_fd}>&-
      fi
      cmd=("$solver" --cache-dir "$HOME/cache" solve "$config" --out "$run")
    fi
    echo "$(date -u +%FT%TZ) START $name solve-$k" >> "$R/progress.txt"
    /usr/bin/time -v -o "$out/solve-$k.time" "${cmd[@]}" > "$out/solve-$k.log" 2>&1
    echo done > "$out/solve.done.tmp"
    mv "$out/solve.done.tmp" "$out/solve.done"
    echo "$(date -u +%FT%TZ) END $name solve-$k" >> "$R/progress.txt"
  fi
  if [[ -n ${CKPT_S3:-} ]]; then sync_work run; fi
  for file in run.json manifest.json run.toml pass1.profile.json events.jsonl progress.jsonl solution.mwsol; do
    if [[ -f $run/$file ]]; then cp "$run/$file" "$out/$file"; fi
  done
  if [[ ! -s $work/export/postflop.bin || ! -s $out/export/profile.json ]]; then
    "$exporter" --run "$run" --cache-dir "$HOME/cache" --postflop "$work/export/postflop.bin.tmp" --profile "$work/export/profile.json.tmp" > "$out/export.log" 2>&1
    mv "$work/export/postflop.bin.tmp" "$work/export/postflop.bin"
    mv "$work/export/profile.json.tmp" "$work/export/profile.json"
    cp "$work/export/profile.json" "$out/export/profile.json"
  fi
  if [[ -n ${CKPT_S3:-} ]]; then
    sync_work run
    sync_work export
    stop_sync
  fi
  while read -r band index extra || [[ -n ${band:-} ]]; do
    [[ -n $band ]] || continue
    [[ $band =~ ^[a-zA-Z0-9_-]+$ && $index =~ ^[1-9][0-9]*$ && -z ${extra:-} ]] || { echo "Invalid diag row: $band $index ${extra:-}" >&2; false; }
    linefile=; flopfile=
    while read -r b l f; do
      if [[ $b == "$band" ]]; then linefile=$l; flopfile=$f; break; fi
    done < "$input/bands.txt"
    [[ -n $linefile && $linefile != */* && -n $flopfile && $flopfile != */* ]] || { echo "Missing or invalid band: $band" >&2; false; }
    IFS=';' read -r -a lines < "$input/$linefile"
    line=${lines[index-1]:-}
    [[ -n $line && -f $input/$flopfile ]] || { echo "Missing line or flops: $band $index" >&2; false; }
    dir=$out/diag/$band/own-prod; mkdir -p "$dir"
    target=$dir/diag$index.txt
    [[ -s $target ]] && continue
    echo "$(date -u +%FT%TZ) START $name diag $band $index" >> "$R/progress.txt"
    /usr/bin/time -v -o "$dir/diag$index.time" "$diag" --config "$config" \
      --ehs2-cache "$HOME/cache/ehs2/v2-f128-t128-r128.postcard" \
      --l1-cards "recommended:$HOME/cache/ehs2/v2-f128-t128-r128.postcard" \
      --l1-leaf-flop-groups "own:$out/pass1.profile.json" --tables-dir "$HOME/cache/p2-trunk" \
      --profile "$out/export/profile.json" --postflop "$work/export/postflop.bin" \
      --line "$line" --boards 2048 --flops "$input/$flopfile" --rivers 4 > "$target.tmp" 2> "$dir/diag$index.log"
    mv "$target.tmp" "$target"
    echo "$(date -u +%FT%TZ) END $name diag $band $index" >> "$R/progress.txt"
  done < "$input/diag-lines.txt"
done
tar -czf "$HOME/final.tgz" --exclude='*.mwckpt' --exclude='*.state*' --exclude='*/export/postflop.bin' -C "$HOME" results
echo "$(date -u +%FT%TZ) ALL_DONE" >> "$R/progress.txt"
