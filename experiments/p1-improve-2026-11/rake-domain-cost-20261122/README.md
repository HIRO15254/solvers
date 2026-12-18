# Cost of a paid river cap-domain certificate

The certificate took **100.19 ms vs 225.08 ms** for all 101 caps (2.25× speedup), but **51.61 ms vs 25.11 ms** for cap 330 alone (2.06× slower). Both arms started one fresh native process per batch. Direct DCFR exited each independent solve at the requested 0.1% cadence; the certificate paid for a new cap-299 donor, four full-BR endpoints, two checked interior caps, all target identities, and file write/readback. No policy was imported. This compares two request sizes on one fixed river, not a break-even estimate, a default recommendation, or acceptance evidence.

| Requests | Direct DCFR wall (ms) | Paid certificate wall (ms) | Paired direct / certificate | Startup control median (ms) |
|---|---:|---:|---:|---:|
| Cap 330 | 25.04 / 26.57 / 25.11 | 53.00 / 51.61 / 50.86 | 0.472 / 0.515 / 0.494 | 12.47 |
| Caps 300–400, inclusive | 236.02 / 225.08 / 224.36 | 103.83 / 99.98 / 100.19 | 2.273 / 2.251 / 2.239 | 11.93 |

Three alternating pairs after one warm-up for each arm and workload, one logical CPU (7) and one Rayon worker on Windows 11 / Intel i7-10700KF. The table is in pair order, not execution order within a pair. No OS-cache flush. Wall ends at process exit and receipt capture after the native process wrote and decoded the entire answer bundle. Independent validation is outside the wall for **both** arms. The startup control does no work and does not build the one-thread pool. Median native entry-to-readback times were 10.67/36.65 ms (direct/certificate) for cap 330 and 210.22/86.01 ms for 101 caps. Wall minus native internal time includes process creation, exit, pipe capture, and receipt parse; it is not subtracted in the comparison.

For 101 caps, direct stock training and both-seat checks took medians of 93.90 and 30.53 ms, respectively; preparation and identity took 48.47 ms, tree build and geometry 7.68 ms. The paid donor took 17.41 ms (2,150 iterations); four exact-basis endpoints 6.95 ms and two interiors 3.78 ms. Checking input identities and delivering target references took 49.60 ms in the certificate workload. Median native serialization and readback together took 19.90 ms direct vs 7.58 ms certificate. These are separately computed stage medians and do not exactly sum to median wall.

Both arms used the same JSON schema and per-cap input identity, full behavioral strategy references, board/range/tree coordinates, and numerical certificates. The full direct arm wrote 101 policies and the certified arm referenced one shared policy, not a claim of identical equilibria or best responses. Representative paired files were 1,281,936 and 66,131 bytes. All 101 caps certified by parity chord; zero direct donor evaluations of uncovered requests and zero fallback solves. The largest family chord bound was 0.087809% of gross pot. The cap-299 donor had half NashConv 0.000894%; direct stopped at iteration 160 for cap 330 and 140–230 across the family.

Independent integer settlement and full original-game f64 evaluation verified **202 distinct target/policy pairs** across both arms, plus the cap-299 donor, with stock iteration-zero readback. Across all warm and measured deliveries, the worst original half NashConv was **0.099969%** (direct, cap 367) and **0.0878085%** (certificate, cap 400). The audit recomputed all 1,636 earlier direct cadences: none qualified. Cap 367 used the prespecified online f64 threshold-band check. Maximum stock/f64 disagreement across EV, BR and gain was 2.26e−7 BB. The oracle found uncapped withholding breakpoints of 300, 600, 1050 and 1900 chips, none interior to the two parity intervals. The common offline audit took 39.09 s; it is not included in either arm.

Maximum native working sets (including warm-ups) were **6.84/8.93 MiB** for singleton and **11.27/9.09 MiB** for family (direct/certificate). The one-workload-process scope includes all its threads; the workload had no child processes. The separate Python launcher peaked at 34.40 MiB. At least 13.9 GiB of physical memory was available at each pair start. Runtime was under a Windows job cap on total committed memory (1 GiB) with an additional 512 MiB workload working-set stop.

## Reproduce and retrieve

[Preregistered method](protocol.md) · [Windows evidence and audit](results-windows.json). Reuse the authenticated archived stock release link inputs from the preceding [bridge reproduction](../river-rake-certificate-20261122/README.md#reproduce); no shared build output is written. Python 3.13 with psutil and NumPy, and the archived Windows Rust toolchain/link dependencies. Run from repo root with a fresh subdirectory:

```sh
base=experiments/p1-improve-2026-11/rake-domain-cost-20261122
scratch=runs/p1-wave4-domain-cost/reproduce
python -B "$base/run.py" build --scratch "$scratch"
python -B "$base/run.py" measure --scratch "$scratch"
python -B "$base/audit.py" --scratch "$scratch" --results "$base/repro-windows.json"
```

The captured executable uses historical stock `4d15a79a628056db579bec0f926b005070a9b4da`; its SHA-256 starts `4eb8a178ead5d10e`. The evidence records the full build command, archive/toolchain/library/source/input hashes, all measured trials and receipts, and per-cap quality. The 16 exact delivered bundles, including warm-ups, and offline stock replay inputs are available locally under `runs/p1-wave4-domain-cost/verified/`. The compact evidence contains per-bundle size, path and SHA-256; it is not a copy of those bundles. No AWS or product changes.
