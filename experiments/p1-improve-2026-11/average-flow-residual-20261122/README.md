# Raw average-flow residual — lossless compression rejected

The predecessor-minus-siblings rule changed **4,002 of 4,360** omitted raw f32 values. Every checkpoint rejected the strict bitwise gate; nine reconstructed profiles contained negative sums and were not scored. No CFR, build or cloud run was performed. [Frozen calculation](protocol.md) · [Windows results and hashes](results-windows.json).

## Bitwise result

One legal action per eligible hand/infoset was omitted from the packed payload. These are hypothetical logical payload byte counts, **not** arena, working-set or peak memory savings: the representation failed.

| Fixture | Full → packed per checkpoint | Logical reduction | Omitted per checkpoint | Omitted bits changed over five | Negative results over five |
|---|---:|---:|---:|---:|---:|
| `flush-1` | 2,496 → 1,928 B | 568 B (22.76%) | 142 | 631 / 710 | 41 |
| `medium-1` | 12,844 → 9,924 B | 2,920 B (22.73%) | 730 | 3,371 / 3,650 | 153 |

| Iteration | Flush: bit mismatches / negatives | Medium: bit mismatches / negatives |
|---:|---:|---:|
| 50 | 127 / 3 | 664 / 0 |
| 100 | 123 / 7 | 673 / 38 |
| 150 | 124 / 9 | 680 / 34 |
| 200 | 129 / 10 | 671 / 27 |
| 300 | 128 / 12 | 683 / 54 |

All retained bits matched. No reconstructed nonfinite values or negative zeros. The max absolute raw error was `6.70e-5` for flush and `1.09e-4` for medium. For flush iteration 50, OOP `6s5s` at stock node 6 had original last-action sum `+1.673162586e-7` (`3433a78b`) and decoded to `−9.777775922e-9` (`b227fb1d`), subtracting stored siblings `5.586569795849553` from the original predecessor `5.586569786071777`. The rules did not permit clipping. Under the frozen cancellation condition, 962 near-cancellations changed bits; 442 omitted positive values became numerical zero. Across both fixtures 391/402 columns with strictly positive predecessor at most `1e-6` raw units changed bits, none became negative; no eligible real column had a zero predecessor. The counterexamples occur before propagation: every eligible real column was a second own decision, and no predecessor action was omitted. One-level and recursive output therefore agreed bit-for-bit on the real panel, not evidence about deeper real trees. The constructed control exercised deeper propagation (`−0.0625` one-level vs `+0.0625` recursive), a truly negative recursive result (`−0.25`), ties-to-even, an exact zero predecessor, tiny cancellation, and repeated opponent histories.

Prior hull work [normalized the same raw dumps and then built realization flow](../realization-hull-20261122/README.md#method). That enforces a different identity: multiplying normalized conditional policies by own reach defines a realization plan, but does not make separate raw accumulators share f32 bits. Stock updates each action separately using f32 weighted values and average discount ([storage implementation](../../../crates/hu-engine/src/storage/f32.rs)). These results reject the stated packing rule, not all reversible encodings of raw sums or their normalized policies.

## Valid-only policy scoring

Re-scored all ten untouched baselines with independent original f64 and a separately restored **unlocked stock f32 iteration-zero** solver. The largest stock-vs-saved f64 seat EV/BR/gain discrepancy on the ten baselines was `7.21e-8 BB`. Only `medium-1/50` had a wholly nonnegative, finite recursive decode. Its best-response checks included every original deviation; independent traversal and native input/readback crosschecks passed (`2.10e-8 BB` maximum across candidate EV/BR/gain comparisons).

| `medium-1/50` | OOP / IP EV, BB | OOP / IP full BR, BB | OOP / IP BR gain, BB | Half NashConv (% pot) |
|---|---:|---:|---:|---:|
| Baseline f64 | 2.6908753305 / 3.3091246695 | 2.7424792506 / 3.3412028321 | 0.0516039201 / 0.0320781626 | 0.6973506886 |
| Decoded f64 | 2.6908753343 / 3.3091246657 | 2.7424792541 / 3.3412028723 | 0.0516039199 / 0.0320782066 | 0.6973510540 |
| Baseline stock | 2.6908753319 / 3.3091246709 | 2.7424792771 / 3.3412028232 | 0.0516039452 / 0.0320781551 | 0.6973508361 |
| Decoded stock | 2.6908753259 / 3.3091246806 | 2.7424792667 / 3.3412028691 | 0.0516039408 / 0.0320781950 | 0.6973511318 |

OOP/IP conditional policy changed at 442/222 hand-infosets (1,107/444 individual probabilities); maximum absolute step `6.91e-7` / `6.48e-7`. The independent half NashConv rose by `3.65e-7` percentage points, but **664/730 raw values changed**, so even this profile fails the lossless gate. The nine invalid candidates have no policy, EV or BR result.

## Diagnostic cost and replay

| Fixture | Per-checkpoint read/authenticate through raw bit audit | Fresh fixture wall through output | Fixture worker peak working set |
|---|---:|---:|---:|
| Flush | 1.20–6.79 ms | 462 ms | 36.01 MiB |
| Medium | 1.84–9.68 ms | 566 ms | 49.22 MiB |

Python 3.13.7, NumPy 2.3.2, one pinned Windows logical CPU, one numeric thread, 1 GiB job committed-memory cap. The peak is the fixture worker's OS high-water RSS, not combined native/Python peak. The bit audit clock excludes shared geometry, compact evidence writes and scoring. Medium/50 complete baseline/candidate scoring took 31.57/29.45 ms, including their score child walls (23.22/21.52 ms). This is one diagnostic pass, not an acceptance-machine timing or an estimate of a faster or smaller production arena.

```sh
E=experiments/p1-improve-2026-11/average-flow-residual-20261122
python -B "$E/flow_trial.py" --scratch runs/p1-wave4-flow/reproduction --results runs/p1-wave4-flow/reproduction.json
```

The run authenticates the prior ledger, all ten file hashes, both game exports and each runtime input, including the existing native score executable and fixture TOMLs. It only invokes the executable's `score` mode. The measured `runs/p1-wave4-flow/windows/` holds `fixture.json` per fixture and, per checkpoint, `packed-f32.bin`, `omitted-values.npz` (including original/one-level/recursive values, predecessors and diagnostics for every omitted index), and `baseline-policy.json`. Only `medium-1/50` has `recursive-policy.json`. These are reproducible local artifacts, not Git-backed; `results-windows.json` contains their hashes and the complete per-checkpoint metrics. An independent scalar proof read the packed bytes with `struct`, found each predecessor by walking backward through the public tree, and reproduced the two bit sequences for all 4,360 omitted positions and the valid-only scoring boundary.
