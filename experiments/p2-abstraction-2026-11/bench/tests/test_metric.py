import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('metric', Path(__file__).resolve().parents[1] / 'metric.py')
metric = importlib.util.module_from_spec(spec)
spec.loader.exec_module(metric)


def test_chip_and_linear_prize_metric_agree():
    # Winner-take-all ICM is linear in chips, like chip EV. The flop pot
    # has already been removed from the two players' remaining stacks.
    row = {'weight': 1, 'pot': 20, 'stacks': [70, 60, 50], 'hero': 0,
           'opponent': 1, 'errors': [4, 4, 4], 'masses': [1, 2, 1]}
    chip = metric.evaluate([row])
    # Total tournament chips including the pot: 200; total prizes: 100.
    prize_row = {**row, 'errors': [2, 2, 2]}
    icm = metric.evaluate([prize_row], [100, 0, 0])
    assert metric.prize_swing(row['stacks'], 20, 0, 1, [100, 0, 0]) == pytest.approx(10)
    assert chip['A_percent'] == pytest.approx(20)
    assert icm['A_percent'] == pytest.approx(chip['A_percent'])
    assert icm['A_raw'] == pytest.approx(2)
    assert icm['raw_unit'] == 'prizes'


def test_multiplace_icm_and_outside_field():
    assert metric.icm_equity([1, 1, 1], [60, 30, 10], 0) == pytest.approx(100 / 3)
    assert metric.prize_swing([10, 10], 10, 0, 1, [60, 40, 0], [10]) > 0


def test_reject_missing_or_invalid_data():
    with pytest.raises(ValueError):
        metric.evaluate([{'weight': 1, 'pot': 1, 'errors': [None, 2], 'masses': [1, 1]}])
    with pytest.raises(ValueError):
        metric.prize_swing([1, 1], 0, 0, 1, [1, 0])
