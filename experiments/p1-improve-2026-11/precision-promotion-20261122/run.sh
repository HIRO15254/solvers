#!/bin/sh
# From the repository root; a new OUT preserves an immutable base and run provenance.
set -eu
root=$(pwd)
dir=$root/experiments/p1-improve-2026-11/precision-promotion-20261122
revision=ae15da1613fb7c99191861bad8ae573e9a00cfd7
example=p1_precision_promotion_1122
command=${1:?build OUT or sweep OUT THREADS MEMORY_MIB CASE [REPEATS [CAP]]}
out=${2:?new output directory for build, existing output directory for sweep}
base=$out/base
bin=$base/target/release/examples/$example

case "$command" in
build)
    [ ! -e "$base" ]
    mkdir -p "$base"
    git archive "$revision" > "$out/base.tar"
    tar -xf "$out/base.tar" -C "$base"
    rm "$out/base.tar"
    dst=$base/crates/hu-postflop/examples/$example.rs
    [ ! -e "$dst" ]
    cp "$dir/promotion_probe.rs" "$dst"
    trap 'rm -f "$dst"' EXIT
    # Cargo configuration discovery follows cwd, not --manifest-path.
    (cd "$base"; unset CARGO_TARGET_DIR CARGO_BUILD_TARGET; CARGO_BUILD_JOBS=2 cargo build --locked --release -p hu-postflop --example "$example")
    [ -x "$bin" ] || bin=$bin.exe
    sha256sum "$bin" "$dir/promotion_probe.rs" "$base/Cargo.lock" "$base/.cargo/config.toml" > "$out/build.sha256"
    { printf 'revision=%s\nRUSTFLAGS=%s\n' "$revision" "${RUSTFLAGS-}"; rustc -Vv; cargo -V; uname -a; } > "$out/build.environment"
    ;;
sweep)
    threads=${3:?threads}
    memory=${4:?limit in MiB}
    case_name=${5:?river, turn, flop, or one of the larger flop cases}
    repeats=${6:-1}
    campaign=$base/experiments/p1-improve-2026-11
    case "$case_name" in
        river) config=$campaign/instant-update-trees-20261110/configs/river_srp.toml; cap=${7:-6000} ;;
        turn) config=$campaign/configs/turn_srp.toml; cap=${7:-4500} ;;
        flop) config=$base/examples/hu-postflop/flop_4bp.toml; cap=${7:-1600} ;;
        flop-srp) config=$base/examples/hu-postflop/flop_srp.toml; cap=${7:-2500} ;;
        flop-3bp) config=$base/examples/hu-postflop/flop_3bp.toml; cap=${7:-2500} ;;
        *) printf 'unknown case: %s\n' "$case_name" >&2; exit 2 ;;
    esac
    [ -x "$bin" ] || bin=$bin.exe
    [ -x "$bin" ]
    i=1
    while [ "$i" -le "$repeats" ]; do
        case $(((i + threads / 16 - 1) % 3)) in
            0) modes='f32 mixed promotion' ;;
            1) modes='promotion f32 mixed' ;;
            2) modes='mixed promotion f32' ;;
        esac
        for mode in $modes; do
            dest=$out/$case_name-t$threads-r$i-$mode.json
            printf 'running %s/%s (%s threads, cap %s)\n' "$case_name" "$mode" "$threads" "$cap" >&2
            (set -C; "$bin" "$config" "$mode" "$threads" "$cap" "$memory" > "$dest")
            printf 'finished %s\n' "$dest" >&2
        done
        i=$((i + 1))
    done
    ;;
*) printf 'unknown command: %s\n' "$command" >&2; exit 2 ;;
esac
