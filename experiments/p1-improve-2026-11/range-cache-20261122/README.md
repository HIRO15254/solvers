# Paid literal range answers — comparison 1

Fixed Windows feasibility experiment from [the protocol](protocol.md), revision `2336d6f4`. These are answers for a frozen policy on changed ranges, not fresh solves, equilibrium certificates for other ranges, Linux measurements, or product acceptance.

## Result

**Reject the cache at both scopes on wall time.** Each scope warmed both arms, then ran three fresh alternating pairs (`full/cache`, `cache/full`, `full/cache`) on the same Windows host and logical CPU 7. Both scopes met the peak gate; neither reached the required median paired wall ratio of `≤0.90`.

| Requests | Median full / cache wall through readback | Median paired wall ratio | Max full / cache peak working set | Peak ratio | Local pass |
|---|---:|---:|---:|---:|---|
| 1 | 22.275 / 22.534 ms | 1.012 | 7,094,272 / 7,155,712 B | 1.009 | No |
| First 32 | 31.271 / 30.252 ms | 0.953 | 9,314,304 / 9,379,840 B | 1.007 | No |

At 32 requests, the median native terminal work dropped from 0.710 ms to 0.222 ms (plus 0.074 ms for the cached source baseline), but the equal-format 906,444 B answer bundle still had to be serialized and decoded. The complete one-request bundle was 28,431 B.

Every native answer had the correct target identity and policy, and all independent decisions agreed. The largest absolute native EV/BR/gain error was `1.33e−15 BB` (limit `5e−6 BB`); fresh stock f32 replay differed from the independent oracle by at most `7.20e−8 BB`. Policies were bit-identical across arms and within one f64 ulp of the archived JSON probabilities.

The source had 118 OOP and 129 IP hands. Each target touched 246 deal cells in source slot coordinates; 9–224 actually changed payoff class, of which 3–36 changed blockers. Per request, 6–117 OOP hands and 2–119 IP hands were affected. All 32 replacement pairs were blocked across seats; the target legal mass still changed due to their interactions with unchanged hands. The first target replaced `4c4d` with `2c2d` in both seats, raising legal mass from 6188.5450 to 6193.3925 and yielding `1.54285%` of pot (policy fails). Across the first 32, 16 passed the `0.1%` policy threshold; the range was `0.006935–3.144807%` of pot. That policy decision is separate from the comparison's speed gate.

[Raw evidence](range-results-windows.json) includes both warmups, six timing pairs, stage times, process high-water marks, every target's independent and stock seat metrics, and source/toolchain/command and artifact hashes. Its LF SHA-256 is `7f2b72b36462aa6a7fcb6b6ef2c21d2e1be59ae185d6c4fa6351d94cd3825352`. The full artifacts from this run are local in `runs/p1-wave6-range/observed-final/`, not bundled with the compact evidence.

## Workload and controls

The [medium river](../river-lp-dual-20261122/medium.toml) keeps its board, pre-river line, action menu, chip units, zero-rake cash settlement, 6 BB root pot and weighted source support. The [complete donor](medium-one-policy.json) is the archived medium single-LP behavioral decode, SHA-256 `c698c61e32388c5731ed8f8e69a4cfd30ea3839a8643c1c9cdca28904f94cb42`, authenticated against the [historical result manifest](../river-lp-dual-20261122/evidence/manifest.json) and [fresh prior stock replay](../river-lp-dual-20261122/evidence/replay-crlf.json), then scored again before measurement. Both arms start from that same input and execute zero solver iterations.

On request `i`, independently for each seat, original stock hand `i` is replaced by absent candidate `i` (`2..A`, then `c,d,h,s` within rank; lexicographic over unordered two-card pairs). The new hand inherits the original hand's weight and every action probability, including off-path decisions. Requests are independent of previous requests and may place mutually blocked replacements across seats. Answers carry both weighted supports, the two substitutions, and all action probabilities in target stock order. Each answer includes compatible deal mass, both seat EVs, unrestricted BRs and gains in BB, and the `half NashConv ≤ 0.1% pot` decision. The metric is `50 × (gain_OOP + gain_IP) / 6` in percentage points of pot.

- **Full:** compute target fold and showdown contractions with native compact hand order, a linear showdown rank/blocker sweep and same-combo corrections. No dense terminal grid, CFR, or artificially quadratic full baseline. Both arms build the stock public tree once from the frozen input and carry the same probability/weight reaches in source slot order; this reach is unchanged by the substitutions. The full route derives target rank and same-combo layout and computes target compatible mass directly.
- **Cache:** pay once for the source's unnormalized per-hand terminal vectors and source compatible mass. Discover the affected row and column by comparing actual old and new compatibility and showdown ranks for every candidate cell in that union. Recompute each replaced own row; update unchanged own rows with the old/new class delta of the changed opposing hand. Count the replaced-pair intersection once in the mass correction, including when it is blocked. Fully redo both seats' downstream profile/BR reductions; a change in a maximizing action is not approximated or gated by the source response.
- **Audit:** independently enumerate and rebuild all 32 literal target TOMLs in stock, inject the independently remapped policy, and score with the archived stock traversal at iteration zero. A separate Python/NumPy oracle uses five-card enumeration, the full original deal grid, integer chip settlement from the public actions, and separate f64 EV and unrestricted BR traversals for each seat. No sweep, delta, or source BR is used in that oracle. It also checks the entire incidence grid and the normalized mass for each request. Every measured artifact is decoded and checked against these identities, probabilities, metrics and flags; cross-arm policies must agree exactly.

The timed boundary starts before process creation and ends after the receipt for a real binary answer write, close, fresh read, and structured decode in each native process. Config/policy read and authentication, stock setup, request enumeration, the cache baseline, discovery, exact contractions/updates, EV/BR reduction, answer construction, serialization and decode are inside. The supplied donor's generation, build, independent audit, and second (Python) artifact decode are outside this boundary in both arms. No forced disk flush or cold-cache claim; warmups were separate processes using the same paths/format with new output files. Kernel `PeakWorkingSetSize` is sampled after native readback, not inferred from arena sizes.

## Reproduce

From the repository root on the Windows host with Python, NumPy and psutil:

```text
python -B experiments/p1-improve-2026-11/range-cache-20261122/literal_range.py NEW-LABEL
```

The runner links a scratch-only executable to the authenticated archived release rlibs at `4d15a79a628056db579bec0f926b005070a9b4da`, using `runs/p1-round2-orbits/source.tar` and `cargo-stock.jsonl`; matching archived source, toolchain and library hashes are required. Optional `--archive` and `--cargo-log` choose equivalent local archives (the log's released rlib paths must resolve). Scratch, target TOMLs, injected oracle policies and complete native binary answers are under `runs/p1-wave6-range/NEW-LABEL/`; recorded SHA-256s identify the reproducible artifacts. Logical CPU 7 must be available. The single native worker inherits affinity; the process tree is under a 1 GiB committed-memory Windows Job plus a 512 MiB native working-set guard and 4 GiB host-available floor. `runs/p1-continuation/stop` fences launches and interrupts/reaps active subprocess work.
