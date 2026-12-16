"""Solve generated P1 tasks locally or on a VM.

python p1_run.py INPUT_DIR OUTPUT_DIR --solvers PATH [--threads N] [--jobs N] [--memory-budget-gib GIB]
INPUT_DIR contains tasks.tsv, configs/NAME.toml, profile.json and flop files.
Results are OUTPUT_DIR/NAME/FLOP.json, compatible with the legacy class reader.
A matching input fingerprint is required before a flop can be skipped. The binary hash is recorded
but does not invalidate: a reclaimed VM rebuilds with target-cpu=native, so its bytes depend on the CPU.
Concurrent solves are admitted only while their `solvers validate --resources` estimates fit the
memory budget (default 85% of MemTotal on Linux); a solve larger than the whole budget runs alone.
"""
import argparse
import concurrent.futures
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
import tomllib

RANKS = "AKQJT98765432"
SEATS = {2: ("BTN", "BB"), 3: ("BTN", "SB", "BB"),
         4: ("BTN", "SB", "BB", "CO"), 5: ("BTN", "SB", "BB", "HJ", "CO"),
         6: ("BTN", "SB", "BB", "UTG", "HJ", "CO"),
         7: ("BTN", "SB", "BB", "UTG", "LJ", "HJ", "CO"),
         8: ("BTN", "SB", "BB", "UTG", "UTG1", "LJ", "HJ", "CO"),
         9: ("BTN", "SB", "BB", "UTG", "UTG1", "UTG2", "LJ", "HJ", "CO")}
LOCK = threading.Lock()
# The admission estimate excludes allocator slack and the exports after the solve.
MEMORY_MARGIN = 1.15
MEMORY_SLACK_BYTES = 512 << 20


class MemoryBudget:
    """Admit solves while their estimated peaks fit; one larger than the whole budget runs alone."""

    def __init__(self, total):
        self.total, self.used, self.condition = total, 0, threading.Condition()

    def acquire(self, amount):
        amount = min(amount, self.total)
        with self.condition:
            self.condition.wait_for(lambda: self.used + amount <= self.total)
            self.used += amount
        return amount

    def release(self, amount):
        with self.condition:
            self.used -= amount
            self.condition.notify_all()


def default_budget():
    try:
        for row in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
            name, value = row.split(":", 1)
            if name == "MemTotal":
                return int(int(value.split()[0]) * 1024 * 0.85)
    except OSError:
        pass
    return None


def class_values(rows):
    result = {}
    for side in ("oop", "ip"):
        own = [r for r in rows if r["seat"] == side]
        opp = [r for r in rows if r["seat"] != side]
        total, cards, pairs = 0.0, {}, {}
        for row in opp:
            weight = float(row["weight"])
            a, b = row["combo"][:2], row["combo"][2:]
            total += weight
            for card in (a, b):
                cards[card] = cards.get(card, 0.0) + weight
            pair = frozenset((a, b))
            pairs[pair] = pairs.get(pair, 0.0) + weight
        values = {}
        num = den = 0.0
        for row in own:
            a, b = row["combo"][:2], row["combo"][2:]
            compatible = total - cards.get(a, 0) - cards.get(b, 0) + pairs.get(frozenset((a, b)), 0)
            own_weight = float(row["weight"])
            weight = own_weight * compatible
            if weight <= 0:
                continue
            hi, lo = sorted((a[0], b[0]), key=RANKS.index)
            cls = hi + lo + ("" if hi == lo else "s" if a[1] == b[1] else "o")
            n, d, m, o = values.get(cls, (0., 0., 0., 0.))
            ev = float(row["ev"])
            values[cls] = (n + weight * ev, d + weight, m + compatible, o + own_weight)
            num += weight * ev
            den += weight
        if not den:
            raise ValueError(f"empty P1 support for {side}")
        result[side] = {"classes": {c: [n / d, m, o] for c, (n, d, m, o) in sorted(values.items())},
                        "mean": num / den}
    return result


def seat_metadata(config, nodes, line):
    labels = line.split("/")
    positions = SEATS[config["table"]["players"]]
    table = config["table"]
    scale = table.get("bb_chips", 1000)
    def amount(value):
        if isinstance(value, str):
            if value.endswith("c"):
                return float(value[:-1]) / scale
            if value.endswith("bb"):
                return float(value[:-2])
        return float(value)
    # Contributions are metadata: P1 exports already use the actual baseline.
    ante = amount(table.get("ante", 0))
    invested = [ante for _ in positions]
    bb_seat = positions.index("BB")
    sb_seat = positions.index("SB") if "SB" in positions else 0
    invested[bb_seat] += 1 + amount(table.get("bb_ante", 0))
    invested[sb_seat] += amount(table.get("sb", 0.5))
    wagers = [0.0] * len(positions)
    wagers[bb_seat] = 1
    wagers[sb_seat] = amount(table.get("sb", 0.5))
    for i, value in enumerate(table.get("straddles", [])):
        seat = (bb_seat + 1 + i) % len(positions)
        wagers[seat] = amount(value)
        invested[seat] += wagers[seat]
    folded = set()
    raiser = None
    for i, label in enumerate(labels):
        seat = nodes[tuple(labels[:i])]["actor"]
        if label == "fold":
            folded.add(seat)
        elif label.startswith("raise-to:"):
            value = int(label.split(":")[1]) / scale
            invested[seat] += value - wagers[seat]
            wagers[seat] = value
            raiser = seat
        elif label.startswith("call:"):
            value = int(label.split(":")[1]) / scale
            invested[seat] += value
            wagers[seat] += value
    active = [seat for seat in range(len(positions)) if seat not in folded]
    if len(active) != 2:
        raise ValueError("line must end with two active seats")
    order = sorted(active, key=lambda seat: (seat - 1) % len(positions))
    if raiser is None:
        raiser = order[0]
    if raiser not in active:
        raise ValueError("last raiser is not active")
    caller = next(seat for seat in active if seat != raiser)
    out = {}
    for role, seat in (("caller", caller), ("raiser", raiser)):
        side = "oop" if seat == order[0] else "ip"
        out[str(seat)] = {"position": positions[seat], "role": role,
                          "contribution": invested[seat], "side": side}
    return out


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--solvers", type=Path, required=True)
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--memory-budget-gib", type=float,
                    help="admission budget for concurrent solves; default 85%% of MemTotal, 0 disables")
    args = ap.parse_args()
    if args.threads < 1 or args.jobs < 1:
        ap.error("--threads and --jobs must be positive")
    if args.memory_budget_gib is None:
        total = default_budget()
    else:
        total = int(args.memory_budget_gib * (1 << 30)) if args.memory_budget_gib > 0 else None
    budget = MemoryBudget(total) if total else None
    source = args.input.resolve()
    out = args.output.resolve()
    exe = args.solvers.resolve()
    out.mkdir(parents=True, exist_ok=True)
    profile = source / "profile.json"
    nodes = {tuple(n["path"]): n for n in json.loads(profile.read_text(encoding="utf-8"))["nodes"]}
    binary_hash, profile_hash = sha(exe), sha(profile)
    with (source / "tasks.tsv").open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        if reader.fieldnames != ["NAME", "MENU", "MAXTIME", "FLOPSFILE", "LINE"]:
            raise ValueError("invalid tasks.tsv header")
        tasks = list(reader)
    if not tasks or len({t["NAME"] for t in tasks}) != len(tasks):
        raise ValueError("empty manifest or duplicate task name")
    work = []
    for task in tasks:
        name = task["NAME"]
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            raise ValueError(f"invalid task name {name!r}")
        config_path = source / "configs" / (name + ".toml")
        text = config_path.read_text(encoding="utf-8")
        config = tomllib.loads(text)
        metadata = seat_metadata(config, nodes, task["LINE"])
        flops_path = (source / task["FLOPSFILE"]).resolve()
        if not flops_path.is_relative_to(source):
            raise ValueError("flop file must be inside input directory")
        flops = [" ".join(row.split()[:3]) for row in flops_path.read_text(encoding="utf-8").splitlines() if row.strip()]
        if not flops or len(set(flops)) != len(flops):
            raise ValueError(f"empty or duplicate flops in {flops_path}")
        for flop in flops:
            if not re.fullmatch(r"[2-9TJQKA][cdhs] [2-9TJQKA][cdhs] [2-9TJQKA][cdhs]", flop):
                raise ValueError(f"invalid flop {flop!r}")
            fingerprint = hashlib.sha256(json.dumps([3, task, flop, text, profile_hash, args.threads], sort_keys=True).encode()).hexdigest()
            work.append((task, text, config, metadata, flop, fingerprint))

    def run(item):
        task, text, config, metadata, flop, fingerprint = item
        name = task["NAME"]
        directory = out / name
        directory.mkdir(exist_ok=True)
        key = flop.replace(" ", "")
        final = directory / (key + ".json")
        if final.exists():
            try:
                if json.loads(final.read_text(encoding="utf-8")).get("fingerprint") == fingerprint:
                    return f"SKIP {name} {flop}"
            except (ValueError, OSError):
                pass
        final.unlink(missing_ok=True)
        scratch = Path(os.environ.get("P1_WORK_DIR", str(out / ".work"))) / name / key
        scratch.parent.mkdir(parents=True, exist_ok=True)
        if scratch.exists():
            shutil.rmtree(scratch)
        scratch.mkdir()
        logpath = directory / (key + ".log")
        failed = directory / (key + ".failed")
        failed.unlink(missing_ok=True)
        try:
            updated, count = re.subn(r'(?m)^board\s*=\s*"Ks 7h 2d"\s*$', f'board = "{flop}"', text)
            if count != 1:
                raise ValueError("config must contain the generated placeholder board")
            updated = updated.replace("[run]\n", "[run]\nfinal_checkpoint = false\n", 1)
            updated += '\n[output]\nsolution_streets = "no-rivers"\n'
            config_file = scratch / "run.toml"
            config_file.write_text(updated, encoding="utf-8", newline="\n")
            run_dir = scratch / "run"
            reserved = 0
            if budget:
                report = subprocess.run([str(exe), "validate", str(config_file), "--resources", "--format", "json"],
                                        capture_output=True, text=True, check=True)
                estimate = json.loads(report.stdout)["resources"]["memoryEstimateBytes"]
                reserved = budget.acquire(int(estimate * MEMORY_MARGIN) + MEMORY_SLACK_BYTES)
            try:
                started = time.monotonic()
                with logpath.open("w", encoding="utf-8") as log:
                    def command(*argv):
                        subprocess.run([str(exe), *map(str, argv)], stdout=log, stderr=subprocess.STDOUT, check=True)
                    command("solve", config_file, "--out", run_dir, "--threads", args.threads)
                    command("export", run_dir / "solution.sol", "ev", "--node", "root", "--format", "csv", "--output", scratch / "ev.csv")
                    command("export", run_dir / "solution.sol", "summary", "--format", "csv", "--output", scratch / "summary.csv")
            finally:
                if budget:
                    budget.release(reserved)
            with (scratch / "ev.csv").open(encoding="utf-8", newline="") as f:
                sides = class_values(list(csv.DictReader(f)))
            with (scratch / "summary.csv").open(encoding="utf-8", newline="") as f:
                summary = next(csv.DictReader(f))
            summary = {"iterations": int(summary["iterations"]),
                       **{key: float(summary[key]) for key in ("ev_oop", "ev_ip", "nash_conv", "wall_secs")}}
            duration = task["MAXTIME"]
            cap_seconds = float(duration[:-1]) * {"s": 1, "m": 60, "h": 3600}[duration[-1]]
            seats = {}
            for seat, meta in metadata.items():
                side = meta["side"]
                if abs(sides[side]["mean"] - float(summary["ev_" + side])) > 0.02:
                    raise ValueError(f"root mean does not match summary for {side}")
                seats[seat] = {**meta, **sides[side]}
            result = {"format": "p2-bench-p1-classes", "version": 1, "name": name,
                      "menu": task["MENU"], "line": task["LINE"], "flop": flop,
                      "max_time": task["MAXTIME"], "target": config["solver"]["stop"]["target"],
                      "summary": summary, "cap_hit": summary["wall_secs"] >= cap_seconds - 1,
                      "step_seconds": time.monotonic() - started,
                      "fingerprint": fingerprint, "binary": binary_hash, "seats": seats}
            partial = final.with_suffix(".json.tmp")
            partial.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n")
            partial.replace(final)
            shutil.rmtree(scratch)
            return f"DONE {name} {flop}"
        except Exception as exc:
            failed.write_text(f"{type(exc).__name__}: {exc}\n", encoding="utf-8")
            raise RuntimeError(f"{name} {flop}: {exc}") from exc

    failures = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = {pool.submit(run, item): item for item in work}
        for future in concurrent.futures.as_completed(futures):
            try:
                message = future.result()
            except Exception as exc:
                message = f"FAILED {exc}"
                failures.append(message)
            with LOCK:
                print(message, flush=True)
    if failures:
        raise SystemExit(f"{len(failures)} flop(s) failed; see .failed and .log files")


if __name__ == "__main__":
    main()
