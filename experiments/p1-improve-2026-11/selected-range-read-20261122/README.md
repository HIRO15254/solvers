# Selected answers from a delivered range bundle

Frozen wave-8 protocol item 2, start `90e79271`. This is a **consumer-only** experiment, not a solve or a total producer-plus-reader comparison. Both time gates failed on this Python implementation; neither scope establishes the requested speedup.

| Request | Flat wall, ms (three pairs) | Shared wall, ms (three pairs) | Median paired wall ratio | Maximum paired peak ratio | Gate |
|---|---|---|---:|---:|---|
| Last answer | 86.822, 85.009, 82.863 | 82.939, 95.216, 86.765 | 1.0471 | 0.9737 | fail (time) |
| All 32, reverse | 142.650, 138.334, 145.941 | 137.862, 129.819, 135.256 | 0.9384 | 0.8870 | fail (time) |

The thresholds are median paired shared/flat wall ≤0.90 and maximum paired Windows peak-working-set ratio ≤1.10. Raw warmup and pair measurements, exact child commands, input and program hashes, outputs, corruption results and environment are in [results-windows.json](results-windows.json). CPU affinity 7 was inherited by every fresh child from the pinned runner. Wall starts immediately before process creation and ends after process exit and pipe collection; it includes whole-file authentication, requested decoding, canonical JSON output, closure, reopen and comparison. Windows `K32GetProcessMemoryInfo` supplies each child's high-water working set after readback. Cache was not flushed; Python startup and JSON encode/decode contribute substantially. The 1 ms runner polling cadence also contributes to observed wall. This comparison does not establish results for a native implementation or other hardware.

## Inputs and correctness

The two pre-existing immutable wave-7 scratch artifacts are `runs/p1-wave7-shared/initial/32-pair1-full.bin` (906,444 bytes, SHA-256 `0872d1ae60c0c7cc3abb6c00dc0ea3f383833a781215837292c05863f52b5d21`) and `32-pair1-compact.bin` (30,781 bytes, SHA-256 `a5669a813dfd624a9cb54ba9fa1358c2a20e5abe5475928df8a4b7a68ce708c6`). They are ignored local scratch, not Git-backed artifacts; reproduction requires retaining or regenerating them to these exact digests. Construction, fixed 32 substitutions, source provenance, separate independent game scoring, and previous producer timings are documented in [wave 7](../shared-range-answer-20261122/README.md) and its `results-windows.json`. Its maximum reported EV/BR/gain error against the independent oracle was 1.33e-15 BB. Construction was completed before this experiment, and its cost is excluded here.

The independent `reader.py` does not import producer code or access donor files: each arm hashes its whole input against the supplied known digest before opening an output, constructs only the requested complete answers, emits deterministic sorted-key JSON, reopens it and compares both bytes and decoded values. Flat must walk variable-length records to build offsets, but does not construct unrequested answers. Shared reconstructs the requested policy rows and support using the embedded donor and substitution. Each warmup and measured pair emitted identical canonical SHA-256 across arms: last `c6eef5ab4ea53c24699c4127bb86b553f1aedba68a3799f7a8eb9dab50a4f203`; reverse `c211b76b8f9b89824f25370d14e6d43a4254bdafec11c87d6f4119e2c85609cb`. A separate invocation of the prior Python decoder decoded both original files and confirmed equality of all 32 answers; the emitted last and reverse answers matched that independently implemented decoder. A one-byte alteration of each input was rejected with SHA-256 mismatch and no output file. This is an integrity check against known bytes, not a general adversarial-format security assessment.

## Commands

Run from repository root on Windows with Python 3.13 and `psutil`, with the two original wave-7 files available and no `runs/p1-continuation/stop` sentinel:

```text
python -B experiments/p1-improve-2026-11/selected-range-read-20261122/run.py
```

The runner checks the sentinel before each child and during execution, pins itself to CPU 7, uses one warmup and three alternating fresh pairs per scope, and writes local outputs under `runs/p1-wave8-terra-selected/`. The separate decoder comparison was run with a Python `importlib` load of `shared-range-answer-20261122/literal_range.py`, using `decode()` and the corresponding pair-1 receipts from its `results-windows.json`; both full decoded lists were equal, and the selected flat JSON matched the final element and the reversed list respectively. No product code, public format, or shared build target was changed.
