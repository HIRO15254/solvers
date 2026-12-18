#!/usr/bin/env python3
"""Postflop rules of the e tree (the user's choice of 2026-12-06).

Every bet and raise menu offers `e` (the size that puts the stacks in over the remaining streets) and all-in.
Where that `e` is above 100% of the pot, 50% is offered too. A street holds at most two aggressions, as in the
50% tree.

With n streets left (flop 3, turn 2, river 1) and stack-to-pot ratio S, `e` bets ((1 + 2S)^(1/n) - 1) / 2 of
the pot, so it is above 100% exactly when S > (3^n - 1) / 2: flop 13, turn 4, river 1.
A raise is measured, like the `50%` raise, on the pot after calling. Facing one bet, that pot is
pot * (1 + facing_pct / 100), so the stack-to-pot ratio after calling is spr / (1 + facing_pct / 100). The rules
have no arithmetic, so the raise test is written per facing_pct bucket of WIDTH points with the bucket's middle;
the threshold is then off by at most WIDTH / 2 percent of the pot after calling.

usage: python e_tree.py   (prints the rules)
"""

STREETS = (("flop", 3), ("turn", 2), ("river", 1))
WIDTH = 5
CAP = "flop, turn, river when aggressions >= 2 { remove raise }"


def threshold(n):
    """The stack-to-pot ratio above which `e` exceeds 100% of the pot with n streets left."""
    return (3 ** n - 1) / 2


def script():
    out = ["flop, turn, river { replace bet [e, a] replace raise [e, a] }"]
    for street, n in STREETS:
        k = threshold(n)
        out.append(f"{street} when unopened && spr > {k:g} {{ replace bet [50%, e, a] }}")
        for lo in range(0, 100, WIDTH):
            mid = (lo + WIDTH / 2) / 100
            out.append(f"{street} when facing_pct >= {lo} && facing_pct < {lo + WIDTH} && spr > {k * (1 + mid):.4g} "
                       "{ replace raise [50%, e, a] }")
    out.append(CAP)
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    print(script(), end="")
