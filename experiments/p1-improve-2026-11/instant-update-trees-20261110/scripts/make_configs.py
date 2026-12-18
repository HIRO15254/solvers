"""Writes the N1b tree configs (run from the repository root)."""
from pathlib import Path

OUT = Path("experiments/p1-improve-2026-11/instant-update-trees-20261110/configs")

SRP_RANGES = '''BTN = "22+,A2s+,K2s+,Q5s+,J7s+,T7s+,97s+,86s+,75s+,65s,54s,A5o+,K9o+,Q9o+,J9o+,T9o"
BB = "99-22,AJs-A2s,KJs-K2s,Q4s+,J6s+,T6s+,96s+,85s+,74s+,64s+,53s+,43s,AJo-A2o,K8o+,Q9o+,J9o+,T8o+,98o"'''
BP3_RANGES = '''BTN = "JJ-55,AQs-A9s,A5s-A4s,KQs-KTs,QJs-QTs,JTs,T9s,98s,87s,76s,65s,AQo,KQo"
BB = "QQ+,AKs,AQs,A5s-A3s,KQs,K9s,QJs,76s,65s,AKo,AQo"'''
BP4_RANGES = '''BTN = "KK+,AKs,A5s-A4s,KQs,AKo"
BB = "QQ-TT,AKs-AQs,A5s,KQs,AKo"'''

SRP_LINE = "BTN r2.5, BB c"
BP3_LINE = "BTN r2.5, BB r11, BTN c"
BP4_LINE = "BTN r2.5, BB r11, BTN r24, BB c"
XX = " / BB x, BTN x"

FLOP1_SCRIPT = '''flop { replace bet [33%] }
turn, river { replace bet [75%] }
flop, turn, river { replace raise [3x] }
flop, turn, river when aggressions >= 2 { remove raise }'''
T11_FLOP2_TURN_SCRIPT = '''turn, river { replace bet [66%] }
turn, river { replace raise [3x] }
turn, river when aggressions >= 2 { remove raise }'''
TURN_SRP_SCRIPT = '''turn {
  when donk { remove bet }
  replace bet [50%, 75%]
  replace raise [50%]
  when aggressions >= 2 { replace raise [a] }
}
river {
  replace bet [50%, a]
  when in_position { replace bet [75%, a] }
  replace raise [a]
}'''
RIVER_SRP_SCRIPT = '''river {
  replace bet [50%, a]
  when in_position { replace bet [75%, a] }
  replace raise [a]
}'''
TURN_3BP_SCRIPT = '''turn {
  replace bet [33%, 75%]
  replace raise [a]
}
river {
  replace bet [33%, 75%, a]
  replace raise [a]
}
turn { when spr <= 1.5 { add bet [a] add raise [a] } }'''
RIVER_3BP_SCRIPT = '''river {
  replace bet [33%, 75%, a]
  replace raise [a]
}'''
TURN_4BP_SCRIPT = '''turn {
  replace bet [33%, a]
  replace raise [a]
}
river {
  replace bet [a]
  when spr > 1.5 { add bet [33%] }
  replace raise [a]
}'''

TEMPLATE = '''# {comment}
schema = "solvers.nlh/v1"

[table]
players = 6
stack = {stack}

[economics]
kind = "cash"

[economics.rake]
rate = 0.05
cap = 4

[spot]
line = "{line}"
board = "{board}"

[ranges]
{ranges}

[tree]
script = \'\'\'
{script}
\'\'\'

[solver.stop]
target = "0.1%pot"
'''

CONFIGS = {
    "flop1_jt8": ("Flop 1 size (../../configs/flop1.toml) on the board Jh Th 8c.",
                  100, SRP_LINE, "Jh Th 8c", SRP_RANGES, FLOP1_SCRIPT),
    "flop1_s25": ("Flop 1 size (../../configs/flop1.toml) with 25 BB stacks: a single-raised pot whose "
                  "stack-to-pot ratio is that of a 3-bet pot. A diagnostic, not a realistic spot.",
                  25, SRP_LINE, "Ks 7h 2d", SRP_RANGES, FLOP1_SCRIPT),
    "turn_3bp": ("The bundled flop_3bp.toml's ranges and turn/river tree, started on the turn after the "
                 "flop goes check-check.",
                 100, BP3_LINE + XX, "Ks 7h 2d 3c", BP3_RANGES, TURN_3BP_SCRIPT),
    "turn_4bp": ("The bundled flop_4bp.toml's ranges and turn/river tree, started on the turn after the "
                 "flop goes check-check.",
                 100, BP4_LINE + XX, "Ks 7h 2d 3c", BP4_RANGES, TURN_4BP_SCRIPT),
    "t11_turn_3bp": ("The 3-bet pot of ../../configs/t11_flop2.toml, started on the turn (2d) after the "
                     "flop goes check-check.",
                     100, BP3_LINE + XX, "Jh Th 8c 2d", BP3_RANGES, T11_FLOP2_TURN_SCRIPT),
    "river_srp": ("../../configs/turn_srp.toml started on the river (9s) after the turn goes check-check.",
                  100, SRP_LINE + XX + XX, "Ks 7h 2d 3c 9s", SRP_RANGES, RIVER_SRP_SCRIPT),
    "river_3bp": ("turn_3bp.toml started on the river (9s) after the turn goes check-check.",
                  100, BP3_LINE + XX + XX, "Ks 7h 2d 3c 9s", BP3_RANGES, RIVER_3BP_SCRIPT),
    "turn_srp_s25": ("../../configs/turn_srp.toml with 25 BB stacks: a single-raised pot whose "
                     "stack-to-pot ratio is that of a 3-bet pot. A diagnostic, not a realistic spot.",
                     25, SRP_LINE + XX, "Ks 7h 2d 3c", SRP_RANGES, TURN_SRP_SCRIPT),
    "turn_srp_s11": ("../../configs/turn_srp.toml with 11 BB stacks: a single-raised pot whose "
                     "stack-to-pot ratio is that of a 4-bet pot. A diagnostic, not a realistic spot.",
                     11, SRP_LINE + XX, "Ks 7h 2d 3c", SRP_RANGES, TURN_SRP_SCRIPT),
    "turn_3bp_s200": ("turn_3bp.toml with 200 BB stacks: a 3-bet pot with about twice the stack-to-pot "
                      "ratio. A diagnostic, not a realistic spot.",
                      200, BP3_LINE + XX, "Ks 7h 2d 3c", BP3_RANGES, TURN_3BP_SCRIPT),
}

TURN_SRP_NOALLIN_SCRIPT = """turn {
  when donk { remove bet }
  replace bet [50%, 75%]
  replace raise [50%]
  when aggressions >= 2 { remove raise }
}
river {
  replace bet [50%]
  when in_position { replace bet [75%] }
  replace raise [50%]
  when aggressions >= 2 { remove raise }
}"""
RIVER_SRP_NOALLIN_SCRIPT = """river {
  replace bet [50%]
  when in_position { replace bet [75%] }
  replace raise [50%]
  when aggressions >= 2 { remove raise }
}"""

STACK_NOTE = " with {stack} BB stacks, to change only the stack-to-pot ratio. A diagnostic, not a realistic spot."
for base, stacks in (("turn_srp", (50,)), ("turn_3bp", (50, 400)), ("turn_4bp", (200, 400)),
                     ("river_srp", (50, 25, 11)), ("river_3bp", (50, 200, 400))):
    source = {"turn_srp": ("../../configs/turn_srp.toml", SRP_LINE + XX, "Ks 7h 2d 3c", SRP_RANGES, TURN_SRP_SCRIPT)}
    for key in ("turn_3bp", "turn_4bp", "river_srp", "river_3bp"):
        source[key] = (key + ".toml",) + CONFIGS[key][2:]
    origin, line, board, ranges, script = source[base]
    for stack in stacks:
        CONFIGS[f"{base}_s{stack}"] = (origin + STACK_NOTE.format(stack=stack), stack, line, board, ranges, script)
CONFIGS["turn_srp_noallin"] = (
    "../../configs/turn_srp.toml without all-in sizes: the all-in bets and raises are removed and a raise "
    "of 50% pot is the last aggressive action of a street. A diagnostic.",
    100, SRP_LINE + XX, "Ks 7h 2d 3c", SRP_RANGES, TURN_SRP_NOALLIN_SCRIPT)
CONFIGS["river_srp_noallin"] = (
    "river_srp.toml without all-in sizes: the all-in bets and raises are removed and a raise of 50% pot "
    "is the last aggressive action. A diagnostic.",
    100, SRP_LINE + XX + XX, "Ks 7h 2d 3c 9s", SRP_RANGES, RIVER_SRP_NOALLIN_SCRIPT)

OUT.mkdir(parents=True, exist_ok=True)
for name, (comment, stack, line, board, ranges, script) in CONFIGS.items():
    text = TEMPLATE.format(comment=comment, stack=stack, line=line, board=board, ranges=ranges, script=script)
    (OUT / f"{name}.toml").write_text(text, encoding="utf-8", newline="\n")
    print(name)
