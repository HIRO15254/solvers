import importlib.util
from pathlib import Path
import tomllib

import pytest


spec = importlib.util.spec_from_file_location('build_tree', Path(__file__).parents[1] / 'build_tree.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


def menu():
    return {
        'preflop': {'utg': 2.6, 'hj': 2.6, 'co': 2.8, 'btn': 2.8, 'sb': 3.2,
                    'short_open': 2.2, 'short_spr': 7, 'three_bet_ip': '2.4x',
                    'three_bet_oop': '3.2x', 'four_bet': '2.1x',
                    'cold_call_positions': ['BB'], 'sb_limp': True, 'raise_cap': 5},
        'postflop': {'bands': [{'max_spr': 3, 'bet': '30%', 'raises': ['2.4x']},
                               {'bet': '60%', 'raises': ['3.1x']}]},
    }


def test_build_is_deterministic_and_preserves_condition():
    condition = 'schema = "solvers.nlh/v1"\n[table]\nplayers = 6\nstack = 50\n'
    output = builder.build_config(condition, menu())
    assert output == builder.build_config(condition, menu())
    parsed = tomllib.loads(output)
    assert parsed['table'] == {'players': 6, 'stack': 50}
    script = parsed['tree']['script']
    assert 'preflop when aggressions >= 3 { replace raise [a] }' in script
    assert 'preflop when aggressions >= 5 { remove raise }' in script
    assert '!preflop_participant && !(position in ["BB"])' in script
    assert 'position == "UTG" && spr <= 7' in script
    assert 'flop when spr <= 3 { replace bet [30%, a] replace raise [2.4x, a] }' in script
    assert 'river when spr > 3 { replace bet [60%, a] replace raise [3.1x, a] }' in script
    assert all(f'{s} when aggressions >= 2 {{ remove raise }}' in script for s in ('flop', 'turn', 'river'))
    assert 'pot' not in script and 'to_call' not in script


def test_no_limp_or_cold_call_and_invalid_bands():
    options = menu()
    options['preflop']['sb_limp'] = False
    options['preflop']['cold_call_positions'] = []
    script = builder.build_script(options)
    assert 'position == "SB" { remove call }' in script
    assert '!unopened && !preflop_participant { remove call }' in script
    options['postflop']['bands'][1]['max_spr'] = 2
    with pytest.raises(ValueError):
        builder.build_script(options)


def test_reject_condition_with_tree():
    with pytest.raises(ValueError):
        builder.build_config('schema = "solvers.nlh/v1"\n[tree]\nscript = ""\n', menu())


def test_generic_overrides_and_caps():
    options = menu()
    options['preflop']['overrides'] = [
        {'aggressions': 1, 'ip': True, 'max_spr': 5, 'sizes': ['2.4x', 'a']},
        {'aggressions': 0, 'position': 'BB', 'min_limpers': 1, 'sizes': ['3.4', 'a']},
    ]
    options['postflop']['flop_overrides'] = [
        {'players': 2, 'min_spr': 3, 'action': 'bet', 'sizes': ['45%', 'a']},
    ]
    script = builder.build_script(options)
    assert 'aggressions == 1 && in_position_to_last_aggressor && spr <= 5' in script
    assert 'position == "BB" && limpers >= 1' in script
    assert 'flop when spr > 3 && players == 2 { replace bet [45%, a] }' in script
    assert script.index('flop when spr > 3 && players == 2') < script.index('flop when aggressions >= 2')
    options['preflop']['overrides'][0]['pot'] = 3
    with pytest.raises(ValueError):
        builder.build_script(options)
