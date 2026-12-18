# Held-out weighted river: paid cap-family delivery

[Preregistered item 1](../weighted-domains-20261122/protocol.md) · [Previous cost experiment](../rake-domain-cost-20261122/README.md).

**Only the 101-cap batch passed the local gate.** Paid certification took 94.13 ms versus 118.54 ms for independent stock DCFR, with a paired median wall ratio of 0.794 and a peak working-set ratio of 0.862. Singleton and stride-10 were slower. [Full Windows evidence](results-windows.json) includes all 24 readback receipts, per-cap both-seat BR, and the frozen provenance.

| Requests | Direct wall (ms, three pairs) | Certificate wall (ms, same pairs) | Paired median wall ratio | Peak native working set, direct → certificate (MiB) | Gate |
|---|---:|---:|---:|---:|---|
| Cap 750 only | 23.41 / 22.61 / 21.69 | 28.57 / 27.83 / 29.24 | 1.230 | 6.84 → 7.34 | Fail: wall |
| Caps 700–800, stride 10 | 31.65 / 37.96 / 32.02 | 40.81 / 40.16 / 41.05 | 1.282 | 7.22 → 8.09 | Fail: wall and RAM |
| All 101 integer caps | 116.68 / 118.54 / 119.10 | 95.17 / 94.13 / 93.90 | 0.794 | 9.88 → 8.51 | Pass |

Wall is in pair order, not execution order. Warm-ups are excluded from paired wall and included in native peak. The gate requires every answer to qualify, wall ratio ≤0.90 and RAM ratio ≤1.10. The launcher high-water mark was 32.64 MiB, separate from the workload. At least 13.37 GiB of physical memory was available at pair start.

## Original-game validation

Native full bundle readback and independent f64 evaluation qualified all **904 delivered answers**, representing **202 distinct cap/policy pairs**. Every transferred donor was scored on the target's original stock game, with no zero-sum proxy. The largest original half NashConv was **0.09394265%** of gross pot for direct (cap 705) and **0.04434406%** for transfer (cap 700); the largest chord bound was **0.04434439%**. Each certificate batch delivered the same freshly solved donor policy throughout. **Zero fallbacks** were needed in these workloads; their cost would be charged within the certificate arm, but these measurements do not establish performance with fallback.

Independent integer settlement included private-hand rank, blocker compatibility, fold/uncalled-bet returns and odd-chip ties. It checked 1,142,100 interior payoff entries against the corresponding parity chord, and replayed all 101 stock target identities at iteration zero with both delivered policies. The maximum stock/f64 difference across both seats' EV, BR and gains was 1.19e−7 BB; the largest readback probability delta was 5.96e−8. Direct first qualifying cadences were 50–70 iterations; the cap-750 donor took 800 iterations and reached 0.000992624%. The audit confirmed 492 earlier threshold checks (direct/donor overlap at cap 750) and took 10.41 s outside both timed arms.

Median 101-cap stage costs: direct paid 48.01 ms for target preparation and identity, 6.14 ms for tree build, 19.47 ms for CFR and 6.70 ms for both-seat cadence checks. Certificate paid 6.28 ms for the donor, 15.99 ms for the endpoint/control panel, and 49.82 ms delivering targets (including 46.38 ms for target preparation and identity). Bundle write plus full readback stage medians were 2.90 + 11.41 ms direct and 0.67 + 6.89 ms certificate. Representative native bundles were 787,173 and 63,159 bytes. Stage medians do not sum exactly to wall.

This is a one-board, local Windows result with cap as the only varying input, fixed weighted private deals and no public chance. Neither an equilibrium guarantee nor a product/acceptance speed claim follows. Timing includes newer local native helper code linked against the archived stock implementation, not a fresh build of current product source. The result says nothing about untested batch sizes, other rake rates or other boards.

## Stock fixture and gate

Use the double-paired `Qd Qs 9c 9h 4d` fixture, preserving both weighted ranges, prior contributions and river stack. The only changes to [`paired.toml`](../river-sequence-lp-20261122/paired.toml) are a single 75% river first bet instead of the 50%/125% menu, and 5% flop-dealt rake rounded down to one chip with the specified cap. All-in remains the sole raise. Pot: 6 BB (6,000 chips). The locked fixture and protocol are authenticated before use. At each of the two 75% bet-call terminals the stock sum of the two payoff grids shows 749, 750, 750 chips withheld at caps 749, 750, 751; no cap or fixture was adjusted after the gate. There are 25 OOP and 27 IP hands, 600 legal ordered private deals (44 ties), and 15 public nodes. The cap-750 donor is **not** constant sum.

## What was timed

One fresh native process per arm per batch. Stock direct DCFR starts with a fresh f32 arena at every cap and stops at its first qualifying 10-iteration cadence. The certificate arm pays to train one fresh cap-750 donor to ≤0.001% of gross pot before considering scope-specific parity intervals. The singleton only needs the donor; stride 10 needs the even intervals `[700,750]` and `[750,800]`; the full family also needs the odd intervals `[701,749]` and `[751,799]`. At nondegenerate intervals, the run pays for exact endpoint BR and a parity-aligned interior control; cap 750's verified donor score is reused, not retrained. On each interval and fixed parity, each stock terminal utility is affine in cap, including ties with integer odd-chip allocation. The fixed-policy EV is affine and unrestricted own-hand BR is a maximum of affine values. Interpolating endpoint gains separately for both seats therefore gives an upper bound. No extrapolation or use of an exact target donor BR to evade a nonqualifying bound: a failed bound goes straight to paid stock DCFR in the same process.

Both arms pay for target input identities, complete two-seat policies, and a serialized JSON bundle that the native process opens, decodes and checks before returning a receipt. Timing extends to process exit and receipt decode; the independent audit is outside the clock in both arms. One warm-up per arm per scope, then three alternating pairs. CPU 7, one Rayon worker, Windows job committed-memory ceiling 1 GiB (including launcher and descendants) and a 512 MiB working-set guard; native process high-water mark is the RAM metric. No OS-cache flush or startup subtraction.

## Reproduce

Run from the repository root on Windows with Python 3.13, NumPy, psutil and the archived MSVC Rust toolchain. Use the read-only authenticated archive, Cargo artifact log, stock release libraries, and stock payout executable from the [prior run](../rake-domain-cost-20261122/README.md#reproduce). The campaign protocol's parent and the **linked product** revision are distinct: the latter is `4d15a79a628056db579bec0f926b005070a9b4da`. The scripts verify the archive commit, tracked source and fixture hashes, Rust version, direct link libraries and binary. No workspace build/test, product edits or link outputs in the prior scratch directories.

```sh
exp=experiments/p1-improve-2026-11/paired-cap-cost-20261122
scratch=runs/p1-wave5-paired/reproduce
python -B "$exp/run.py" stage --scratch "$scratch"
python -B "$exp/run.py" build --scratch "$scratch"
python -B "$exp/run.py" measure --scratch "$scratch"
python -B "$exp/audit.py" --scratch "$scratch" --results "$exp/repro-windows.json" --compact
```

The phases check `runs/p1-continuation/stop` before launch and during running work; do not remove the stop file to continue. Use a new scratch child per reproduction. `--compact` keeps one deduplicated, decoded policy archive and the gate/build/timing provenance, not individual redundant answer files. Omit it if the exact emitted JSON bundles and executable are needed. The retained audit report ties the policy archive and every emitted answer bundle to its SHA-256 and identifies all targets per receipt. No cloud use, product recommendation, or extrapolation between the three workloads.
