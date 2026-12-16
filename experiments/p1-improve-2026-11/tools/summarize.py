"""Markdown tables for the READMEs of experiments/p1-improve-2026-11.

    python summarize.py storage RESULTS/storage.jsonl
    python summarize.py hybrid RESULTS/TREE.json [--rows N]
    python summarize.py brsplit RESULTS/TREE.json
    python summarize.py brsplit-compact RESULTS/TREE.json...
    python summarize.py snap RESULTS/TREE*.json...
    python summarize.py census RESULTS/TREE.json...
    python summarize.py threshold RESULTS/TREE.json...
    python summarize.py pdcfr RESULTS/TREE.*.json...
    python summarize.py instant RESULTS_DIR
    python summarize.py cut RESULTS_DIR
    python summarize.py trees RESULTS_DIR N1_RESULTS_DIR
    python summarize.py resolve RESULTS_DIR

Standard library only. Prints to stdout; the READMEs hold a copy.
"""

import json
import sys
from pathlib import Path

GIB = 2**30


def name(config):
    return Path(config).stem


def storage(path):
    rows = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
    print("| 木 | node | action node | storage要素 | f32 GiB | i16-f32avg GiB | flop | turn | river |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for j in rows:
        share = {s["street"]: s["elementShare"] for s in j["streets"]}
        cells = [
            f"{share[s] * 100:.2f}%" if s in share else "–" for s in ("flop", "turn", "river")
        ]
        print(
            f"| {name(j['config'])} | {j['nodes']:,} | {j['actionNodes']:,} | {j['storageElements']:,} "
            f"| {j['f32Bytes'] / GIB:.3f} | {j['i16F32avgBytes'] / GIB:.3f} | " + " | ".join(cells) + " |"
        )
    print()
    print("| 木 | street | action node | 要素 | 平均hand数 | 平均action数 | f32 MiB | i16-f32avg MiB |")
    print("|---|---|---:|---:|---:|---:|---:|---:|")
    for j in rows:
        for s in j["streets"]:
            print(
                f"| {name(j['config'])} | {s['street']} | {s['actionNodes']:,} | {s['elements']:,} "
                f"| {s['meanHands']:.1f} | {s['meanActions']:.2f} "
                f"| {s['f32Bytes'] / 2**20:,.1f} | {s['i16F32avgBytes'] / 2**20:,.1f} |"
            )
    print()
    print("| 木 | f32 | f32でriverの平均戦略なし | i16-f32avg | 同、riverはi16のregretだけ | flop・turnはf32、riverはi16のregretだけ |")
    print("|---|---:|---:|---:|---:|---:|")
    for j in rows:
        p = j["projection"]
        f32 = j["f32Bytes"]
        print(
            f"| {name(j['config'])} | {f32 / GIB:.3f} GiB "
            f"| {p['f32NoRiverAvg'] / GIB:.3f} GiB（{p['f32NoRiverAvg'] / f32:.3f}倍） "
            f"| {j['i16F32avgBytes'] / GIB:.3f} GiB（{j['i16F32avgBytes'] / f32:.3f}倍） "
            f"| {p['i16F32avgNoRiverAvg'] / GIB:.3f} GiB（{p['i16F32avgNoRiverAvg'] / f32:.3f}倍） "
            f"| {p['f32UpperI16RiverNoAvg'] / GIB:.3f} GiB（{p['f32UpperI16RiverNoAvg'] / f32:.3f}倍） |"
        )


def first_at_most(checkpoints, key, pct):
    for c in checkpoints:
        if c[key]["pctPot"] <= pct:
            return c["iteration"]
    return None


def hybrid(path, rows=14):
    j = json.load(open(path, encoding="utf-8"))
    cps = j["checkpoints"]
    print(f"`{name(j['config'])}`: {j['storageElements']:,}要素（river {j['riverElements'] / j['storageElements'] * 100:.2f}%）、"
          f"評価は{j['every']}反復ごと、{j['iterations']}反復まで。")
    print()
    print("| 反復 | (a) 平均 | (b) riverだけ現在の戦略 | (c) 全部現在の戦略 | (b)/(a) |")
    print("|---:|---:|---:|---:|---:|")
    step = max(1, len(cps) // rows)
    marks = {j.get("reached03"), j.get("reached01")}
    shown = [c for i, c in enumerate(cps) if i % step == step - 1 or c["iteration"] in marks or i == len(cps) - 1]
    for c in shown:
        a, b, d = (c[k]["pctPot"] for k in ("average", "riverCurrent", "allCurrent"))
        print(f"| {c['iteration']} | {a:.4f} | {b:.4f} | {d:.4f} | {b / a:.1f} |")
    print()
    print("| 目標 % pot | (a) | (b) | (c) |")
    print("|---:|---:|---:|---:|")
    for pct in (1.0, 0.5, 0.3, 0.1):
        cells = [first_at_most(cps, k, pct) for k in ("average", "riverCurrent", "allCurrent")]
        print(f"| {pct} | " + " | ".join("–" if c is None else str(c) for c in cells) + " |")


def details(path, key):
    j = json.load(open(path, encoding="utf-8"))
    return j, [d for d in j["details"] if key in d]


def brsplit(path):
    j, items = details(path, "brSplit")
    for d in items:
        s = d["brSplit"]
        total = sum(s["sumOfPartsBb"])
        print(f"`{name(j['config'])}`、{d['stop']} pot（{d['iteration']}反復、平均戦略 {d['averagePctPot']:.4f}% pot）。"
              f"局所利得の和 {s['sumOfPartsBb'][0]:.9f} / {s['sumOfPartsBb'][1]:.9f} BB、"
              f"報告値 {s['reportedGainBb'][0]:.9f} / {s['reportedGainBb'][1]:.9f} BB"
              f"（差 {s['sumMinusReportedBb'][0]:+.2e} / {s['sumMinusReportedBb'][1]:+.2e}）。")
        print()
        print("| 席 | street | 利得 BB | NashConvに占める割合 |")
        print("|---|---|---:|---:|")
        for r in s["byStreet"]:
            print(f"| {'OOP' if r['seat'] == 0 else 'IP'} | {r['street']} | {r['gainBb']:.6f} | {r['shareOfNashConv'] * 100:.1f}% |")
        print()
        print(f"開始streetのlineごと（全{s['lineCount']}件のうち上位10件。`@`で始まるのは開始streetのnode自身）:")
        print()
        print("| 席 | line | 利得 BB | 割合 | flop | turn | river |")
        print("|---|---|---:|---:|---:|---:|---:|")
        for r in s["topLines"][:10]:
            b = r["byStreetBb"]
            print(f"| {'OOP' if r['seat'] == 0 else 'IP'} | `{r['line'] or '(root)'}` | {r['gainBb']:.6f} "
                  f"| {r['gainBb'] / total * 100:.1f}% | {b['flop']:.6f} | {b['turn']:.6f} | {b['river']:.6f} |")
        top = sum(r["gainBb"] for r in s["topLines"][:10])
        print()
        print(f"上位10件の合計はNashConvの{top / total * 100:.1f}%。")
        print()


def brsplit_compact(paths):
    print("| 木 | 停止 | 反復 | flop | turn | river | OOP | IP | 和−報告値（相対、最大） |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|")
    lines = []
    for path in paths:
        j, items = details(path, "brSplit")
        for d in items:
            s = d["brSplit"]
            total = sum(s["sumOfPartsBb"])
            street = {}
            for r in s["byStreet"]:
                street[r["street"]] = street.get(r["street"], 0.0) + r["gainBb"]
            cells = [
                f"{street[k] / total * 100:.1f}%" if k in street else "–"
                for k in ("flop", "turn", "river")
            ]
            rel = max(
                abs(a / b) for a, b in zip(s["sumMinusReportedBb"], s["reportedGainBb"])
            )
            print(
                f"| {name(j['config'])} | {d['stop']} pot | {d['iteration']} | " + " | ".join(cells)
                + f" | {s['sumOfPartsBb'][0] / total * 100:.1f}% | {s['sumOfPartsBb'][1] / total * 100:.1f}% | {rel:.1e} |"
            )
            top = [r["gainBb"] for r in s["topLines"]]
            first = s["topLines"][0]
            lines.append(
                f"| {name(j['config'])} | {d['stop']} pot | {s['lineCount']} "
                f"| {'OOP' if first['seat'] == 0 else 'IP'} `{first['line'] or '(root)'}` {top[0] / total * 100:.1f}% "
                f"| {sum(top[:3]) / total * 100:.1f}% | {sum(top[:10]) / total * 100:.1f}% |"
            )
    print()
    print("| 木 | 停止 | 席×lineの数 | 最大の1件 | 上位3件 | 上位10件 |")
    print("|---|---|---:|---|---:|---:|")
    print("\n".join(lines))


WEIGHTINGS = {
    "a": "(a) 自身の到達 × DCFRの重み",
    "b": "(b) DCFRの重みだけ",
    "c": "(c) 一様",
}


def snap(paths):
    """M2b: one table per tree; several result files of one tree are merged."""
    trees = {}
    for path in paths:
        j = json.load(open(path, encoding="utf-8"))
        trees.setdefault(name(j["config"]), []).append(j)
    for tree, runs in trees.items():
        base = runs[0]
        cps = base["checkpoints"]
        for other in runs[1:]:
            assert [c["iteration"] for c in other["checkpoints"]] == [c["iteration"] for c in cps]
            assert all(
                x["averagePctPot"] == y["averagePctPot"] for x, y in zip(other["checkpoints"], cps)
            ), "runs of one tree must share the product curve"
        product = [(c["iteration"], c["averagePctPot"]) for c in cps]
        t03 = next(i for i, v in product if v <= 0.3)
        t01 = next(i for i, v in product if v <= 0.1)
        curves = {}
        for run in runs:
            for c in run["checkpoints"]:
                for v in c["variants"]:
                    curves.setdefault((v["weighting"], v["k"]), {})[c["iteration"]] = v["pctPot"]
        checks = [s for run in runs for s in run["productSumCheck"]]
        print(
            f"### {tree}\n\n"
            f"river {base['riverElements']:,}要素、riverの平均戦略はf32で{base['riverAverageBytesF32']:,} byte"
            f"（{base['riverAverageBytesF32'] / GIB:.3f} GiB）。{base['iterations']}反復、評価は{base['every']}反復ごと。"
            f"製品の平均は{t03}反復で0.3% pot以下（{dict(product)[t03]:.4f}）、{t01}反復で0.1% pot以下（{dict(product)[t01]:.4f}）、"
            f"最後は{product[-1][1]:.4f}。"
        )
        for s in checks:
            print(
                f"K=1の(a)と製品の戦略和の照合: river {s['riverElements']:,}要素のうちbitが違うもの{s['differingElements']:,}個"
                f"（最大の絶対差{s['maxAbsDiff']:.3g}）。"
            )
        print()
        print(f"| 重み | K | {t03}反復（製品0.3%） | {t01}反復（製品0.1%） | 製品比 | 0.1% potに届いた反復 | 最後 |")
        print("|---|---:|---:|---:|---:|---:|---:|")
        for (w, k), curve in sorted(curves.items()):
            reach = next((i for i in sorted(curve) if curve[i] <= 0.1), None)
            print(
                f"| {WEIGHTINGS[w]} | {k} | {curve[t03]:.4f} | {curve[t01]:.4f} | {curve[t01] / dict(product)[t01]:.2f} "
                f"| {reach if reach is not None else '–'} | {curve[product[-1][0]]:.4f} |"
            )
        print()


CENSUS_KEYS = ("zero", "lt1e-6", "lt1e-4", "lt1e-3", "lt1e-2")


def census_cell(c, k):
    count, cost = c[k]["countShare"] * 100, c[k]["costShare"] * 100
    return f"{count:.2f}%" if abs(count - cost) < 0.005 else f"{count:.2f}%（費用 {cost:.2f}%）"


def census(paths):
    """Shares are cumulative: every bin includes the exactly-zero evaluations."""
    print("| 木 | 反復 | 平均戦略 % pot | 終端評価 | 厳密に0 | < 1e-6 | < 1e-4 | < 1e-3 | < 1e-2 |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    bands = []
    for path in paths:
        j, items = details(path, "census")
        hit = j.get("reached01")
        for d in items:
            if d["iteration"] not in (25, 100, 300, hit):
                continue
            c = d["census"]["bothPasses"]
            mark = "（0.1% pot）" if d["iteration"] == hit else ""
            print(f"| {name(j['config'])} | {d['iteration']}{mark} | {d['averagePctPot']:.4f} | {c['all']['count']:,} | "
                  + " | ".join(census_cell(c, k) for k in CENSUS_KEYS) + " |")
        for lo, hi in ((90, 110), (290, 310)):
            near = [d["census"]["bothPasses"] for d in items if lo <= d["iteration"] <= hi]
            if len(near) > 1:
                cells = []
                for k in ("zero", "lt1e-4", "lt1e-2"):
                    v = [c[k]["countShare"] * 100 for c in near]
                    cells.append(f"{min(v):.2f}〜{max(v):.2f}%")
                bands.append(f"| {name(j['config'])} | {lo}〜{hi}（{len(near)}点） | " + " | ".join(cells) + " |")
    if bands:
        print()
        print("| 木 | 反復 | 厳密に0 | < 1e-4 | < 1e-2 |")
        print("|---|---|---:|---:|---:|")
        for band in bands:
            print(band)


def threshold(paths):
    print("| 木 | 停止 | 反復 | 切り捨てなし | 0.5% | 1% | 2% | 5% | 0にした要素（0.5% / 1% / 2% / 5%） |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---|")
    for path in paths:
        j, items = details(path, "threshold")
        total = j["storageElements"]
        for d in items:
            cells = [f"{r['pctPot']:.4f}" for r in d["threshold"]]
            zeroed = " / ".join(f"{r['zeroedEntries'] / total * 100:.1f}%" for r in d["threshold"])
            print(f"| {name(j['config'])} | {d['stop']} pot | {d['iteration']} | {d['averagePctPot']:.4f} | "
                  + " | ".join(cells) + f" | {zeroed} |")


def pdcfr(paths):
    """One table per tree; the default-DCFR run (from `run`) is the reference."""
    runs = {}
    for path in paths:
        j = json.load(open(path, encoding="utf-8"))
        runs.setdefault(name(j["config"]), []).append(j)
    for tree, items in runs.items():
        base = next(j for j in items if "lambda" not in j)
        print(f"### {tree}")
        print()
        print("| 方法 | 予測の重み | 0.3% potまでの反復 | 0.1% potまでの反復 | 既定のDCFR比（0.1% pot） |")
        print("|---|---:|---:|---:|---:|")
        print(f"| 既定のDCFR（α 1.25・β 0.5・γ 4） | なし | {base['reached03']:,} | {base['reached01']:,} | 1.00 |")
        for j in sorted((j for j in items if "lambda" in j), key=lambda j: j["lambda"]):
            hit = j["reached01"]
            cell = f"{hit:,} | {hit / base['reached01']:.2f}" if hit else f"届かない（{j['iterations']:,}反復） | —"
            print(f"| PDCFR+（α {j['alpha']:g}・γ {j['gamma']:g}） | {j['lambda']:.3g} | {j['reached03']:,} | {cell} |")
        print()


def per_iter_ms(path):
    j = json.load(open(path, encoding="utf-8"))
    return j["stepSecs"] / j["iterations"] * 1000


def instant(results):
    """N1: default DCFR against the instant-update prototype, from RESULTS_DIR."""
    results = Path(results)
    trees = ["turn_srp", "t11_turn", "flop_4bp", "flop_3bp"]
    runs = {t: [json.load(open(results / f"{t}.{k}.json", encoding="utf-8")) for k in ("default", "instant")] for t in trees}
    print("| 木 | 0.3% potまでの反復（既定 → instant） | 比 | 0.1% potまでの反復（既定 → instant） | 比 | 1反復の時間（手元、既定 → instant） | 比 |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    for t in trees:
        d, i = runs[t]
        ms = {k: [per_iter_ms(results / f"{t}.time{r}.{k}.json") for r in (1, 2)] for k in ("default", "instant")}
        dm, im = sum(ms["default"]) / 2, sum(ms["instant"]) / 2
        print(f"| {t} | {d['reached03']:,} → {i['reached03']:,} | {i['reached03'] / d['reached03']:.2f} | "
              f"{d['reached01']:,} → {i['reached01']:,} | {i['reached01'] / d['reached01']:.2f} | "
              f"{dm:.2f} ms → {im:.2f} ms | {im / dm:.3f} |")
    for t in trees:
        d, i = runs[t]
        dc = {c["iteration"]: c["average"]["pctPot"] for c in d["checkpoints"]}
        ic = {c["iteration"]: c["average"]["pctPot"] for c in i["checkpoints"]}
        common = sorted(set(dc) & set(ic))
        pick = common[max(1, len(common) // 12) - 1::max(1, len(common) // 12)]
        if common[-1] not in pick:
            pick.append(common[-1])
        print()
        print(f"### {t}")
        print()
        print("| 反復 | " + " | ".join(str(n) for n in pick) + " |")
        print("|---|" + "---:|" * len(pick))
        print("| 既定 | " + " | ".join(f"{dc[n]:.4f}" for n in pick) + " |")
        print("| instant | " + " | ".join(f"{ic[n]:.4f}" for n in pick) + " |")
        rest = sorted(n for n in ic if n > common[-1])
        if rest:
            more = rest[max(1, len(rest) // 6) - 1::max(1, len(rest) // 6)]
            if rest[-1] not in more:
                more.append(rest[-1])
            print()
            print("instantの続き: " + "、".join(f"{n}反復 {ic[n]:.4f}" for n in more))
    print()
    print("| 木 | 反復 | 既定 | instant | 比 | 途中で1.2倍以上に跳ねた評価点（既定 / instant） |")
    print("|---|---:|---:|---:|---:|---|")
    for t in trees:
        d, i = [json.load(open(results / f"{t}.long.{k}.json", encoding="utf-8")) for k in ("default", "instant")]
        dc = {c["iteration"]: c["average"]["pctPot"] for c in d["checkpoints"]}
        ic = {c["iteration"]: c["average"]["pctPot"] for c in i["checkpoints"]}
        last = max(dc)

        def jumps(c):
            ks = [n for n in sorted(c) if n >= 50]
            found = [f"{a}→{b}反復 {c[a]:.2f}→{c[b]:.2f}" for a, b in zip(ks, ks[1:]) if c[b] > c[a] * 1.2]
            return "、".join(found) or "なし"

        print(f"| {t} | {last:,} | {dc[last]:.4f} | {ic[last]:.4f} | {ic[last] / dc[last]:.2f} | {jumps(dc)} / {jumps(ic)} |")


def cut(results):
    """N2: the reach-threshold prototype against the default, from RESULTS_DIR."""
    results = Path(results)
    keys = {"0": "zero", "1e-6": "lt1e-6", "1e-4": "lt1e-4", "1e-3": "lt1e-3"}
    for tree in ("turn_srp", "t11_turn", "flop_4bp", "flop_3bp"):
        runs = {c: json.load(open(results / f"{tree}.cut{c}.json", encoding="utf-8")) for c in keys}
        base = runs["0"]
        curve = {c: {x["iteration"]: x["average"]["pctPot"] for x in j["checkpoints"]} for c, j in runs.items()}
        last = max(curve["0"])
        half = max(n for n in curve["0"] if n <= last // 2)
        t01 = base["reached01"]
        at = sorted({d["iteration"] for d in base["details"] if "census" in d})
        print(f"### {tree}")
        print()
        cols = sorted({t01, 2 * t01, half, last})
        print(f"| 閾値 | 省いた終端評価（反復{' / '.join(str(n) for n in at)}） | うち厳密に0 | 0.3% potまで | 0.1% potまで | "
              + " | ".join(f"反復{n}" for n in cols) + f" | 既定比（反復{last}） | 1反復の時間比（手元） |")
        print("|---|---|---|---:|---:|" + "---:|" * (len(cols) + 2))
        for c, j in runs.items():
            census = {d["iteration"]: d["census"]["bothPasses"] for d in j["details"] if "census" in d}
            skipped = " / ".join(f"{census[n][keys[c]]['countShare'] * 100:.1f}%" for n in at)
            zero = " / ".join(f"{census[n]['zero']['countShare'] * 100:.1f}%" for n in at)
            hit = lambda v: f"{v:,}" if v else f"届かない"
            print(f"| {'なし（既定）' if c == '0' else c} | {skipped} | {zero} | {hit(j['reached03'])} | {hit(j['reached01'])} | "
                  + " | ".join(f"{curve[c][n]:.4f}" for n in cols) + f" | {curve[c][last] / curve['0'][last]:.2f} | "
                  f"{j['stepSecs'] / base['stepSecs']:.2f} |")
        print()


N1B_TREES = [
    # (name, config relative to experiments/p1-improve-2026-11, note)
    ("flop1", "configs/flop1.toml", ""),
    ("flop1_jt8", "instant-update-trees-20261110/configs/flop1_jt8.toml", ""),
    ("flop1_s25", "instant-update-trees-20261110/configs/flop1_s25.toml", "stack 25 BB"),
    ("flop_3bp", "../../examples/hu-postflop/flop_3bp.toml", "N1"),
    ("t11_flop2", "configs/t11_flop2.toml", ""),
    ("flop_4bp", "../../examples/hu-postflop/flop_4bp.toml", "N1"),
    ("turn_srp", "configs/turn_srp.toml", "N1"),
    ("t11_turn", "configs/t11_turn.toml", "N1"),
    ("turn_3bp_s200", "instant-update-trees-20261110/configs/turn_3bp_s200.toml", "stack 200 BB"),
    ("turn_srp_s25", "instant-update-trees-20261110/configs/turn_srp_s25.toml", "stack 25 BB"),
    ("turn_3bp", "instant-update-trees-20261110/configs/turn_3bp.toml", ""),
    ("t11_turn_3bp", "instant-update-trees-20261110/configs/t11_turn_3bp.toml", ""),
    ("turn_srp_s11", "instant-update-trees-20261110/configs/turn_srp_s11.toml", "stack 11 BB"),
    ("turn_4bp", "instant-update-trees-20261110/configs/turn_4bp.toml", ""),
    ("river_srp", "instant-update-trees-20261110/configs/river_srp.toml", ""),
    ("river_3bp", "instant-update-trees-20261110/configs/river_3bp.toml", ""),
]


def curve(j):
    return {c["iteration"]: c["average"]["pctPot"] for c in j["checkpoints"]}


def upward_jumps(c, last, factor=1.5):
    ks = [n for n in sorted(c) if n <= last]
    return [(a, b) for a, b in zip(ks, ks[1:]) if c[b] > c[a] * factor]


def root_hands(results, tree):
    path = results / "storage.jsonl"
    if path.exists():
        for line in open(path, encoding="utf-8"):
            j = json.loads(line)
            if name(j["config"]) == tree:
                return " / ".join(str(n) for n in j["rootHands"])
    return "—"


def trees(results, n1_results):
    """N1b: default DCFR against the instant-update prototype over all trees."""
    import tomllib

    results, n1_results = Path(results), Path(n1_results)
    base = Path(__file__).resolve().parent.parent

    def load(tree, tag):
        for path in (results / f"{tree}.{tag}.json", n1_results / f"{tree}.long.{tag}.json"):
            if path.exists():
                return json.load(open(path, encoding="utf-8"))
        return None

    def reached(tree, tag, key):
        j = load(tree, tag)
        if j[key] is None:
            ext = load(tree, f"{tag}-ext")
            return ext[key] if ext else None
        return j[key]

    def cell(d, i):
        if i is None:
            return f"{d:,} → 届かない | —"
        return f"{d:,} → {i:,} | {i / d:.2f}"

    def jump_cell(c, last):
        found = upward_jumps(c, last)
        late = [f"{a}→{b}" for a, b in found if c[a] <= 5.0]
        return f"{len(found)}" + (f"（5% pot以下で{len(late)}: {'、'.join(late)}）" if late else "")

    print("| 木 | root | pot | SPR | 手（BTN / BB） | 評価間隔 | 0.3% potまで（既定 → instant） | 比 "
          "| 0.1% potまで（既定 → instant） | 比 | 2倍の反復 | 既定 | instant | 比 | 1.5倍超の跳ね（既定） | 1.5倍超の跳ね（instant） |")
    print("|---|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|")
    points = []
    for tree, config, note in N1B_TREES:
        d, i = load(tree, "default"), load(tree, "instant")
        if d is None or i is None:
            continue
        cfg = tomllib.load(open(base / config, "rb"))
        street = {3: "flop", 4: "turn", 5: "river"}[len(cfg["spot"]["board"].split())]
        preflop = cfg["spot"]["line"].split("/")[0]
        raises = [float(tok.split()[1][1:]) for tok in preflop.split(",") if tok.split()[1].startswith("r")]
        pot = {1: "SRP", 2: "3-bet", 3: "4-bet"}[len(raises)]
        spr = (cfg["table"]["stack"] - raises[-1]) / d["potBb"]
        dc, ic = curve(d), curve(i)
        last = max(dc)
        assert last in ic, (tree, last)
        ratio2 = ic[last] / dc[last]
        r01 = reached(tree, "instant", "reached01")
        points.append((tree, street, pot, spr, r01 / d["reached01"] if r01 else None, ratio2))
        label = tree + (f"（{note}）" if note else "")
        print(f"| {label} | {street} | {pot} | {spr:.1f} | {root_hands(results, tree)} | {d['every']} | "
              f"{cell(d['reached03'], reached(tree, 'instant', 'reached03'))} | "
              f"{cell(d['reached01'], r01)} | {last:,} | {dc[last]:.4f} | {ic[last]:.4f} | {ratio2:.2f} | "
              f"{jump_cell(dc, last)} | {jump_cell(ic, last)} |")
    print()
    print("| instantをかける場所（turn_srp） | 0.3% potまで | 0.1% potまで | 反復760 | 既定比 | 1.5倍超の跳ね |")
    print("|---|---:|---:|---:|---:|---|")
    d = load("turn_srp", "default")
    dc = curve(d)
    last = max(dc)
    for tag, label in (("default", "なし（既定）"), ("instant-root", "turnのnodeだけ"), ("instant-later", "riverのnodeだけ"),
                       ("instant", "全node")):
        j = load("turn_srp", tag)
        if j is None:
            continue
        c = curve(j)
        print(f"| {label} | {reached('turn_srp', tag, 'reached03'):,} | {reached('turn_srp', tag, 'reached01'):,} | "
              f"{c[last]:.4f} | {c[last] / dc[last]:.2f} | {jump_cell(c, last)} |")
    print()
    print("SPR順（0.1% potまでの反復の比 / 2倍の反復でのexploitabilityの比）:")
    print()
    for tree, street, pot, spr, r, r2 in sorted(points, key=lambda x: -x[3]):
        print(f"- SPR {spr:.1f} {street} {pot} {tree}: {'—' if r is None else f'{r:.2f}'} / {r2:.2f}")


def sci(x):
    if x == 0:
        return "0"
    return f"{x:.3f}" if x >= 0.001 else f"{x:.1e}"


def resolve(results):
    """N4: re-solving low-reach lines, from RESULTS_DIR."""
    results = Path(results)

    def pair(d, key, digits=2):
        return f"{d[0][key]:.{digits}f} / {d[1][key]:.{digits}f}"

    for tree in ("turn_srp", "flop_4bp", "flop_3bp"):
        path = results / f"{tree}.json"
        if not path.exists():
            continue
        j = json.load(open(path, encoding="utf-8"))
        parent = results / f"{tree}.parent.json"
        pj = {n["history"]: n for n in json.load(open(parent, encoding="utf-8"))["nodes"]} if parent.exists() else {}
        total_mb = j["storageElements"] * 8 / 1e6
        nodes = [n for n in j["nodes"] if "degenerate" not in n]
        print(f"### {tree}")
        print()
        print(f"基準解: {j['base']['iterations']}反復で{j['base']['average']['pctPot']:.4f}% pot、"
              f"{j['base']['stepSecs']:.1f}秒（手元）、storage {total_mb:,.0f} MB、rootのpot {j['potBb']:g} BB。"
              f"候補{len(j['candidates'])} nodeを全部測った。")
        print()
        print("| 線 | 深さ | 到達（OOP / IP） | 線の到達 | nodeのpot（BB） | 保存戦略（仮定のrange） | うち線を開いた側 / 相手の利得 "
              "| 保存戦略（自身のrange） | L1（node / 部分木） | EV差の最大 OOP / IP（BB） | EV差の平均 OOP / IP（BB） |")
        print("|---|---:|---|---:|---:|---:|---|---:|---|---|---|")
        for n in nodes:
            own = n["storedOwnRangePctPotAtNode"]
            e = n["evDiff"]
            g = n["storedGainBbFullGame"]
            unit = n["jointMassShare"] * n["potBb"] / 100.0
            actor = n["actorOfAction"]
            print(f"| `{n['history']}` | {n['depth']} | {sci(n['rangeShare'][0])} / {sci(n['rangeShare'][1])} "
                  f"| {sci(n['lineReach'])} | {n['potBb']:.1f} | {n['storedPctPotAtNode']:.2f}% "
                  f"| {g[actor] / unit:.2f}% / {g[1 - actor] / unit:.2f}% | {'—' if own is None else f'{own:.2f}%'} "
                  f"| {n['l1AtNode']:.2f} / {n['l1Subtree']:.2f} | {pair(e, 'maxBb')} | {pair(e, 'meanBb')} |")
        print()
        print("| 線 | 反復 | 解き直し後 | 時間（手元） | storage | 親の部分木をlock付きで: 時間（手元） / storage | 保存戦略の木全体への寄与（rootのpot比） |")
        print("|---|---:|---:|---:|---:|---|---:|")
        for n in nodes:
            r = n["resolve"]
            q = pj.get(n["history"])
            reached = "" if r["reached01"] else "（届かず）"
            parent_mb = n["parentSubtreeElements"] * 8 / 1e6
            if q is None:
                parent_cell = f"未実行 / {parent_mb:,.1f} MB"
            else:
                s2 = q["resolve"]
                assert s2["iterations"] == r["iterations"], (tree, n["history"])
                assert abs(s2["pctPotAtNode"] - r["pctPotAtNode"]) < 1e-6, (tree, n["history"])
                parent_cell = f"{s2['wallSecs']:.2f}秒 / {s2['f32Bytes'] / 1e6:,.1f} MB"
            whole = sum(n["storedGainBbFullGame"]) / 2 / j["potBb"] * 100
            print(f"| `{n['history']}` | {r['iterations']} | {r['pctPotAtNode']:.3f}%{reached} | {r['wallSecs']:.2f}秒 "
                  f"| {r['f32Bytes'] / 1e6:,.1f} MB | {parent_cell} | {sci(whole)}% |")
        print()
        if j.get("second"):
            sec = j["second"]
            print(f"2つ目の解: {sec['iterations']}反復、{sec['average']['pctPot']:.4f}% pot。")
            print()
            print("| 線 | 深さ | 保存値どうし（自身のrange）: EV差の最大 OOP / IP | 解き直す前: EV差の最大 OOP / IP | 平均 OOP / IP "
                  "| L1（node / 部分木） | 解き直した後: EV差の最大 OOP / IP | 平均 OOP / IP | L1（node / 部分木） |")
            print("|---|---:|---|---|---|---|---|---|---|")
            for n in nodes:
                s2 = n.get("second")
                if not s2 or "before" not in s2:
                    continue
                b4, af = s2["before"], s2["after"]
                print(f"| `{n['history']}` | {n['depth']} | {pair(b4['ownRangeEvDiff'], 'maxBb')} "
                      f"| {pair(b4['evDiff'], 'maxBb')} | {pair(b4['evDiff'], 'meanBb', 3)} "
                      f"| {b4['l1AtNode']:.3f} / {b4['l1Subtree']:.3f} "
                      f"| {pair(af['evDiff'], 'maxBb')} | {pair(af['evDiff'], 'meanBb', 3)} "
                      f"| {af['l1AtNode']:.3f} / {af['l1Subtree']:.3f} |")
            print()


def main():
    kind, path = sys.argv[1], sys.argv[2]
    if kind == "storage":
        storage(path)
    elif kind == "hybrid":
        rows = int(sys.argv[4]) if len(sys.argv) > 4 and sys.argv[3] == "--rows" else 14
        hybrid(path, rows)
    elif kind == "brsplit-compact":
        brsplit_compact(sys.argv[2:])
    elif kind == "snap":
        snap(sys.argv[2:])
    elif kind == "instant":
        instant(path)
    elif kind == "cut":
        cut(path)
    elif kind == "trees":
        trees(path, sys.argv[3])
    elif kind == "resolve":
        resolve(path)
    elif kind == "brsplit":
        brsplit(path)
    elif kind in ("census", "threshold", "pdcfr"):
        {"census": census, "threshold": threshold, "pdcfr": pdcfr}[kind](sys.argv[2:])
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
