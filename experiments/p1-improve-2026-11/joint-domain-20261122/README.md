# Simultaneous changes to cap and both private ranges

On the same river and **supplied** cap-330 repaired profile as the [private-mass experiment](../weighted-domains-20261122/README.md), the four corners of two independent weight intervals at each of four cap endpoints bound the entire continuous weight box × 101 integer caps at **0.078495% pot** (`NashConv/2`). This is not the cap-299 donor of the earlier cap-only experiment. See the [preregistered scope](../range-cache-20261122/protocol.md), [driver](joint.py) and [505 direct comparisons](results-windows.json).

For a fixed full pure response at one seat, subtract the fixed policy payoff before normalizing: each legal deal contributes a product of the two weights and an action-history-dependent payoff difference. That numerator is affine in each of the three coordinates separately when cap parity is fixed and no terminal withholding breakpoint is crossed. Its corner interpolation is exact. Maximizing over responses *after* interpolation is bounded above by interpolating the independently maximized numerators. Divide by the interpolated **compatible** deal mass, which is positive and cap-independent. Thus each seat's normalized corner weights are nonnegative and sum to one. This holds for the actual (non-constant-sum) settlement; no opposite-seat payoff inferred. Add 1e−9 BB per seat for numerical comparison; this is an f64 audit, not interval arithmetic.

The first OOP/IP combos are `4h4d`/`5c3c`. Their weights vary from 63/64 of their source values to the source values (parsed f32 endpoints). All other ranges and the policy stay fixed. Stock terminal withholding breakpoints were 300, 600, 1,050 and 1,900 chips; the local parity intervals are [300,400] and [301,399]. Every cap's stock original integer payoffs were independently settled; each non-endpoint tensor matched its parity chord exactly. Each cap's four corners and (3,11) underwent full independent BR for both seats. At caps 317 and 378 the interior weights and profile were also replayed in stock at iteration zero; the evidence includes the individual EV, BR and gain comparisons. Audit from authentication through 505 checks: 4.70 s; Python peak 50.2 MiB excluding native child. Neither is a speed comparison. At 0.05% the same global bound certified **0/505** although **384/505** actually passed. An upper bound above threshold means unknown, not an invalid strategy.

From repo root on Windows with the [authenticated archived bridge and donor](../weighted-domains-20261122/README.md#reproduction-and-limits), using fresh scratch/output:

```sh
p=experiments/p1-improve-2026-11/joint-domain-20261122
python -B "$p/joint.py" runs/new-joint runs/new-joint/result.json
```

## Paying for decisions at the tighter threshold

The [follow-on protocol](delivery-protocol.md) used that failure to select a donor-centred subdivision. This time the question was whether the supplied policy passed **0.05%** for each of 505 specific requests. Splitting the even interval at 330 and the odd one at 329 gave 24 exact vertices, 358 positive answers from bounds and 123 full evaluations for the unresolved requests. All 384 positive and 121 negative classifications agreed with direct full BR. The candidate **did not** report an interpolated value as an exact gain. All 1,730,736 reconstructed integer terminal entries matched the independent stock-export panel.

Median wall from fresh Python process to decoded receipt and exit: **566.65 ms direct, 410.56 ms subdivided**. Windows process peak **35.98 / 35.82 MiB**. Paired median ratios 0.725 / 0.996; both local gates passed. Vertex BR preparation took 11.86 ms median in the candidate. Each arm authenticated the supplied policy and source game, formed target utilities and weighted deal masses, and wrote/read all answers. Neither arm retrained the donor or received target scores. Same-fixture feasibility only: the 0.05% threshold was chosen after the first audit; no claim about arbitrary query mixes, fresh solves or production-native speed. [Driver](delivery.py) · [paired measurements](delivery-windows.json).

```sh
python -B "$p/delivery.py" runs/new-joint runs/new-delivery runs/new-delivery/result.json
```
