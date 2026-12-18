import pytest

from eval_p1 import amount, leaf_state, row_conversion, table_equity


LEAF = {
    'line': 'raise-to:2000/fold/fold/fold/fold/call:1000',
    'pot': 5.5,
}
TABLE = {
    'players': 6, 'bb_ante': 1,
    'stacks': {'UTG': 25, 'HJ': 60, 'CO': 15, 'BTN': 40, 'SB': 10, 'BB': 20},
}


def test_cash_converts_preflop_contributions_and_preserves_pot_normalization():
    tree = {'table': TABLE, 'economics': {'kind': 'cash'}}
    starts, remaining, active, invested = leaf_state(tree, LEAF)
    assert starts == [40, 10, 20, 25, 60, 15]
    assert remaining == [40, 9.5, 17, 23, 60, 15]
    assert active == [2, 3]
    assert invested == [0, .5, 3, 2, 0, 0]
    assert row_conversion(tree, LEAF, 2) == (-3, 1)
    assert row_conversion(tree, LEAF, 3) == (-2, 1)


def test_icm_converts_baseline_and_uses_seat_specific_prize_swing():
    tree = {'table': TABLE, 'economics': {
        'kind': 'tournament', 'payouts': [40, 25, 15, 10, 6, 4], 'outside_field': []}}
    offset, factor = row_conversion(tree, LEAF, 2)
    assert offset == pytest.approx(-0.8994047551084741)
    assert factor == pytest.approx(5.5 / 2.1672537487813237)
    offset, factor = row_conversion(tree, LEAF, 3)
    assert offset == pytest.approx(-0.32631249027207687)
    assert factor == pytest.approx(5.5 / 1.965876375109172)


def test_pot_mismatch_is_rejected():
    with pytest.raises(ValueError, match='replayed pot'):
        leaf_state({'table': TABLE}, dict(LEAF, pot=5))


def test_busted_players_use_starting_stack_order_and_split_ties():
    payouts = [40, 25, 15, 10]
    assert table_equity([10, 20, 30, 40], [0, 0, 40, 60], [], payouts, 0) == 10
    assert table_equity([10, 20, 30, 40], [0, 0, 40, 60], [], payouts, 1) == 15
    assert table_equity([10, 10, 30, 40], [0, 0, 40, 60], [], payouts, 0) == 12.5


def test_chip_amount_rounding():
    assert amount(0.5, 3) == 2 / 3
    assert amount(0.5, 3, 'down') == 1 / 3
    assert amount('1c', 3) == 1 / 3
