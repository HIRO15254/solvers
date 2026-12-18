# Owned-input serial dialog: local Windows experiment

**Rejected on both fixtures:** fourth-answer wall time passes the <=0.80 gate, but whole-process peak working set exceeds the <=1.10 gate. This is a feasibility experiment, not a production security claim or another-OS timing result. No product source was modified.

The private archived helper reads each source path once into owned bytes, compares each byte buffer to its independently trusted SHA-256 from the prior literal audit, and only then parses. The patched private `SolReader` retains the exact owned solution buffer in a `Cursor`, including for later lazy chunk reads; the member parser consumes the verified owned member bytes. The readiness message follows verification, parsing and construction. No original input path is reopened afterward. The digest identifies expected content, not an endpoint, pathname, or OS file identity. Fixture files must remain available for the initial read; concurrent changes are rejected unless the bytes actually ingested have the expected digest. The expected digests are taken from the previous audit, not computed from the input and then trusted.

## Measurements

Five alternating paired runs after one warmup per fixture; all full answers and dependent questions matched the prior audited one-shot helper on every pair. Logical CPU 2, one helper thread, warm local OS cache. First and total include process launch; owned setup is launch through decoded readiness and includes both full SHA-256 digests, snapshot creation and parsing. Total ends after the fourth decoded chart. One-shot peak is the maximum Windows kernel lifetime `PeakWorkingSetSize` of its four independently spawned children; owned peak is the corresponding lifetime peak of its one child, collected after exit. Times and peaks below are medians; medians of total and peak are divided, not medians of per-pair ratios.

| Fixture | Arm | Setup ms | First ms | Next three ms | Total ms | Peak MiB |
|---|---|---:|---:|---|---:|---:|
| Mono | one-shot | — | 28.082 | 27.910, 28.061, 27.644 | 112.398 | 22.609 |
| Mono | owned | 55.124 | 57.797 | 0.367, 0.314, 0.315 | 58.787 | 32.191 |
| Rainbow | one-shot | — | 48.235 | 51.824, 50.448, 51.125 | 205.606 | 51.000 |
| Rainbow | owned | 90.950 | 93.198 | 0.345, 0.321, 0.316 | 94.401 | 65.875 |

Owned/one-shot total ratios are 0.5230 and 0.4591; peak ratios are 1.4238 and 1.2917. Both fail the predeclared peak criterion. The control is the prior independently built pinned one-shot executable, not the patched loader; the private helper was built with the same helper optimization flags but a private fresh Cargo target. Timings are local and other activity was uncontrolled.

## Invariants and evidence

For each fixture, after readiness, independently replacing and deleting each scratch source file left all four decoded responses exactly equal to the one-shot reference, and each helper exited successfully. Separately, an incorrect expected digest and modified source bytes were tested for each input: every case exited 1 with empty stdout before readiness or any answer. These tests do not claim protection against a compromised process, malicious expected digest, or a broken SHA-256 assumption. All children are reaped on normal and error paths; the build and dialog wait observe `runs/p1-continuation/stop`.

The [compact raw results](results-windows.json) contain every timed question, canonical SHA-256 per full answer, a complete reference answer set, all timings and negative tests. SHA-256: `bac622908fb5635a86e57854e307c07cc46567a968a94e5e087933a3e4947563`. Helper binary SHA-256 `dbf504c7b9c8e339e66a8aaf85a0f303ff79e44495a07280202b933b6443c157`, control `5838e6f92a9395a4bf879cd40604c671d776424e0e5d2ca52ba95c951c7cc2dd`, patch `8a17de402a130453df665c665a0299bd40b5950cb40201a276c1dcc93be51d3c`. The source revision is `65e899d9290f896b05257b071b07d91dea447e47`; the source and fixture audit is `../orbit-path-lookup-20261122/results-windows.json`. The existing physical replay audit is provenance, not a new BR calculation here.

## Reproduction

Requires Windows, Python with psutil, Rust, Git, `patch`, the prior audited fixture files and control executable described in `../orbit-dialog-lease-20261122/README.md`, and sufficient free disk for a private release Cargo target. The measurement machine had 46 GiB free disk and 14.3 GB available memory before the build. From the repository root, with no stop sentinel, and after relocating any existing `runs/p1-wave5-owned/checkout` and `results-windows.json`:

```
python -B experiments/p1-improve-2026-11/orbit-owned-dialog-20261122/prepare.py
python -B experiments/p1-improve-2026-11/orbit-owned-dialog-20261122/run.py
```

`prepare.py` archives the pinned Git revision to the private scratch directory, applies [owned.patch](owned.patch), builds with private Cargo target `-j2`, and invokes [build_helper.py](build_helper.py). [run.py](run.py) validates fixture hashes against the preexisting audit and runs the tests and measurement. The private target, binaries and mutation copies are scratch-only; no cloud or workspace suite was run.
