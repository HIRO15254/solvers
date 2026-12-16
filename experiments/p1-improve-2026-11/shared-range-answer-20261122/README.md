# Shared range answers: private Windows feasibility

Wave 7 protocol item 3; no public format or equilibrium change. Both arms perform the same native full-game evaluation of the frozen medium policy, with zero solver iterations. The compact binary stores donor supports and policy once, action-node actor metadata, each target's old/new hand identities, scores and flag. Expansion sorts by target stock identity and permutes each actor's policy rows accordingly. The timed native compact arm still constructs the full expected answers before writing, as does flat; this is conservative extra compact work, not a compact-only optimized solver. Readback reconstructs every complete answer from the serialized donor and compares it to the expected target. No source donor file is consulted by the decoder.

One warmup and three fresh alternating process pairs per scope, on logical CPU 7. Process wall includes initialization, full scoring, construction, file write and close, read and complete expansion; OS file cache is not flushed. Peak is Windows `K32GetProcessMemoryInfo` high-water working set, measured after readback, not estimated from allocations. Gate is median paired compact/flat wall ≤0.90 and maximum measured-pair peak ratio ≤1.10.

| Requests | Flat wall ms, pairs | Compact wall ms, pairs | Median paired ratio | Flat / compact bytes | Pair peak flat / compact bytes | Peak ratio | Gate |
|---|---|---|---:|---:|---:|---:|---|
| 1 | 23.475, 23.000, 24.579 | 22.720, 24.415, 23.866 | 0.971 | 28,431 / 28,518 | 7,057,408 / 7,188,480 | 1.019 | fail |
| 32 | 31.262, 30.664, 30.165 | 25.404, 26.815, 27.754 | 0.874 | 906,444 / 30,781 | 9,330,688 / 8,589,312 | 0.921 | pass |

Including warmups, maximum peaks were 7,057,408 / 7,188,480 bytes for one request and 9,330,688 / 8,593,408 bytes for 32, flat / compact. This is a local same-machine delivery measurement, not a product or end-to-end solve speed claim. The single-request negative result is not interchangeable with the 32-request result.

## Answer audit

The archived native release libraries, source, medium fixture and LP policy were authenticated as in the [prior experiment](../range-cache-20261122/README.md). The reused independent Python original-game oracle and stock replay checked all 32 substituted games, including support, weights, every policy probability, native EV, unrestricted BR, gains and pass flags. Each measured flat and compact answer was separately checked against the independent oracle; corresponding full and expanded compact answers were exactly equal, including metrics. Maximum native seat EV/BR/gain absolute error was 1.33e-15 BB; maximum policy drift against archived probabilities was 1.11e-16. Sixteen of 32 targets passed the policy threshold; this is separate from the representation gate.

`check_decode.py` reran both representative readbacks with donor paths unavailable and rejected truncation, trailing bytes, wrong request count, unchanged substitution and invalid pass flag after recomputing the artifact digest. These are selected corruption cases, not a security or exhaustive malformed-input claim. The independent Python decode uses only the binary and receipt; the native timed readback also expands from its file contents, though it compares against answers constructed before serialization.

## Evidence and reproduction

[`results-windows.json`](results-windows.json) retains the independent audit, warmups, process pairs, peak samples, input and build hashes, and timings. Local untracked full binaries and generated target files are in `runs/p1-wave7-shared/initial/`; they are reproducible scratch, not Git-backed evidence. With the archived native build and dependencies described in the prior experiment available, run `python -B experiments/p1-improve-2026-11/shared-range-answer-20261122/literal_range.py NEW-LABEL`; `check_decode.py` targets the recorded `initial` artifacts. The inherited runner checks the continuation stop sentinel before jobs and during child execution. Its legacy report labels for the comparison schema and cache-related empty fields do not mean that the cache route was used.
