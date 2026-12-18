# Exact river interaction protocol

Frozen before evaluating any policy crosses. Use only the previous Windows scratch exports and their committed-evidence hashes, in order: `prior-flush`, `capped`, `near-cap`, `strong`, `showdown-cap`, `thin-call`. No new game or parameter search. `prior-flush` and `capped` are positive controls: expect a common positive scale of 1 on the panel (prior whole-game constant-total certificate). The four others have no assumed outcome. Genuine cash boards/ranges/menus are those in the [preceding protocol](../river-rake-certificate-20261122/protocol.md).

Each seat gets these eight complete deterministic policies; the policy order is the table order. At any of its public decision histories, compute the action from that history's stock menu and only the player's two private cards. “First” and “last” are positions among aggression actions (`bet …`, `raise to …`) in stock menu order, not a size rule. In (call)/(fold) cases fall back to `check` when no wager is owed; for completeness fall back to the other passive action if a preferred one is absent, then to the first legal menu entry. The current fixed menus all have the applicable fallback.

| Policy | First choice when applicable | Otherwise |
|---|---|---|
| `check-call` | `check` or `call` | passive fallback |
| `check-fold` | `check` or `fold` | passive fallback |
| `first-aggression` | first aggression | check/call |
| `last-aggression` | last aggression | check/fold |
| `ace-first` | first aggression with any ace | check/call |
| `pair-last` | last aggression with a pocket pair | check/fold |
| `suited-first` | first aggression with suited hole cards | check/fold |
| `broadway-last` | last aggression with both ranks T through A | check/call |

Evaluate every one of the 8×8 policy profiles; do not prune duplicate induced outcomes. Loop over compatible private pairs, walk the public tree under the two policies, and account for both actual stock integer-chip utilities. Use exact binary f32 weights (read back from their exact f64 promotions, require f32 roundtrip), restricted to disjoint cards and normalized by the **exact** compatible mass. The stock f64 normalizer is an external cross-check, not the denominator in the exact computation. Keep raw utilities and treat the stock cash EV offsets separately. No public chance exists. Bounds: 128 nodes and 500,000 scalar terminal cells, eight policies per seat, one pinned logical CPU, one native worker and BLAS thread. No Cargo build, cloud, or timing comparison.

For each ordered rectangle with row indices `r<r'` and column indices `c<c'`, compute `d_i = U_i[r,c] − U_i[r,c'] − U_i[r',c] + U_i[r',c']` exactly. To pass the panel require one positive rational `lambda` with `d0 + lambda*d1 = 0` on every rectangle. An identically zero contrast imposes no constraint; `d1=0, d0!=0` or a ratio `−d0/d1<=0` is immediately impossible. Two distinct positive ratios also suffice to reject. Retain the first impossible equality and/or the first pair of different positive scales in lexicographic index order; for a consistent panel retain the first informative rectangle. Passing a finite panel alone cannot establish full-game equivalence.

Positive mathematical control: matching pennies `Z=[[1,-1],[-1,1]]`; use `U0=Z + [0,3]` repeated across rows and `U1=−2 Z + [0,8]` repeated across columns. Require a varying total, exact full-matrix `lambda=1/2`, and verify that undoing the shifts recovers `(Z,-Z)`. Require that the unshifted difference proxy reverses OOP's strict preference in column 1 (zero-indexed). Negative control: `U0=Z`, `U1=Z`, whose single rectangle requires `lambda=-1`.

Verify f64 EVs against the prior independent original-game verifier for all 64 cells of each stock panel within `1e−10 BB`; use its cash settlement and payoff checks as well. Additionally use the existing native bridge (if supplied) on the prespecified `(ace-first, pair-last)` profile for every case, game-hash bound and iteration zero, native/independent tolerance `5e−6 BB`. Require exact canonical export hashes, normalized config hash and per-seat utility hashes against the preceding evidence, as applicable. Keep the CLI, binary/source identities, exact denominators and witnesses with both seats' raw expected-chip matrices, and only modest derived evidence (not raw game exports).
