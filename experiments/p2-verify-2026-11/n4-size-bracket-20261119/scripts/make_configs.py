#!/usr/bin/env python3
"""Write the P1 configs of the N4 size bracket: one per line and menu, without rake.

usage: python make_configs.py INPUT_DIR OUT_DIR [--menus n4-11,n4-m1,...] [--lines L06,L01]
       [--line-paths PATH] [--local-menus PATH]
       [--extra-menus PATH --extra LINE:MENU ...] [--max-time 10m] [--max-time-for MENU=TIME ...]
       [--target 0.1%pot] [--storage f32] [--flops N] [--with-monotone]

INPUT_DIR is the P1 task input of the K1 product solution (read only): its `profile.json` gives the ranges and
its `flops-3bet.txt` and `flops-srp.txt` the shared band samples. Each config is OUT_DIR/configs/LINE-MENU.toml
with the placeholder board of p1_leaf.py; OUT_DIR/tasks.tsv lists them in the form bench/aws/p1_run.py reads,
and the profile and the flop files are copied next to it. The storage format is written explicitly so that
`auto` cannot choose different formats for the trees that are compared. --extra writes configs with menus of
another menus file (kept out of tasks.tsv; for the memory table only). --max-time-for gives one menu its own time
cap. --flops N keeps the first N flops of each band sample; --with-monotone then adds the sample's monotone flops
that are not among them (the sample is ordered by flop group, so its first rows miss whole kinds of flop).
"""
import argparse
import csv
import importlib.util
import json
from pathlib import Path
import sys
import tomllib

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "p2-abstraction-2026-11" / "bench"))
import p1_leaf  # noqa: E402

MENUS = ("n4-11", "n4-m1", "n4-1m", "n4-mm", "n4f-m1", "n4f-1m", "n4f-mm")
# Test line: the 3bet line with the largest reach times pot among those with P1 answers. SRP line: L01.
FLOPS_BY_LINE = {
    "L06": "flops-3bet.txt",
    "L01": "flops-srp.txt",
}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--menus", default=",".join(MENUS))
    ap.add_argument("--lines", default=",".join(FLOPS_BY_LINE))
    ap.add_argument("--line-paths", type=Path,
                    default=Path("E:/solvers-data/p2-verify/n4/line-paths.json"),
                    help="local JSON mapping line IDs to action lines (default: %(default)s)")
    ap.add_argument("--local-menus", type=Path, default=HERE.parent / "menus.py")
    ap.add_argument("--extra-menus", type=Path, help="another menus file, for --extra")
    ap.add_argument("--extra", action="append", default=[], metavar="LINE:MENU")
    ap.add_argument("--max-time", default="10m")
    ap.add_argument("--max-time-for", action="append", default=[], metavar="MENU=TIME")
    ap.add_argument("--target", default="0.1%pot")
    ap.add_argument("--storage", default="f32")
    ap.add_argument("--flops", type=int, help="keep only the first N flops of each band sample")
    ap.add_argument("--with-monotone", action="store_true", help="with --flops: add the sample's monotone flops")
    args = ap.parse_args()
    caps = dict(item.split("=") for item in args.max_time_for)
    if set(caps) - set(args.menus.split(",")):
        raise SystemExit("--max-time-for names a menu that is not built")
    source = tomllib.loads((HERE.parent / "conditions" / "K1-norake.toml").read_text(encoding="utf-8"))
    if "rake" in source["economics"]:
        raise SystemExit("the condition must have no rake")
    profile = json.loads((args.input / "profile.json").read_text(encoding="utf-8"))
    line_paths = json.loads(args.line_paths.read_text(encoding="utf-8"))
    (args.out / "configs").mkdir(parents=True, exist_ok=True)

    def write(line_id, menu, menus_file):
        text = p1_leaf.generate(source, profile, line_paths[line_id], menu=menu, target=args.target,
                                max_time=caps.get(menu, args.max_time), local_menus=menus_file)
        marker = "[solver.stop]"
        if text.count(marker) != 1:
            raise SystemExit("unexpected config text")
        text = text.replace(marker, f'[solver]\nstorage = "{args.storage}"\n\n{marker}')
        name = f"{line_id}-{menu}"
        (args.out / "configs" / f"{name}.toml").write_text(text, encoding="utf-8", newline="\n")
        return name

    rows = []
    for line_id in args.lines.split(","):
        for menu in args.menus.split(","):
            name = write(line_id, menu, args.local_menus)
            rows.append((name, menu, caps.get(menu, args.max_time), FLOPS_BY_LINE[line_id], line_paths[line_id]))
    for item in args.extra:
        line_id, menu = item.split(":")
        write(line_id, menu, args.extra_menus)
    (args.out / "profile.json").write_bytes((args.input / "profile.json").read_bytes())
    for name in sorted({row[3] for row in rows}):
        flops = [row for row in (args.input / name).read_text(encoding="utf-8").splitlines() if row.strip()]
        kept = flops[:args.flops]
        if args.with_monotone and args.flops:
            kept += [row for row in flops[args.flops:] if len({card[1] for card in row.split()[:3]}) == 1]
        (args.out / name).write_text("".join(row + "\n" for row in kept), encoding="utf-8", newline="\n")
    with (args.out / "tasks.tsv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(("NAME", "MENU", "MAXTIME", "FLOPSFILE", "LINE"))
        writer.writerows(rows)


if __name__ == "__main__":
    main()
