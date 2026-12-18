#!/usr/bin/env python3
"""Check on built trees that one public tree sits inside others (nothing is solved).

usage: python nesting.py --solvers PATH --board "2c 7c Tc" SMALL.toml LARGE.toml [LARGE.toml ...]

Each config gets the board, and `solvers tree CONFIG --node all` lists every action node of the built tree on
every turn and river card: its history, actor, pot and its actions with the child each leads to. The small
tree sits inside a large one when every action node of the small tree exists in the large tree under the same
history with the same actor and pot, and every action of that node is there too and leads to a child of the
same history and kind (action, chance or terminal). The script prints the counts and exits 1 on any miss.
"""
import argparse
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HEAD = re.compile(r"^(\S*): action (\w+) actor=(\w+) pot=(\S+) BB$")
EDGE = re.compile(r"^  (.+) -> (\S*) \((\w+)\)$")


def nodes(solvers, config, board, tmp):
    text = Path(config).read_text(encoding="utf-8")
    text, n = re.subn(r'(?m)^board\s*=\s*"[^"]*"\s*$', f'board = "{board}"', text)
    if n != 1:
        raise SystemExit(f"{config}: no board line")
    path = Path(tmp) / "tree.toml"
    path.write_text(text, encoding="utf-8", newline="\n")
    process = subprocess.Popen([str(solvers), "tree", str(path), "--node", "all"], stdout=subprocess.PIPE,
                               text=True, encoding="utf-8")
    head = None
    for line in process.stdout:
        line = line.rstrip("\r\n")
        m = HEAD.match(line)
        if m:
            if head:
                yield head, edges
            head, edges = m.groups(), []
            continue
        m = EDGE.match(line)
        if not m or head is None:
            raise SystemExit(f"{config}: unexpected line {line!r}")
        edges.append(m.groups())
    if head:
        yield head, edges
    if process.wait() != 0:
        raise SystemExit(f"{config}: solvers tree failed")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--solvers", type=Path, required=True)
    ap.add_argument("--board", required=True)
    ap.add_argument("small")
    ap.add_argument("large", nargs="+")
    args = ap.parse_args()
    failed = False
    with tempfile.TemporaryDirectory() as tmp:
        small = {head[0]: (head[1:], frozenset(edges)) for head, edges in nodes(args.solvers, args.small, args.board, tmp)}
        edges_small = sum(len(e) for _, e in small.values())
        print(f"{Path(args.small).stem}: {len(small)} action nodes, {edges_small} actions", flush=True)
        for config in args.large:
            total = found = wrong_node = missing_edges = extra_edges = 0
            for head, edges in nodes(args.solvers, config, args.board, tmp):
                total += 1
                if head[0] not in small:
                    continue
                found += 1
                rest, wanted = small[head[0]]
                wrong_node += rest != head[1:]
                edges = frozenset(edges)
                missing_edges += len(wanted - edges)
                extra_edges += len(edges - wanted)
            ok = found == len(small) and not wrong_node and not missing_edges
            failed |= not ok
            print(f"{Path(config).stem}: {total} action nodes; of the small tree's {len(small)} nodes {found} found, "
                  f"{wrong_node} with another actor, street or pot, {missing_edges} actions missing; "
                  f"{extra_edges} added actions at shared nodes: {'nested' if ok else 'NOT NESTED'}", flush=True)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
