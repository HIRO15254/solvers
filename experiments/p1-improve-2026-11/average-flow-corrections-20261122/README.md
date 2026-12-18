# Bit-exact corrections recover the sums but miss the size gate

The [uncorrected predictor](../average-flow-residual-20261122/README.md) is not lossless. With the [fixed one-byte difference / four-byte escape design](protocol.md), **all 4,360 omitted values decoded bit-for-bit**, including the 194 whose uncorrected prediction was negative. These shallow fixtures had no omitted predecessor feeding another prediction. The retained values are unchanged; an exact reconstruction of the raw payload preserves the original profile, not the invalid uncorrected one. No additional BR or training was run.

| Raw strategy-sum payload | Original bytes | Corrected bytes at iterations 50, 100, 150, 200, 300 | Constant-zero predictor, same format |
|---|---:|---|---:|
| Flush | 2,496 | 2,410; 2,438; 2,446; 2,446; 2,454 | 2,658 |
| Medium | 12,844 | 12,054; 12,342; 12,454; 12,482; 12,530 | 13,666 |

2,469 of 4,360 flow predictions required a raw escape, versus all 4,360 for the zero control. Savings for the tested **strategy sums alone**: 1.68–6.15%, below the prespecified 10% gate in every snapshot. Do not implement this codec in the live arena. The two-byte-count columns include the retained uncompressed rows, a code per omitted value, four bytes per escape, and a 32-bit escape offset per 32 cells. They exclude the unchanged regret vector, layout/allocator costs and mutable update costs. This is neither a measured RSS reduction nor a checkpoint compression ratio. The zero predictor is a fixed control for the code format, not a general-purpose compressor.

[Per-checkpoint exact equality, buffer digests and byte counts](results-windows.json). Windows diagnostic, using the authenticated `omitted-values.npz` arrays from `flow_trial.py`. From the repository root, `python -B experiments/p1-improve-2026-11/average-flow-corrections-20261122/measure.py runs/p1-wave4-flow/windows runs/new-corrections.json`. No product or cloud changes. Revisit only with a materially different predictor or layout and an independent fixture; do not tune this code range on the same ten snapshots.
