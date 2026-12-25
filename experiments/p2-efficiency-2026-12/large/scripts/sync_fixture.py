"""Generate one small 150bb cash TOML with the Large preflop menu.

The original is ignored by Git (runs/large/shelter/part1000-run/run.toml),
so the preflop script and parameter overrides are embedded verbatim. Only 3,
4 and 6 seats are supported. Identical rules need not produce identical action
paths: at 3 seats neither an IP squeeze nor a two-flat squeeze is reachable.
Other clauses can lose matches as actors, contributions and legal sizes change.
`solvers validate --resources` checks the config and estimates the tree, not P2
rule coverage. The intentionally coarse continuation is for local diagnostics,
not a proxy for the strength or cost of Large's postflop solve.
"""

from argparse import ArgumentParser
import sys


RANGE_POSITIONS = {
    3: ("BTN", "SB", "BB"),
    4: ("CO", "BTN", "SB", "BB"),
    6: ("UTG", "HJ", "CO", "BTN", "SB", "BB"),
}
PREFLOP = """# Raise-to in whole points. Each input picks one ordinary 3bet per spot.
param ip_three = 8
param sb_three = 12
param bb_three = 13
param sb_check_raise = 12

preflop {
  # Equal blinds keep their free checks. No open limps elsewhere.
  when unopened { remove call replace raise [3] }
  when flats >= 2 { remove call }
  when aggressions >= 2 && !preflop_participant { remove call }

  when aggressions == 1 {
    if squeeze {
      # Blind squeezes: one flat leads to 38-39 HU, two to 39-40 HU or 52-53 three-way.
      if position in [SB, BB] {
        if flats == 1 { replace raise [17] }
        else { replace raise [16] }
      } else {
        # The room allows IP flats beyond BTN. Use a pot-sized IP squeeze.
        replace raise [100%]
      }
    } else if position == BB {
      if last_preflop_aggressor_position == SB { replace raise [9] }
      else { replace raise [bb_three] }
    } else if position == SB {
      if last_preflop_aggressor_position == BB { replace raise [sb_check_raise] }
      else { replace raise [sb_three] }
    } else {
      replace raise [ip_three]
    }
  }

  when aggressions == 2 {
    if !in_position_to_last_aggressor { replace raise [3x] }
    else if !preflop_participant && last_preflop_aggressor_position == SB {
      # BB facing SB 12 has 1 posted: lower the cold 4bet from 30 to 28 (64 to 60).
      if to_call == 11 { replace raise [28] }
      else { replace raise [2.5x] }
    } else if !preflop_participant && to_call == 8 {
      # IP cold 4bet over 8, opener folds and 3bettor calls: 42 to 40.
      replace raise [17]
    } else { replace raise [2.22x] }
  }

  when aggressions == 3 && preflop_participant {
    replace raise [2x, a]
    jam raise >= 70bb
  }
  when aggressions == 4 && preflop_participant && to_call < 70 { replace raise [a] }
}
"""


def fixture(seats: int, iterations: int, boards: int, eval_boards: int, first: int, seed: int) -> str:
    """Return a self-contained trial; first=0 selects a single pass without own groups."""
    if seats not in RANGE_POSITIONS:
        raise ValueError("seats must be 3, 4 or 6")
    for name, value, minimum, maximum in (
        ("iterations", iterations, 1, 2**63 - 1),
        ("boards", boards, 1, 2**32 - 1),
        ("eval_boards", eval_boards, 2, 2**32 - 1),
        ("first", first, 0, 2**63 - 1),
        ("seed", seed, 0, 2**63 - 1),
    ):
        if type(value) is not int or not minimum <= value <= maximum:
            raise ValueError(f"{name} must be an integer in [{minimum}, {maximum}]")
    if eval_boards % 2:
        raise ValueError("eval_boards must be even")

    ranges = "\n".join(f'{position} = "random"' for position in RANGE_POSITIONS[seats])
    # The parser rejects first_pass_iterations = 0 even when there is no first pass.
    grouping = f'leaf_groups = "own"\nfirst_pass_iterations = {first}' if first else 'leaf_groups = "none"'
    return f"""schema = "solvers.nlh/v1"

[meta]
name = "{seats}-max 150bb | 1/1/1 | Large PF local trial"

[table]
players = {seats}
bb_chips = 1
stack = "150c"
sb = "1c"
ante = "0c"
bb_ante = "1c"
straddles = []
chip_rounding = "nearest"

[economics]
kind = "cash"

[economics.rake]
rate = 0.05
cap = "4c"
when = "flop_dealt"
allocation = "main-first"
rounding = "up"
rounding_unit = "1c"

[spot]
line = ""

[ranges]
{ranges}

[tree]
script = '''
{PREFLOP}
flop, turn, river when flop_players == 2 {{ replace bet [50%] remove raise }}
flop, turn, river when flop_players == 3 {{ replace bet [50%] remove raise }}
'''

[tree.params]
ip_three = 12
sb_three = 16
bb_three = 17
sb_check_raise = 16

[solver]
kind = "trunk"
bunching = true

[solver.leaves]
buckets = 4
levels = 1
low_spr_levels = "none"
prior = 10.0
reach = "current"
flop_groups = "none"
hand = "none"
opponent_levels = "none"
boards = {boards}
eval_boards = {eval_boards}
{grouping}

[solver.values]
two_way = "joint"
three_way = "solve"
four_plus = "checkdown"

[solver.values.solve]
flops = 2
training_deals = 2000
value_deals = 16
refresh_every = 8
refresh_until = 16
seed = {seed}

[solver.stop]
max_iterations = {iterations}
check_every = 4

[run]
threads = 2
memory = "auto"
checkpoint_interval = "90m"

[output]
probability_encoding = "u16"
action_ev = true
"""


def main() -> None:
    parser = ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--seats", type=int, choices=RANGE_POSITIONS, default=3)
    parser.add_argument("--iterations", type=int, default=16, help="final-pass iterations (default: 16)")
    parser.add_argument("--boards", type=int, default=2, help="training boards (default: 2)")
    parser.add_argument("--eval-boards", type=int, default=8, help="even evaluation board count (default: 8)")
    parser.add_argument("--first", type=int, default=4, help="first-pass iterations, or 0 for one pass (default: 4)")
    parser.add_argument("--seed", type=int, default=0, help="three-way sampling seed (default: 0)")
    args = parser.parse_args()
    try:
        text = fixture(**vars(args))
    except ValueError as error:
        parser.error(str(error))
    sys.stdout.write(text)


if __name__ == "__main__":
    main()
