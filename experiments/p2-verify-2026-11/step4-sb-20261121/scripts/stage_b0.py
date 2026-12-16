#!/usr/bin/env python3
"""Build the input bundles of step "B0": the recorded one-size P1 answers solved again at a tighter target.

usage: python stage_b0.py LINES.tsv OUT_DIR --condition K1=INPUT_DIR [--condition K3=...] [--recorded K1=DIR ...]
           [--target 0.1%pot] [--prize-divisor 3] [--cap 50m] [--storage i16-f32avg]
           [--check LINE_ID --check-condition K1 [--check-flops 1] [--check-storage STORAGE]] [--recorded-threads 4]

LINES.tsv (tab separated, header required, '#' lines ignored): cond, line, band, index, flops [, bundle] [, note]
  cond   condition name (K1, K3, K6, ...); one bundle per condition is written to OUT_DIR/COND/
  bundle optional bundle name (default: cond); lets one condition be split into several bundles (for example a
         cheap bundle and a deep one with other jobs x threads); all lines of a bundle share the condition
  line   line id (L06); the task of the recorded tasks.tsv whose NAME starts with LINE-
  band   band of the line (srp, 3bet, 4bet, ...); index   one-based position of the line in INPUT_DIR/lines-BAND.txt
         (';' separated); it is verified against the line string of the task
  flops  number of flops of the line: the first N rows of INPUT_DIR/flops-BAND.txt (must also be the flops of the
         recorded answer when --recorded is given)

INPUT_DIR is the recorded input of the condition (tasks.tsv, configs/, profile.json, flops-BAND.txt, lines-BAND.txt).
The bundle copies the recorded task rows and configs and changes ONLY
  * solver.stop.target: --target, except for a recorded target in %prizes (tournament units), which becomes
    the recorded value / --prize-divisor (a third),
  * run.max_time and the MAXTIME column of tasks.tsv: --cap,
  * solver.storage: --storage (written like Stage C did: a [solver] section in front of [solver.stop]).
Ranges, tree, bet sizes, rake, table, economics, profile.json and the flop order are untouched; for every line a
proof is printed: the new config with the three changes undone equals the recorded config byte for byte, and the
parsed sections of both files are equal apart from the changed keys. With --recorded the fingerprint of the
recorded answer is recomputed from the copied recorded files (p1_run.py's formula, --recorded-threads threads)
and compared with the one stored in the answer, which proves that the copied files are the inputs of that answer.

--check LINE_ID --check-condition COND adds the bundle `check`: that line of that condition, its first
--check-flops flops, with the recorded target and cap (nothing but the storage changed), so that its answer
can be compared with the recorded one by b0_check.py. The line must be in the table.

Nothing is solved or uploaded here. Also printed per line: nodes and the i16-f32avg memory estimate of the
recorded logs (GiB, median / largest) for planning jobs x threads.
"""
import argparse
import csv
import difflib
import hashlib
import json
import re
import shutil
import statistics
import sys
import tomllib
from pathlib import Path

TARGET = re.compile(r'(?m)^target = "([^"\n]+)"$')
MAXTIME = re.compile(r'(?m)^max_time = "([^"\n]+)"$')
NODES = re.compile(r"tree: nodes=(\d+)")
MEM = re.compile(r"memory estimate: .*? / ([\d.]+) MiB \(i16-f32avg\)")
STORAGE_LINE = re.compile(r'(?m)^storage = "([^"\n]+)"$')
FLOP = re.compile(r"[2-9TJQKA][cdhs] [2-9TJQKA][cdhs] [2-9TJQKA][cdhs]")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_text(path):
    """Exact text of a file (no newline translation), as the remote machine reads it."""
    return path.read_bytes().decode("utf-8")


def new_target(old, target, divisor):
    if old.endswith("%prizes"):
        value = float(old[:-len("%prizes")]) / divisor
        return f"{value:.6f}".rstrip("0").rstrip(".") + "%prizes"
    return target


def rewrite(text, target, cap, storage):
    """Apply the three changes to a recorded config text. Returns (new text, old target, old cap, old storage)."""
    if len(TARGET.findall(text)) != 1 or len(MAXTIME.findall(text)) != 1 or text.count("[solver.stop]\n") != 1:
        raise SystemExit("unexpected recorded config: need exactly one [solver.stop] target and one max_time")
    old_target = TARGET.search(text).group(1)
    old_cap = MAXTIME.search(text).group(1)
    if re.search(r"(?m)^\[solver\]\s*$", text) or "storage" in tomllib.loads(text).get("solver", {}):
        raise SystemExit("the recorded config already has a [solver] section; extend rewrite() before using it")
    out = TARGET.sub(lambda m: f'target = "{target}"', text, count=1)
    out = MAXTIME.sub(lambda m: f'max_time = "{cap}"', out, count=1)
    out = out.replace("[solver.stop]\n", f'[solver]\nstorage = "{storage}"\n\n[solver.stop]\n', 1)
    return out, old_target, old_cap


def undo(text, old_target, old_cap, storage):
    """Invert rewrite(): must give back the recorded text exactly."""
    block = f'[solver]\nstorage = "{storage}"\n\n[solver.stop]\n'
    if text.count(block) != 1:
        raise SystemExit("storage block not found in the new config")
    out = text.replace(block, "[solver.stop]\n", 1)
    out = TARGET.sub(lambda m: f'target = "{old_target}"', out, count=1)
    return MAXTIME.sub(lambda m: f'max_time = "{old_cap}"', out, count=1)


def strip_changed(parsed):
    parsed = json.loads(json.dumps(parsed))
    parsed.get("solver", {}).pop("storage", None)
    parsed.get("solver", {}).get("stop", {}).pop("target", None)
    parsed.get("run", {}).pop("max_time", None)
    return parsed


def read_lines_table(path):
    rows = []
    with path.open(encoding="utf-8", newline="") as stream:
        data = [r for r in stream.read().splitlines() if r.strip() and not r.startswith("#")]
    reader = csv.DictReader(data, delimiter="\t")
    need = ["cond", "line", "band", "index", "flops"]
    if reader.fieldnames is None or any(n not in reader.fieldnames for n in need):
        raise SystemExit(f"{path}: header must contain {need}")
    for row in reader:
        rows.append({"cond": row["cond"].strip(), "line": row["line"].strip(), "band": row["band"].strip(),
                     "index": int(row["index"]), "flops": int(row["flops"]),
                     "bundle": (row.get("bundle") or "").strip() or row["cond"].strip()})
    keys = [(r["cond"], r["line"]) for r in rows]
    if len(set(keys)) != len(keys):
        raise SystemExit("duplicate (cond, line) in the lines table")
    return rows


def parse_pairs(items, what):
    out = {}
    for item in items:
        if "=" not in item:
            raise SystemExit(f"{what} needs NAME=PATH")
        name, path = item.split("=", 1)
        out[name] = Path(path)
    return out


def recorded_stats(folder, name, flops):
    nodes, mem, missing = [], [], []
    for flop in flops:
        log = folder / name / (flop.replace(" ", "") + ".log")
        if not log.exists():
            missing.append(flop)
            continue
        text = log.read_text(encoding="utf-8", errors="replace")
        n, m = NODES.search(text), MEM.search(text)
        if n:
            nodes.append(int(n.group(1)))
        if m:
            mem.append(float(m.group(1)) / 1024)
    return nodes, mem, missing


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("lines", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--condition", action="append", default=[], metavar="COND=INPUT_DIR")
    ap.add_argument("--recorded", action="append", default=[], metavar="COND=DIR",
                    help="folder with NAME/FLOP.json and .log of the recorded answers of the condition")
    ap.add_argument("--target", default="0.1%pot")
    ap.add_argument("--prize-divisor", type=float, default=3.0)
    ap.add_argument("--cap", default="50m")
    ap.add_argument("--storage", default="i16-f32avg")
    ap.add_argument("--check", metavar="LINE_ID")
    ap.add_argument("--check-condition")
    ap.add_argument("--check-flops", type=int, default=1)
    ap.add_argument("--check-storage")
    ap.add_argument("--recorded-threads", type=int, default=4)
    args = ap.parse_args()

    inputs = parse_pairs(args.condition, "--condition")
    recorded = parse_pairs(args.recorded, "--recorded")
    table = read_lines_table(args.lines)
    conds = list(dict.fromkeys(r["cond"] for r in table))
    for cond in conds:
        if cond not in inputs:
            raise SystemExit(f"no --condition for {cond}")
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    report = []

    def say(text=""):
        print(text)
        report.append(text)

    problems = 0
    say(f"B0 staging: target {args.target} (recorded %prizes targets: recorded / {args.prize_divisor:g}), cap {args.cap}, "
        f"storage {args.storage}")
    say()
    plan = {}  # cond -> list of dict
    tasks_of = {}
    for cond in conds:
        src = inputs[cond]
        with (src / "tasks.tsv").open(encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f, delimiter="\t")
            if reader.fieldnames != ["NAME", "MENU", "MAXTIME", "FLOPSFILE", "LINE"]:
                raise SystemExit(f"{src}/tasks.tsv: unexpected header")
            tasks_of[cond] = list(reader)

    def build_bundle(bundle, cond, entries, target_for, cap_for, storage, flops_of):
        """Write OUT/BUNDLE/ for the entries; return nothing, print the proof per entry."""
        nonlocal problems
        src = inputs[cond]
        dst = out / bundle
        if dst.exists():
            shutil.rmtree(dst)
        (dst / "configs").mkdir(parents=True)
        profile_bytes = (src / "profile.json").read_bytes()
        (dst / "profile.json").write_bytes(profile_bytes)
        assert sha(profile_bytes) == sha((dst / "profile.json").read_bytes())
        rows = []
        band_files = {}
        for e in entries:
            task = e["task"]
            name = task["NAME"]
            old_text = read_text(src / "configs" / (name + ".toml"))
            if "\r" in old_text:
                say(f"  WARNING {name}: recorded config has CR characters")
            old_target = TARGET.search(old_text).group(1)
            tgt = target_for(old_target)
            new_text, old_target, old_cap = rewrite(old_text, tgt, cap_for(task["MAXTIME"]), storage)
            ok_bytes = undo(new_text, old_target, old_cap, storage) == old_text
            ok_parse = strip_changed(tomllib.loads(old_text)) == strip_changed(tomllib.loads(new_text))
            sections = sorted(tomllib.loads(old_text))
            (dst / "configs" / (name + ".toml")).write_bytes(new_text.encode("utf-8"))
            diff = [d for d in difflib.unified_diff(old_text.splitlines(), new_text.splitlines(), lineterm="", n=0)
                    if d[:1] in "+-" and d[:3] not in ("+++", "---")]
            flops = flops_of(e)
            band_files.setdefault(task["FLOPSFILE"], flops)
            if band_files[task["FLOPSFILE"]] != flops:
                raise SystemExit(f"{bundle}: lines of one band disagree on the flop list ({task['FLOPSFILE']})")
            rows.append((name, task["MENU"], cap_for(task["MAXTIME"]), task["FLOPSFILE"], task["LINE"]))
            say(f"  {bundle} {name}: {len(flops)} flops of {task['FLOPSFILE']}; changed keys: "
                f"solver.stop.target {old_target} -> {tgt}; run.max_time {old_cap} -> {cap_for(task['MAXTIME'])}; "
                f"solver.storage (none) -> {storage}")
            say(f"    proof: undoing the 3 changes gives the recorded config byte for byte: {'YES' if ok_bytes else 'NO'}; "
                f"parsed sections {sections} equal apart from the 3 keys: {'YES' if ok_parse else 'NO'}; "
                f"config sha8 recorded {sha(old_text.encode())[:8]} new {sha(new_text.encode())[:8]}; "
                f"diff lines (-/+): {sum(d[0] == '-' for d in diff)}/{sum(d[0] == '+' for d in diff)}")
            for d in diff:
                say(f"      {d[:150]}")
            if not (ok_bytes and ok_parse):
                problems += 1
            e["old_text"] = old_text
        for fname, flops in band_files.items():
            (dst / fname).write_text("".join(f + "\n" for f in flops), encoding="utf-8", newline="\n")
        with (dst / "tasks.tsv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
            writer.writerow(("NAME", "MENU", "MAXTIME", "FLOPSFILE", "LINE"))
            writer.writerows(rows)
        # tasks.tsv: the recorded rows with only MAXTIME changed
        old_rows = {t["NAME"]: t for t in tasks_of[cond]}
        for r in rows:
            o = old_rows[r[0]]
            same = (o["MENU"], o["FLOPSFILE"], o["LINE"]) == (r[1], r[3], r[4])
            if not same:
                problems += 1
                say(f"  PROBLEM task row of {r[0]} differs in more than MAXTIME")
        say(f"  tasks.tsv of {bundle}: {len(rows)} rows, recorded rows with only MAXTIME changed: "
            f"{'YES' if all((old_rows[r[0]]['MENU'], old_rows[r[0]]['FLOPSFILE'], old_rows[r[0]]['LINE']) == (r[1], r[3], r[4]) for r in rows) else 'NO'}; "
            f"profile.json sha8 {sha(profile_bytes)[:8]} (copied byte for byte)")

    prepared = {}
    for cond in conds:
        src = inputs[cond]
        entries = []
        say(f"== condition {cond}: {sum(r['cond'] == cond for r in table)} lines")
        for row in (r for r in table if r["cond"] == cond):
            match = [t for t in tasks_of[cond] if t["NAME"].startswith(row["line"] + "-")]
            if len(match) != 1:
                raise SystemExit(f"{cond} {row['line']}: {len(match)} tasks in the recorded tasks.tsv")
            task = match[0]
            band_lines = read_text(src / f"lines-{row['band']}.txt").strip().split(";")
            if row["index"] < 1 or row["index"] > len(band_lines) or band_lines[row["index"] - 1] != task["LINE"]:
                raise SystemExit(f"{cond} {row['line']}: {row['band']}:{row['index']} is not the line of the task")
            if task["FLOPSFILE"] != f"flops-{row['band']}.txt":
                raise SystemExit(f"{cond} {row['line']}: task flop file {task['FLOPSFILE']} is not the file of band {row['band']}")
            all_flops = [" ".join(r.split()[:3]) for r in read_text(src / task["FLOPSFILE"]).splitlines() if r.strip()]
            if len(all_flops) < row["flops"] or any(not FLOP.fullmatch(f) for f in all_flops):
                raise SystemExit(f"{cond} {row['line']}: {len(all_flops)} flops in {task['FLOPSFILE']}, table wants {row['flops']}")
            entries.append({"row": row, "task": task, "flops": all_flops[:row["flops"]], "all_flops": all_flops})
        prepared[cond] = entries
        for bundle in dict.fromkeys(e["row"]["bundle"] for e in entries):
            if bundle == "check":
                raise SystemExit("the bundle name check is reserved")
            build_bundle(bundle, cond, [e for e in entries if e["row"]["bundle"] == bundle],
                         lambda old: new_target(old, args.target, args.prize_divisor),
                         lambda old: args.cap, args.storage, lambda e: e["flops"])
        say()

    # recorded-answer proofs: flop sets, fingerprints, memory numbers
    say("== recorded answers: same inputs as the copied files? (fingerprint of p1_run.py recomputed), flops, size")
    say("  columns: cond line | flops staged | recorded answers found | flop set equal | fingerprint match | nodes median/max | "
        "memory estimate i16-f32avg GiB median/max")
    for cond in conds:
        src = inputs[cond]
        phash = sha((src / "profile.json").read_bytes())
        for e in prepared[cond]:
            task, flops, name = e["task"], e["flops"], e["task"]["NAME"]
            text = read_text(src / "configs" / (name + ".toml"))
            if cond not in recorded:
                say(f"  {cond} {e['row']['line']} | {len(flops)} | (no --recorded given)")
                continue
            rec = recorded[cond]
            found = [f for f in flops if (rec / name / (f.replace(' ', '') + ".json")).exists()]
            on_disk = sorted(p.stem for p in (rec / name).glob("*.json"))
            equal = sorted(f.replace(" ", "") for f in flops) == on_disk
            hits = 0
            for f in found:
                stored = json.loads((rec / name / (f.replace(" ", "") + ".json")).read_text(encoding="utf-8")).get("fingerprint")
                fp = sha(json.dumps([3, task, f, text, phash, args.recorded_threads], sort_keys=True).encode())
                hits += stored == fp
            nodes, mem, _ = recorded_stats(rec, name, flops)
            if not equal or hits != len(flops):
                problems += 1
            say(f"  {cond} {e['row']['line']} | {len(flops)} | {len(found)} | {'YES' if equal else 'NO'} | "
                f"{hits}/{len(flops)} | {statistics.median(nodes):.0f}/{max(nodes)} | "
                f"{statistics.median(mem):.1f}/{max(mem):.1f}" if nodes and mem else
                f"  {cond} {e['row']['line']} | {len(flops)} | {len(found)} | {'YES' if equal else 'NO'} | {hits}/{len(flops)} | no logs")
    say()

    if args.check:
        cond = args.check_condition
        if cond not in prepared:
            raise SystemExit("--check-condition must be a condition of the table")
        chosen = [e for e in prepared[cond] if e["row"]["line"] == args.check]
        if len(chosen) != 1:
            raise SystemExit("--check LINE_ID must be a line of --check-condition in the table")
        e = dict(chosen[0])
        e["flops"] = e["all_flops"][:args.check_flops]
        storage = args.check_storage or args.storage
        say(f"== bundle check: {cond} {args.check}, first {args.check_flops} flop(s) {e['flops']}, recorded target and cap, "
            f"storage {storage} (the only change)")
        inputs["check"] = inputs[cond]
        tasks_of["check"] = tasks_of[cond]
        build_bundle("check", "check", [e], lambda old: old, lambda old: old, storage, lambda x: x["flops"])
        say()

    say(f"== {'PROBLEMS: ' + str(problems) if problems else 'all proofs passed'}")
    (out / "stage-report.txt").write_text("\n".join(report) + "\n", encoding="utf-8", newline="\n")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
