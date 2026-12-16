# Wave 8 item 4 — literature notes (Luna)

Scope: primary-source facts on parametric piecewise-affine optima and backward induction under a fixed policy. This is literature research, not an independent experiment or validation of solver behavior.

## Sources and evidence

1. Ilan Adler and Renato D. C. Monteiro, “A Geometric View of Parametric Linear Programming,” *Algorithmica* 8 (1992), 161–176. Primary paper: <https://adler.ieor.berkeley.edu/ilans_pubs/parametric_lp_1992.pdf>. The paper concerns parametric linear programs and optimality intervals. It is relevant when an optimization problem has an LP representation and its parameter enters the specified LP data in the manner covered by the paper. Its result does not establish that an arbitrary solver's optimum is piecewise affine in a pot/cap parameter; that requires showing the game formulation and feasible regions meet those hypotheses. Source-reader PDF extraction did not expose page text, so no theorem number or finer claim is asserted here.

2. Nicolas Gast, “Markov Decision Processes and Bellman Equations,” Lecture Notes, Part I, November 2026, §2.1–2.2, pp. 4–5: <https://gast.gitlabpages.inria.fr/teaching/part1_mdp_bellman.pdf>. The notes define finite-horizon policy evaluation by terminal initialization and a backward recursion. Their Theorem 2.1 states that maximizing the one-step reward plus expected next optimal value at each state/time yields the supremum over history-dependent policies; a deterministic Markov maximizing policy attains it. For a fixed policy, §2.1 instead averages over that policy's action probabilities, with no maximization. This supports backward induction as a computational principle under the finite MDP assumptions, not a poker-specific or cap-interpolation result.

## Distinctions and limits

- **Terminal interpolation:** If only terminal payoffs vary affinely with a scalar parameter and the policy and transition/reach weights remain fixed, expectation is linear, so the value of that fixed policy is affine in the parameter (and piecewise affine if terminal payoff itself is piecewise affine). This is a direct algebraic consequence, not a claim that an optimal policy remains fixed.
- **Optimal-value interpolation:** Taking a maximum over policy/action alternatives can change the optimizer at breakpoints. Even when each alternative's value is affine, the optimum is their upper envelope, generally piecewise affine rather than globally affine. The parametric-LP paper is conditional on its LP hypotheses; it does not license interpolation across unverified breakpoints.
- **Fixed-policy backward induction:** In a finite-horizon finite-state model, evaluate the supplied policy by the expectation recursion, backward from terminal values. Replacing expectation with maximization evaluates an optimal policy instead, which is a different quantity and may change decisions at every stage.
- **Exact versus numerical:** The affine/envelope statements above are exact mathematical statements under their stated assumptions. Floating-point implementation, approximate reaches/payoffs, and comparisons to finite-precision exports require numerical error bounds or empirical checks; neither cited source validates those implementation details.

## Inputs, source identity, commands, and observations

- Frozen instructions: `experiments/p1-improve-2026-11/cap-vector-sweep-20261122/protocol.md`, item 4; source file was read from the working tree. This task performed no solver run and changed no product code.
- Research commands: web search for primary parametric-LP literature and finite-horizon Bellman/backward-induction notes; opened both PDF URLs with the repository reader.
- Observations: Adler–Monteiro result surfaced as *Algorithmica* 8 (1992), 161–176; Gast notes identify §§2.1–2.2 and state fixed-policy recursion and optimal backward induction. Gast notes disclose they were AI-drafted and author-proofread; consequently used only for the explicitly stated elementary recursion/theorem, not as sole evidence for the parametric-LP claim.
- Hashes: source URLs are remote and no source files were downloaded, so local SHA-256 hashes are not available. No local source bytes are represented as immutable evidence.
- Limitations: primary source for parametric LP was identified but its PDF text extraction was unavailable; only bibliographic/abstract-level evidence was returned. The finite-horizon notes are lecture notes dated November 2026, not a peer-reviewed paper. No poker-specific formulation was checked, no computational experiment was conducted, and no independent experimental validation is claimed.
