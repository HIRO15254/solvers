#!/bin/bash
set -euo pipefail
cd "$HOME"
vol=$1
owner=$2
mode=$3
cutoff=$4
state=/mnt/large
dev=/dev/disk/by-id/nvme-Amazon_Elastic_Block_Store_${vol//-/}
sudo udevadm settle
test -b "$dev"
test "$(sudo blockdev --getsize64 "$dev")" = 51539607552
if [ "$mode" = retry ] && ! sudo blkid -p "$dev" >/dev/null 2>&1; then mode=fresh; fi
if [ "$mode" = fresh ]; then
  test -z "$(sudo blkid -p -s TYPE -o value "$dev" || true)"
  sudo mkfs.ext4 -q -m 1 -L six-large "$dev"
fi
sudo mkdir -p "$state"
sudo mount -o noatime "$dev" "$state"
mountpoint -q "$state"
if [ "$mode" = retry ] && [ ! -f "$state/release.sha256" ]; then
  test ! -f "$state/owner" || test "$(cat "$state/owner")" = "$owner"
  test ! -e "$state/active"
  mode=fresh
fi
if [ "$mode" = fresh ]; then
  sudo chown ubuntu:ubuntu "$state"
  echo "$owner" > "$state/owner"
  mv input.toml worker.py trace_batch.py "$state/"
  mkdir -p "$state/cache"
  cp -a cache/. "$state/cache/"
  (cd "$state" && sha256sum -c "$HOME/payload.sha256")
  install -m 755 solvers "$state/solvers"
  (cd "$state" && sha256sum solvers worker.py input.toml trace_batch.py > release.sha256 && sync)
else
  test "$(cat "$state/owner")" = "$owner"
  (cd "$state" && sha256sum -c release.sha256)
fi
mv "$HOME/upload.json" "$state/upload.json"
cd "$state"
export SOLVERS_CACHE_DIR="$state/cache"
export SIX_MONITOR="$state/monitor" SIX_CKPT_EVERY=250
mkdir -p "$SIX_MONITOR"
./solvers validate input.toml --resources --format json --show-effective > admission.json
python3 - <<'PY'
import json
r=json.load(open('admission.json'))
a=r['resources']
print('MEMORY',a,flush=True)
assert r['table']['players']==6 and r['start']['pot']==3 and a['nodes']==5719 and a['withinLimit']
PY
# An instance reboot must never leave two solvers using the same run.
exec flock -n worker.lock python3 -u worker.py "$cutoff" >> worker.log 2>&1
