#!/usr/bin/env bash
# Read a stratified sample into tmpfs. Never write into the source directory.
# Pass a private scratch directory on the device used for checkpoint writes.
set -euo pipefail
umask 077
export LC_ALL=C
[[ $# == 2 && -f $1 && -d $2 ]] || exit 2
source=$1
size=$(stat -c %s "$source")
blocks=$((size / 1048576))
(( blocks >= 64 )) || exit 2
work=$(mktemp -d /dev/shm/roundtrip.XXXXXXXX)
trap 'rm -f "$work/input" "$work/time"; rmdir "$work"' EXIT
disk=$(mktemp -d "$2/write-test.XXXXXXXX")
trap 'rm -f "$disk/out" "$work/input" "$work/time"; rmdir "$work" "$disk"' EXIT
# One open descriptor avoids combining old and new files across atomic saves.
exec 3<"$source"
[[ $(stat -Lc %s /proc/self/fd/3) == "$size" ]]
for part in {0..7}; do
    pos=$(((2 * part + 1) * blocks / 16 - 4))
    dd if=/proc/self/fd/3 bs=1M count=8 skip="$pos" iflag=fullblock status=none >> "$work/input"
done
exec 3<&-
[[ $(stat -c %s "$work/input") == 67108864 ]]
printf 'source %s %s\n' "$size" "$(sha256sum "$work/input" | cut -d' ' -f1)"
for mode in raw fast level1 level1 fast raw; do
    /usr/bin/time -o "$work/time" -f '%e %U %S' bash -euo pipefail -c '
        case "$1" in
            raw) cat "$2" ;;
            fast) zstd -q -T2 --fast=3 -c < "$2" ;;
            level1) zstd -q -T2 -1 -c < "$2" ;;
        esac > "$3"
        sync -d "$3"
    ' _ "$mode" "$work/input" "$disk/out"
    if [[ $mode == raw ]]; then
        cmp "$work/input" "$disk/out"
    else
        zstd -q -dc "$disk/out" | cmp - "$work/input"
    fi
    printf 'verified %s %s %s\n' "$mode" "$(stat -c %s "$disk/out")" "$(cat "$work/time")"
    rm "$disk/out"
done
