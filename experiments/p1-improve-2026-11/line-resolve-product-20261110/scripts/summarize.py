"""Prints the tables of the README from results/TREE/*.run.json.

    python summarize.py [TREE...]

Run from the repository root. Each line re-solved by the product CLI with
`--freeze-upstream --line` is set next to the N4 probe value of the same line
(../unreached-line-resolve-20261110/results/TREE.json) and, for the four lines
of the N4 CLI check, next to the CLI run without `--line` of N4 and of this
build. Standard library only.
"""

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
N4 = HERE.parent / "unreached-line-resolve-20261110" / "results"


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def process_secs(path):
    if not path.is_file():
        return None
    m = re.search(r"process_wall_secs=([0-9.]+)", path.read_text(encoding="utf-8", errors="replace"))
    return float(m.group(1)) if m else None


def fmt(value, spec):
    return "—" if value is None else format(value, spec)


def tree_table(tree):
    results = HERE / "results" / tree
    if not (results / "base.run.json").is_file():
        print(f"### {tree}")
        print()
        print("基準解のrun.jsonがない（基準解のsolveが完了していない。`base.log.txt`を見る）。")
        print()
        return
    probe = load(N4 / f"{tree}.json")
    nodes = {n["history"]: n for n in probe["nodes"]}
    base = load(results / "base.run.json")
    root_pot = probe["potBb"]
    print(f"### {tree}")
    print()
    print(
        f"基準解: {base['iterations']}反復、{base['wallSecs']:.2f}秒、"
        f"exploitability {base['nashConv'] / 2 / root_pot * 100:.4f}% root pot"
        f"（N4のprobe: {probe['base']['iterations']}反復、{probe['base']['stepSecs']:.2f}秒）。rootのpotは{root_pot} BB。"
    )
    print()
    print(
        "| 線 | 親 | nodeのpot (BB) | 到達 | scope | 反復 | solve秒 | process秒 | "
        "線のexploitability (% nodeのpot) | N4 probe: 反復 | N4 probe: % | N4 probe: 秒 |"
    )
    print("|---|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|")
    for path in sorted(results.glob("*.run.json")):
        name = path.name[: -len(".run.json")]
        if name == "base" or name.startswith("noline-"):
            continue
        run = load(path)
        line = run["profile"]["lines"][0]
        assert run["profile"]["conditional"] is True and line["node"] == name
        n4 = nodes[name]["resolve"]
        print(
            f"| `{name}` | `{line['parent'] or 'root'}` | {line['pot_bb']:g} | {line['reach']:.2e} | "
            f"{run['profile']['solve_scope']} | {run['iterations']} | {run['wallSecs']:.2f} | "
            f"{fmt(process_secs(results / f'{name}.log.txt'), '.2f')} | "
            f"{line['exploitability'] / line['pot_bb'] * 100:.4f} | "
            f"{n4['iterations']} | {n4['pctPotAtNode']:.4f} | {n4['wallSecs']:.2f} |"
        )
    print()
    plain = sorted(results.glob("noline-*.run.json"))
    if plain:
        print("`--line`なし（既存の動作）。N4のCLI確認（旧binary）と、このbuild:")
        print()
        print("| 線 | scope | 反復 N4 | 反復 今回 | nashConv N4 | nashConv 今回 | 一致 |")
        print("|---|---|---:|---:|---:|---:|---|")
        for path in plain:
            name = path.name[len("noline-") : -len(".run.json")]
            run = load(path)
            old = load(N4 / "cli" / f"{name}.run.json")
            same = all(run[k] == old[k] for k in ("iterations", "nashConv", "explP0", "explP1", "evP0", "evP1"))
            assert "lines" not in run["profile"] and "conditional" not in run["profile"]
            print(
                f"| `{name}` | {run['profile']['solve_scope']} | {old['iterations']} | {run['iterations']} | "
                f"{old['nashConv']!r} | {run['nashConv']!r} | {'bit一致' if same else '**不一致**'} |"
            )
        print()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    trees = sys.argv[1:] or [p.name for p in sorted((HERE / "results").iterdir()) if p.is_dir()]
    for tree in trees:
        tree_table(tree)


if __name__ == "__main__":
    main()
