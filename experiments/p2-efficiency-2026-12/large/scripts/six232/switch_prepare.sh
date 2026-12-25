#!/bin/bash
set -euo pipefail
cd "$HOME"
vol=$1 owner=$2 cutoff=$3 rate=$4
state=/mnt/large
dev=/dev/disk/by-id/nvme-Amazon_Elastic_Block_Store_${vol//-/}
sudo udevadm settle
test -b "$dev" && test "$(sudo blockdev --getsize64 "$dev")" = 51539607552 || exit 2
if ! sudo blkid -p "$dev" >/dev/null 2>&1; then
  test "$5" = fresh
  sudo mkfs.ext4 -q -m 1 -L six-switch "$dev"
fi
sudo mkdir -p "$state"
mountpoint -q "$state" || sudo mount -o noatime "$dev" "$state"
test "$(readlink -f "$(findmnt -no SOURCE "$state")")" = "$(readlink -f "$dev")"
sudo chown ubuntu:ubuntu "$state"
if [ ! -f "$state/owner" ]; then test "$5" = fresh; echo "$owner" > "$state/owner"; fi
test "$(cat "$state/owner")" = "$owner"
exec 9>"$state/worker.lock"; flock -n 9
mv -f upload.json "$state/"
if ! test -f "$state/release.sha256"; then
  tar xzf src.tar.gz
  zstd -dqc data.tar.zst | tar xf -
  sha256sum -c payload.sha256
  cp -a cache input.toml switch_guest.py trace_batch.py priority.txt "$state/"
  (cd "$state"; python3 -u switch_guest.py restore) &
  restore=$!
  sudo env DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=3 install -y -qq build-essential pkg-config
  curl --fail --silent --show-error --proto '=https' --tlsv1.2 https://sh.rustup.rs -o installer.sh
  sh installer.sh -y --profile minimal --default-toolchain 1.97.0 --no-modify-path
  export PATH="$HOME/.cargo/bin:$PATH"
  RUSTFLAGS='-C target-cpu=native' cargo build --locked --release --manifest-path engine/Cargo.toml -p cli --bin solvers
  install -m755 engine/target/release/solvers "$state/solvers"
  wait "$restore"
  (cd "$state"; sha256sum solvers switch_guest.py input.toml trace_batch.py priority.txt > release.tmp; mv release.tmp release.sha256; sync)
fi
cd "$state"
sha256sum -c release.sha256
export SOLVERS_CACHE_DIR="$state/cache"
./solvers validate input.toml --resources --format json --show-effective > admission.json
python3 -c 'import json; d=json.load(open("admission.json")); r=d["resources"]; assert d["table"]["players"]==6 and d["start"]["pot"]==3 and r["nodes"]==5719 and r["withinLimit"]'
exec python3 -u switch_guest.py run "$cutoff" "$rate" >> worker.log 2>&1
