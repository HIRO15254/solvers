"""Postflop menus of the N4 size bracket, for `p1_leaf.py --local-menus`.

(1,1) is the committed `raise` menu. "m" adds the bet sizes 33% and 75% to the 50% bet; the raise sizes and
the aggression caps are the same in every menu, so the (1,1) tree sits inside each larger tree. In the name
`n4-ab`, a is the bet menu of the out-of-position player and b that of the in-position player. The `n4f-`
menus add the sizes on the flop only.
"""
ONE = "flop, turn, river { replace bet [50%, a] replace raise [50%, 100%, a] }"
MANY = "replace bet [33%, 50%, 75%, a]"
# Fallback where three sizes do not fit: 50% and 33% (33% moved the KPI more than 75% in Phase 5, 3bet band and
# all bands of results/phase5/menu/K1-menus.md).
TWO = "replace bet [33%, 50%, a]"
MENUS = {
    "n4-11": (ONE, 2),
    "n4-m1": (ONE + "\nflop, turn, river when !in_position { " + MANY + " }", 2),
    "n4-1m": (ONE + "\nflop, turn, river when in_position { " + MANY + " }", 2),
    "n4-mm": ("flop, turn, river { " + MANY + " replace raise [50%, 100%, a] }", 2),
    "n4f-m1": (ONE + "\nflop when !in_position { " + MANY + " }", 2),
    "n4f-1m": (ONE + "\nflop when in_position { " + MANY + " }", 2),
    "n4f-mm": (ONE + "\nflop { " + MANY + " }", 2),
    "n42-m1": (ONE + "\nflop, turn, river when !in_position { " + TWO + " }", 2),
    "n42-1m": (ONE + "\nflop, turn, river when in_position { " + TWO + " }", 2),
    "n42-mm": (ONE + "\nflop, turn, river { " + TWO + " }", 2),
    "n42f-m1": (ONE + "\nflop when !in_position { " + TWO + " }", 2),
    "n42f-1m": (ONE + "\nflop when in_position { " + TWO + " }", 2),
    "n42f-mm": (ONE + "\nflop { " + TWO + " }", 2),
}
