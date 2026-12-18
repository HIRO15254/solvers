# Exact interaction witnesses for river rake

**All four previously exported varying-rake games rule out a zero-sum reduction by positive constant seat scaling and opponent-only additive terms.** Each has an exact 2×2 rectangle whose two seats' mixed contrasts have the same nonzero sign. Each also has two rectangles requiring distinct positive scales. This is stronger than finding nonconstant terminal totals and does not depend on the proxy's measured regret.

## Test

Let `A(i,j)` and `B(i,j)` be each seat's actual expected stock utility for a pair of complete legal deterministic policies. A reduction of the specified form would have zero sum after transforming the payoffs to `A(i,j) − f(j)` and `λ B(i,j) − g(i)`, for one `λ > 0` (normalize away the first seat's positive scale). Both transformations preserve each seat's best responses against a frozen opponent. In a rectangle with rows `i,i′` and columns `j,j′`, let `d` be the contrast `(+ −; − +)`. Opponent-only terms cancel, so `dA + λ dB = 0` must hold exactly. Any same-sign nonzero pair, any `dA ≠ 0` with `dB = 0`, or two inconsistent required scales refute the reduction for the full game, because all four policy profiles in a witness are legal full-game strategies.

Conversely, if **every** rectangle has zero contrast for `C = A + λB`, then `C(i,j) = C(i₀,j) + C(i,j₀) − C(i₀,j₀)`; take the two row/column terms as `f` and `g`. This proves sufficiency on a complete normal form, not on the finite poker panel alone. We do not enumerate all pure strategies or all affine directions in the poker games.

The [frozen protocol](protocol.md) defines eight policies per seat, including check/call, check/fold, first/last aggression, and four own-hand predicates. An action is chosen once per own hand and public history, not once per hidden opponent hand. The enumerator excludes physical collisions and walks one terminal for each compatible pair. It converts the exact promoted f32 weights to integer numerators over powers of two, computes the two weighted integer-chip sums, and divides by the exact compatible mass. Offsets are added only when comparing reported EV; they cancel in every rectangle. The positive/negative tests use original, independently written integer and rational arithmetic in Python's standard library; NumPy is only needed for the existing f64 cross-check. No third-party implementation was ported.

## Observations

All 64 policy profiles and 784 rectangles per game were evaluated, with no search or changes to the prespecified policies. See [results-windows.json](results-windows.json) for both raw expected-chip matrices, both exact contrasts, and all four policies of each saved witness. Fractions are JSON strings; a stored scale of `null` on a witness means `dB = 0`, not a numerical failure.

| Game | Panel outcome | Zero / impossible / positive-scale rectangles | Distinct positive scales |
|---|---|---:|---:|
| Prior flush (zero rake) | Consistent, λ = 1 | 11 / 0 / 773 | 1 |
| Saturated cap | Consistent, λ = 1 | 11 / 0 / 773 | 1 |
| Near cap | Refuted | 11 / 1 / 772 | 523 |
| Strong rake | Refuted | 11 / 16 / 757 | 625 |
| Showdown-only cap | Refuted | 11 / 3 / 770 | 573 |
| Thin call | Refuted | 341 / 24 / 419 | 13 |

On **thin call**, cross OOP `(check-call, check-fold)` with IP `(check-call, first-aggression)`. The first column ties by construction: there is no bet to call or fold. Both contrasts are positive: `629146200/8178893` and `1824521700/8178893` raw chips. The required `λ = −2097154/6081739` is inadmissible. On the same OOP rows, changing IP's second policy to `suited-first` or `broadway-last` requires `28/29` or `10/9`, respectively. Thus even restricting attention to the feasible-looking positive scales cannot work. The other varying games likewise have both types of witness. The zero-rake and saturated cases have a whole-game certificate from the [preceding terminal audit](../river-rake-certificate-20261122/README.md), not from their finite panel.

### Why subtracting the utilities is different

The positive mathematical control adds only opponent-dependent terms to scaled matching pennies. Raw payoffs are `A=[[1,2],[-1,4]]` and `B=[[-2,2],[10,6]]`, with totals `−1, 4, 9, 10`. Its complete normal form has contrasts `(4,−8)`. Subtract the IP-dependent columns `(0,3)` from A and the OOP-dependent rows `(0,8)` from B, and then scale B by `1/2`: the result is exactly matching pennies and its negative. In the raw difference proxy, OOP's second column becomes `(0,−1)` instead of `(−1,1)`, reversing OOP's strict preference. So `(A−B)/2` is **not** generally the correctly shifted zero-sum equivalent even when one exists. The negative mathematical control `A=B=[[1,−1],[−1,1]]` requires `λ=−1` and correctly fails. In the saturated and zero-rake games the constant total does make the proxy equivalent up to an additive constant. For the four refuted games there is no equivalent payoff of the tested form to recover.

## Reproduce from existing stock exports

```sh
base=experiments/p1-improve-2026-11/river-rake-interactions-20261122
scratch=runs/p1-river-rake-certificate-win
python -B "$base/run.py" --scratch "$scratch" \
  --stock-bridge "$scratch/river_rake_certificate.exe" \
  --results runs/river-rake-interactions-reproduce.json
```

Use Python 3.12+ and NumPy. The CLI supports Linux and Windows, selects one permitted logical CPU (`--cpu N` overrides the default), sets numeric libraries to one thread, and needs no Cargo build. `--stock-bridge` is optional for f64-only replays or running from exported data on another host; the measured Windows run supplied the existing hash-matched native bridge, using one worker. In the saved run, all **384** profiles agreed with the prior original-game f64 EV traversal within **1.78e−15 BB** across both seats. On each game the same predetermined `(ace-first, pair-last)` policy was additionally scored by the existing native bridge at iteration zero; maximum error was **1.11e−7 BB**. Exact decisions use no floating tolerance. The JSON includes the archived source revision and archive hash, stock export/config/utility hashes, action and exact payoff panel digests, dyadic mass, and replay errors. Full stock exports are the preceding scratch artifacts, not duplicated here.

**Scope:** these six fixed unmerged cash rivers, their actual finite supports and menus, and the specified positive-affine normal-form equivalence. Refutation says nothing about other rake configurations, different transformations that might preserve only some equilibria, or a general-sum solver's convergence.
