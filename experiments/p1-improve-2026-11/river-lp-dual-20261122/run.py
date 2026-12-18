"""Build, measure, or replay from the repository root. Python 3.12+ (see README)."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tarfile
from time import perf_counter

START = perf_counter()
import experiment as exp

BASELINE = "4d15a79a628056db579bec0f926b005070a9b4da"
EXAMPLE = "p1_river_sequence_lp_1122"
CAP_BYTES = 1 << 30
OLD_FILES = ("solve.py", "river_lp_bridge.rs", "flush.toml", "paired.toml")
JOB = None


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical_source(path):
    return path.read_bytes().replace(b"\r\n", b"\n")


def archive_file(path):
    return subprocess.check_output(["git", "show", f"{BASELINE}:{Path(path).as_posix()}"], cwd=exp.ROOT)


def build(out):
    out.mkdir(parents=True, exist_ok=False)
    archive = out / "source.tar"
    target = out / "source"
    subprocess.run(["git", "archive", "--format=tar", "--output", str(archive), BASELINE], cwd=exp.ROOT, check=True)
    with tarfile.open(archive) as repo:
        repo.extractall(target, filter="data")
    archive.unlink()
    bridge = (exp.PRIOR / "river_lp_bridge.rs").relative_to(exp.ROOT)
    source = target / "crates" / "hu-postflop" / "examples" / f"{EXAMPLE}.rs"
    with source.open("xb") as f:
        f.write((target / bridge).read_bytes())
    command = ["cargo", "build", "--locked", "--release", "-p", "hu-postflop", "--example", EXAMPLE]
    env = os.environ.copy()
    for key in ("CARGO_TARGET_DIR", "CARGO_ENCODED_RUSTFLAGS", "RUSTFLAGS"):
        env.pop(key, None)
    env["CARGO_BUILD_JOBS"] = "1"
    try:
        subprocess.run(command, cwd=target, check=True, env=env, timeout=300)
    finally:
        source.unlink()
    suffix = ".exe" if os.name == "nt" else ""
    print(target / "target" / "release" / "examples" / (EXAMPLE + suffix))


def setup_limits(cpu):
    global JOB
    if sys.platform == "linux":
        import resource
        available = os.sched_getaffinity(0)
        cpu = max(available) if cpu is None else cpu
        exp.prior.check(cpu in available, f"CPU {cpu} not in allowed set {sorted(available)}")
        os.sched_setaffinity(0, {cpu})
        old_hard = resource.getrlimit(resource.RLIMIT_AS)[1]
        cap = CAP_BYTES if old_hard == resource.RLIM_INFINITY else min(old_hard, CAP_BYTES)
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
        return {"cpu_affinity": cpu, "type": "RLIMIT_AS per process", "bytes": cap}
    exp.prior.check(os.name == "nt", "runner caps are implemented for Linux and Windows only")
    import ctypes as c
    from ctypes import wintypes as w

    class Basic(c.Structure):
        _fields_ = [("per_process", c.c_int64), ("per_job", c.c_int64), ("flags", w.DWORD),
                    ("min_ws", c.c_size_t), ("max_ws", c.c_size_t), ("active_process_limit", w.DWORD),
                    ("affinity", c.c_size_t), ("priority_class", w.DWORD), ("scheduling_class", w.DWORD)]

    class Extended(c.Structure):
        _fields_ = [("basic", Basic), ("io", c.c_uint64 * 6), ("process_memory", c.c_size_t),
                    ("job_memory", c.c_size_t), ("peak_process", c.c_size_t), ("peak_job", c.c_size_t)]

    k = c.WinDLL("kernel32", use_last_error=True)
    for name, result, args in (("GetCurrentProcess", w.HANDLE, []),
                               ("GetProcessAffinityMask", w.BOOL, [w.HANDLE, c.POINTER(c.c_size_t), c.POINTER(c.c_size_t)]),
                               ("SetProcessAffinityMask", w.BOOL, [w.HANDLE, c.c_size_t]),
                               ("CreateJobObjectW", w.HANDLE, [c.c_void_p, w.LPCWSTR]),
                               ("SetInformationJobObject", w.BOOL, [w.HANDLE, w.INT, c.c_void_p, w.DWORD]),
                               ("AssignProcessToJobObject", w.BOOL, [w.HANDLE, w.HANDLE])):
        api = getattr(k, name)
        api.restype, api.argtypes = result, args

    def checked(value, api):
        if not value:
            raise OSError(f"{api}: {c.WinError(c.get_last_error())}")
        return value

    handle = k.GetCurrentProcess()
    process_mask, system_mask = c.c_size_t(), c.c_size_t()
    checked(k.GetProcessAffinityMask(handle, c.byref(process_mask), c.byref(system_mask)), "GetProcessAffinityMask")
    available = process_mask.value
    cpu = available.bit_length() - 1 if cpu is None else cpu
    exp.prior.check(cpu >= 0 and (1 << cpu) & available, f"CPU {cpu} not in allowed mask {available:#x}")
    info = Extended()
    info.basic.flags = 0x0200 | 0x2000  # JOB_OBJECT_LIMIT_JOB_MEMORY and KILL_ON_JOB_CLOSE
    info.job_memory = CAP_BYTES
    JOB = checked(k.CreateJobObjectW(None, None), "CreateJobObjectW")
    checked(k.SetInformationJobObject(JOB, 9, c.byref(info), c.sizeof(info)), "SetInformationJobObject")
    checked(k.AssignProcessToJobObject(JOB, handle), "AssignProcessToJobObject")
    checked(k.SetProcessAffinityMask(handle, 1 << cpu), "SetProcessAffinityMask")
    return {"cpu_affinity": cpu, "type": "Windows job committed memory across all members", "bytes": CAP_BYTES}


def schedule(repeats):
    # The second half of a six-pass cycle reverses the Latin square to balance adjacency too.
    count = len(exp.MODES)
    for i in range(repeats):
        base = exp.MODES if i // count % 2 == 0 else exp.MODES[::-1]
        for j, config in enumerate(exp.CASES):
            shift = (i + j) % count
            for rank, mode in enumerate(base[shift:] + base[:shift]):
                yield i, config, mode, rank


def numeric_timed():
    began = perf_counter()
    numeric = exp.prior.numeric()
    return numeric, perf_counter() - began


def one(bridge, config, mode, scratch):
    numeric, imported = numeric_timed()
    game, exported = exp.export(bridge, config)
    stats, timing = exp.trial(mode, bridge, config, scratch, numeric, game)
    return {"stats": stats, "timing": timing, "export": exported, "numeric_import": imported,
            "worker_seconds": perf_counter() - START, "peak_python_working_set_bytes": exp.platform_peak()}


def warm(bridge, scratch, repeats):
    numeric, imported = numeric_timed()
    contexts, setups = {}, {}
    for config in exp.CASES:
        game, secs = exp.export(bridge, str(config))
        contexts[config] = game
        setups[config.stem] = {"game": exp.report_game(game, numeric[0]), "export": secs}
    bad = scratch / "controls"
    bad.mkdir()
    config = exp.CASES[-1]
    adversarial = exp.bad_cases(bridge, config, bad, numeric, contexts[config])

    def run(config, mode, label):
        out = scratch / label
        out.mkdir()
        return exp.trial(mode, bridge, str(config), out, numeric, contexts[config])
    first = exp.CASES[0]
    # Prime each mode once, on the same resident control game, outside measured windows.
    for mode in exp.MODES:
        run(first, mode, f"prime-{mode}")
    rows = []
    for i, config, mode, pos in schedule(repeats):
        stats, timing = run(config, mode, f"warm-{i}-{config.stem}-{mode}")
        rows.append({"repetition": i, "mode": mode, "case": config.stem, "position": pos,
                     "stats": stats, "timing": timing})
    return {"rows": rows, "setups": setups, "failure_controls": adversarial, "numeric_import": imported,
            "peak_python_working_set_bytes": exp.platform_peak(), "numpy": numeric[0].__version__,
            "scipy": numeric[1].__version__}


def worker(timeout, *args):
    began = perf_counter()
    p = subprocess.run([sys.executable, "-B", __file__, *map(str, args)], stdout=subprocess.PIPE,
                       check=True, timeout=timeout)
    wall = perf_counter() - began
    return json.loads(p.stdout), wall


def bench(args):
    for name in OLD_FILES:
        source = exp.PRIOR / name
        exp.prior.check(canonical_source(source) == archive_file(source.relative_to(exp.ROOT)),
                        f"prior dependency differs from BASELINE: {source}")
    exp.prior.check(args.repeats >= 3 and args.repeats % 3 == 0, "use a positive multiple of 3 repeats")
    args.scratch.mkdir(parents=True, exist_ok=False)
    args.evidence.mkdir(parents=True, exist_ok=False)
    bridge = str(args.bridge.resolve())
    limits = setup_limits(args.cpu)
    warm_data, warm_worker_wall = worker(240, "_warm", bridge, args.scratch, args.repeats)
    grouped = {c.stem: {m: {"warm": [], "cold": []} for m in exp.MODES} for c in exp.CASES}
    for row in warm_data.pop("rows"):
        grouped[row["case"]][row["mode"]]["warm"].append(row)
    for i, config, mode, pos in schedule(args.repeats):
        out = args.scratch / f"cold-{i}-{config.stem}-{mode}"
        out.mkdir()
        cold, wall = worker(120, "_one", bridge, config, mode, out)
        cold.update({"repetition": i, "position": pos, "process_wall": wall})
        grouped[config.stem][mode]["cold"].append(cold)
        print(f"cold {i + 1}/{args.repeats} {config.stem}/{mode}: {wall:.3f}s", flush=True)
    for case, modes in grouped.items():
        endpoints = []
        for mode, values in modes.items():
            a = values["warm"][0]["stats"]
            endpoints.append(a["decode_f64"])
            for row in values["warm"] + values["cold"]:
                exp.prior.check(row.pop("stats") == a, f"nondeterminism on {case}/{mode}")
            values["raw_first"] = a
            values["warm_median"] = exp.prior.median_tree([r["timing"] for r in values["warm"]])
            values["cold_median"] = {"process_wall": exp.prior.median_tree([r["process_wall"] for r in values["cold"]]),
                                     "worker_seconds": exp.prior.median_tree([r["worker_seconds"] for r in values["cold"]]),
                                     "numeric_import": exp.prior.median_tree([r["numeric_import"] for r in values["cold"]]),
                                     "export": exp.prior.median_tree([r["export"] for r in values["cold"]]),
                                     "phases": exp.prior.median_tree([r["timing"] for r in values["cold"]])}
        for k in ("ev_p0_bb", "p0_lower_bb", "p0_upper_bb"):
            vals = [e[k] for e in endpoints]
            exp.prior.check(max(vals) - min(vals) <= exp.CERT, f"full-game endpoints disagree: {case}/{k}")
    result = args.evidence / "results.json"
    exp.prior.emit(result, {"repeats_per_boundary": args.repeats, "mode_order": list(exp.MODES),
                            "warm_worker_process_wall": warm_worker_wall, "warm_worker": warm_data, "cases": grouped})
    paths = [exp.PRIOR / name for name in OLD_FILES] + list(exp.CASES[2:]) + [exp.HERE / name for name in
             ("protocol.md", "run.py", "experiment.py")]
    manifest = {"source_revision": BASELINE, "bridge_provenance": "archived baseline build plus archived river_lp_bridge.rs",
                "build_command": f"CARGO_BUILD_JOBS=1 cargo build --locked --release -p hu-postflop --example {EXAMPLE}",
                "source_sha256_after_crlf_to_lf": {p.relative_to(exp.ROOT).as_posix(): sha(canonical_source(p)) for p in paths},
                "baseline_raw_sha256": {p: sha(archive_file(p)) for p in ("Cargo.lock", ".cargo/config.toml")},
                "binary_sha256": exp.prior.digest(Path(bridge)), "command": ["python", "-B", *sys.argv],
                "limits": {"process_memory": limits, "blas_highs_rayon_threads": 1, "max_raw_cells": exp.prior.MAX_CELLS,
                           "max_nodes": 128, "stock_preflight_bytes": 512 << 20, "highs_per_lp_seconds": exp.LP_SECONDS,
                           "stock_or_cold_seconds": 120, "warm_worker_seconds": 240},
                "platform": platform.platform(), "processor": platform.processor(), "python": sys.version,
                "numpy": warm_data["numpy"], "scipy": warm_data["scipy"],
                "rustc": subprocess.check_output(["rustc", "-Vv"], text=True).strip(),
                "cargo": subprocess.check_output(["cargo", "-V"], text=True).strip(),
                "results": {"path": result.name, "sha256_lf": sha(canonical_source(result)), "bytes": result.stat().st_size}}
    path = args.evidence / "manifest.json"
    exp.prior.emit(path, manifest)
    print(f"manifest sha256 (LF) {sha(canonical_source(path))}", flush=True)


def replay(args):
    setup_limits(args.cpu)
    args.scratch.mkdir(parents=True, exist_ok=False)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    for name, digest in manifest["source_sha256_after_crlf_to_lf"].items():
        exp.prior.check(sha(canonical_source(exp.ROOT / name)) == digest, f"source digest mismatch: {name}")
    result_path = args.manifest.with_name(manifest["results"]["path"])
    exp.prior.check(sha(canonical_source(result_path)) == manifest["results"]["sha256_lf"], "result digest mismatch")
    results = json.loads(result_path.read_text(encoding="utf-8"))
    bridge = str(args.bridge.resolve())
    numeric = exp.prior.numeric()
    evidence = {}
    for case in exp.CASES:
        game, _ = exp.export(bridge, str(case))
        summary = exp.report_game(game, numeric[0])
        expected_game = results["warm_worker"]["setups"][case.stem]["game"]
        # All source/fixture bytes are LF-invariant. Equal tree and payoff counts are
        # required cross-platform; raw export hash may differ in the f64 normalizer.
        hash_field = "game_canonical_sha256"
        exp.prior.check({k: v for k, v in summary.items() if k != hash_field} ==
                        {k: v for k, v in expected_game.items() if k != hash_field}, f"game mismatch on {case.stem}")
        for mode in exp.MODES:
            label = f"{case.stem}-{mode}"
            scratch = args.scratch / label
            scratch.mkdir()
            stats, _ = exp.trial(mode, bridge, str(case), scratch, numeric, game)
            before = results["cases"][case.stem][mode]["raw_first"]
            exact = all(stats[k] == before[k] for k in ("injection_sha256", "stock_readback_policy_canonical_sha256"))
            for key in ("p0_lower_bb", "p0_upper_bb", "ev_p0_bb"):
                exp.prior.check(abs(stats["decode_f64"][key] - before["decode_f64"][key]) <= exp.CERT,
                                f"replay endpoint mismatch: {label}/{key}")
            evidence[label] = {"same_policy_digests": exact, "same_export_digest": summary[hash_field] == expected_game[hash_field],
                               "injection_sha256": stats["injection_sha256"], "iterations": stats["stock_iterations"],
                               "stock": stats["stock_f32"], "f64_stock": stats["stock_readback_f64"]}
    if exp.prior.digest(Path(bridge)) == manifest["binary_sha256"] and numeric[1].__version__ == manifest["scipy"]:
        exp.prior.check(all(v["same_policy_digests"] for v in evidence.values()), "same-binary replay changed policies")
    print(json.dumps(evidence, indent=2, allow_nan=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    b = sub.add_parser("build")
    b.add_argument("out", type=Path)
    for mode in ("bench", "replay"):
        p = sub.add_parser(mode)
        p.add_argument("bridge", type=Path)
        p.add_argument("scratch", type=Path)
        p.add_argument("evidence" if mode == "bench" else "manifest", type=Path)
        p.add_argument("--cpu", type=int)
        if mode == "bench":
            p.add_argument("--repeats", type=int, default=3)
    if sys.argv[1:2] == ["_one"]:
        _, _, bridge, config, mode, scratch = sys.argv
        print(json.dumps(one(bridge, config, mode, Path(scratch)), allow_nan=False))
    elif sys.argv[1:2] == ["_warm"]:
        _, _, bridge, scratch, repeats = sys.argv
        print(json.dumps(warm(bridge, Path(scratch), int(repeats)), allow_nan=False))
    else:
        args = parser.parse_args()
        if args.mode == "build":
            build(args.out.resolve())
        elif args.mode == "bench":
            bench(args)
        else:
            replay(args)


if __name__ == "__main__":
    main()
