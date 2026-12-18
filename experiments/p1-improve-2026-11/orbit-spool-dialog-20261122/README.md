# Disk-owned serial chart snapshot: local Windows

Both fixtures pass the local predeclared gates. This is a private feasibility prototype, not a product change, cross-platform result, or security certification.

The prototype streams the solution in 64 KiB chunks into a `create_new`, share-denying Windows delete-on-close temporary file, hashing the same bytes that are written. It rejects a digest mismatch before readiness, seeks the verified handle to zero, and moves that handle into the lazy solution reader. The member input is bounded to 1 MiB plus one validation byte and held in RAM. The source solution handle is explicitly closed before readiness. Only the private temporary handle is subsequently read. The initial attempt retained the source handle and failed the source replacement test with WinError 5; the corrected build closes it before the reported run. The result does not cover malicious privileged processes, filesystem violations, or unexpected termination other than Windows handle cleanup.

The exact same four dependent questions and complete answers were compared to the authenticated previous reference and the independent one-shot helper on each run. A warmup preceded five alternating pairs per board. The process affinity was logical CPU 2; local cache was warm and other activity uncontrolled. The one-shot control is the maximum of its four child lifetime peaks. Peaks are Windows kernel lifetime `PeakWorkingSetSize`, measured after exit. First and fourth include launch, hashing, writing, and setup; lifetime also includes process exit and temporary-file cleanup. The gate uses the more conservative lifetime ratio and lifetime peak ratio.

| Board | Arm | First ms | Fourth ms | Lifetime ms | Peak MiB | Temporary bytes |
|---|---|---:|---:|---:|---:|---:|
| Mono | one-shot | 29.02 | 115.73 | 115.73 | 22.60 | 0 |
| Mono | spool | 62.10 | 63.09 | 67.69 | 22.71 | 10,204,702 |
| Rainbow | one-shot | 56.00 | 211.52 | 211.52 | 51.02 | 0 |
| Rainbow | spool | 104.67 | 105.88 | 112.55 | 50.92 | 15,774,730 |

Median spool/one-shot lifetime ratios are 0.585 and 0.532; peak ratios are 1.005 and 0.998. The temporary byte counts are derived exactly from the authenticated input lengths: one monotonically written file per run, no truncation or other temporary files, not an OS disk-allocation measurement. RAM also contains the bounded member and parser/cache allocations, included in kernel peak.

For each board and each input, scratch replacement and deletion after readiness preserved all four exact answers; incorrect expected digests and modified input bytes exited nonzero with no readiness output. The temporary directory was checked empty after each success and each negative subprocess, including validation errors. Children were reaped. The previous reference answers and control binary were authenticated against their recorded SHA-256 values; source fixture digests are independently checked against the prior audit. The previous owned executable (`dbf504c7b9c8e339e66a8aaf85a0f303ff79e44495a07280202b933b6443c157`) and patch (`8a17de402a130453df665c665a0299bd40b5950cb40201a276c1dcc93be51d3c`) were separately checked. The prior private checkout and Cargo artifacts were reused as read-only inputs; their full contents were not independently authenticated in this experiment.

[Raw results](results-windows.json), SHA-256 `ca2a98402ef96bdeb68d0c5acd7f4951a1bae31b4be47273f89a92593716af0a`, contain full reference answers, question sequences, per-answer hashes, all pair timings, peaks, and negative outcomes. Prototype executable SHA-256 `d4bc00ecee4727094daad3f0aa1035230acb35ed75bc5e2851634c55db24c595`; control `5838e6f92a9395a4bf879cd40604c671d776424e0e5d2ca52ba95c951c7cc2dd`.

## Reproduction

Windows, Rust, Python/psutil, prior private `runs/p1-wave5-owned/checkout` and `target`, audited fixtures and control are required. With no `runs/p1-continuation/stop`, relocate any existing `runs/p1-wave6-spool` and result first. From the repository root:

```text
python -B experiments/p1-improve-2026-11/orbit-spool-dialog-20261122/build.py
python -B experiments/p1-improve-2026-11/orbit-spool-dialog-20261122/run.py
```

[build.py](build.py) is the reproducible local clone patch: it copies the prior owned experiment's private clone and Cargo target, applies the three exact source transformations, and builds only under this experiment's scratch directory. [relink.py](relink.py) was used after the initial source-handle failure; it only rebuilds the private helper. Both build and answer waits observe the stop sentinel. No cloud, workspace suite, shared product edits, or external publication was performed.
