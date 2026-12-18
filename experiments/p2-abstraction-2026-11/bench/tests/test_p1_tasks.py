import csv
import json
from pathlib import Path
import subprocess
import sys
import tomllib

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import p1_leaf
import p1_tasks
import select_lines


@pytest.fixture
def inputs(tmp_path):
    source = tmp_path / 'inputs'
    source.mkdir()
    tree = source / 'tree.toml'
    tree.write_text('schema = "solvers.nlh/v1"\n[table]\nplayers = 2\nstack = 100\n'
                    '[economics]\nkind = "cash"\n[tree]\n'
                    'script = "preflop { replace raise [3bb, a] }\\nflop { replace bet [75%, a] }"\n', encoding='utf-8')
    profile = source / 'profile.json'
    nodes = [
        {'path': [], 'actor': 0, 'actions': ['check', 'raise-to:2500'],
         'probabilities': [[0.5, 0.5] for _ in range(169)]},
        {'path': ['check'], 'actor': 1, 'actions': ['check', 'raise-to:3000'],
         'probabilities': [[0.75, 0.25] for _ in range(169)]},
        {'path': ['raise-to:2500'], 'actor': 1, 'actions': ['call:1500'],
         'probabilities': [[1.0] for _ in range(169)]},
        {'path': ['check', 'raise-to:3000'], 'actor': 0, 'actions': ['call:2500'],
         'probabilities': [[1.0] for _ in range(169)]},
    ]
    profile.write_text(json.dumps({'nodes': nodes}), encoding='utf-8')
    (source / 'first.txt').write_text('As Kd Qh\n2s 3d 4h\n', encoding='utf-8')
    (source / 'second.txt').write_text('Ah Kh Qd\n2h 3s 4d\n', encoding='utf-8')
    (source / 'bands.txt').write_text('limp lines-limp.txt first.txt\nsrp lines-srp.txt second.txt\n')
    selection = source / 'selection.json'
    selection.write_text(json.dumps({'seed': 7, 'leaves': [
        {'id': 'L01', 'band': 'limp', 'line': 'check/check', 'pot': 2},
        {'id': 'L02', 'band': 'srp', 'line': 'raise-to:2500/call:1500', 'pot': 5},
        {'id': 'L03', 'band': 'srp', 'line': 'check/raise-to:3000/call:2500', 'pot': 6},
    ]}), encoding='utf-8')
    return tree, profile, selection


def test_tasks_and_legacy_inputs(inputs, tmp_path):
    tree, profile, selection = inputs
    out = tmp_path / 'output'
    p1_tasks.generate(tree, profile, selection, out, max_time='30s', target='0.2%pot')
    with (out / 'tasks.tsv').open(encoding='utf-8', newline='') as stream:
        rows = list(csv.DictReader(stream, delimiter='\t'))
    assert [row['NAME'] for row in rows] == ['L01-raise', 'L02-raise', 'L03-raise']
    assert [row['MENU'] for row in rows] == ['raise'] * 3
    assert [row['FLOPSFILE'] for row in rows] == ['flops-limp.txt', 'flops-srp.txt', 'flops-srp.txt']
    assert (out / 'flops-srp.txt').read_text() == (selection.parent / 'second.txt').read_text()
    assert (out / 'bands.txt').read_text() == 'limp lines-limp.txt flops-limp.txt\nsrp lines-srp.txt flops-srp.txt\n'
    assert (out / 'lines-srp.txt').read_text() == 'raise-to:2500/call:1500;check/raise-to:3000/call:2500\n'
    assert json.loads((out / 'profile.json').read_text()) == json.loads(profile.read_text())
    original = tomllib.loads(tree.read_text())
    evaluation = tomllib.loads((out / 'eval-tree.toml').read_text())
    assert evaluation['table'] == original['table']
    assert evaluation['economics'] == original['economics']
    menu = p1_leaf.menu_script('raise', original)
    assert evaluation['tree']['script'] == 'preflop { replace raise [3bb, a] }\n' + menu
    for row in rows:
        config = tomllib.loads((out / 'configs' / f"{row['NAME']}.toml").read_text())
        assert config['tree']['script'] == menu
        assert config['run']['max_time'] == '30s'
        assert config['solver']['stop']['target'] == '0.2%pot'
    config = tomllib.loads((out / 'configs/L02-raise.toml').read_text())
    assert config['spot']['line'] == 'BTN r2500c, BB c'
    assert config['ranges']['BTN'].startswith('AA:0.5,')
    reach = json.loads((out / 'reach.json').read_text())
    assert reach['format'] == 'p2-bench-reach'
    assert len(reach['classes']) == 169
    assert [leaf['index'] for leaf in reach['leaves']] == [1, 2, 3]
    assert [leaf['pot'] for leaf in reach['leaves']] == [2, 5, 6]
    limp, srp, _ = reach['leaves']
    assert limp['seats']['1']['role'] == 'raiser'
    assert limp['seats']['0']['role'] == 'caller'
    assert srp['seats']['0']['role'] == 'raiser'
    assert srp['seats']['1']['role'] == 'caller'
    assert srp['seats']['0']['reach_before'][0] == 1
    assert srp['seats']['0']['reach_leaf'][0] == 0.5
    assert srp['seats']['1']['opponent_probability'] == 0.5
    assert srp['seats']['1']['weight'][0] == 3


def test_count_overrides_redraw_once_per_band(inputs, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(select_lines, 'population', lambda: ['population'])
    def sample(rows, count, seed):
        calls.append((rows, count, seed))
        return [('As', 'Kd', 'Qh')] * count
    monkeypatch.setattr(select_lines, 'sample', sample)
    out = tmp_path / 'out'
    p1_tasks.generate(*inputs, out, flop_counts={'srp': 3})
    assert calls == [(['population'], 3, 7)]
    assert (out / 'flops-limp.txt').read_text() == 'As Kd Qh\n2s 3d 4h\n'
    assert (out / 'flops-srp.txt').read_text() == 'As Kd Qh\n' * 3


def test_invalid_count_and_duplicate_names(inputs, tmp_path):
    assert p1_tasks.parse_flop_counts(['srp=2', '4bet=8']) == {'srp': 2, '4bet': 8}
    for values in (['srp=0'], ['bad=1'], ['srp=x'], ['srp=1', 'srp=2']):
        with pytest.raises(ValueError):
            p1_tasks.parse_flop_counts(values)
    tree, profile, selection = inputs
    document = json.loads(selection.read_text())
    document['leaves'][1]['id'] = 'L01'
    selection.write_text(json.dumps(document))
    out = tmp_path / 'out'
    with pytest.raises(ValueError, match='duplicate'):
        p1_tasks.generate(tree, profile, selection, out)
    assert not out.exists()


def test_redraw_is_deterministic(inputs, tmp_path, monkeypatch):
    population = [(('As', 'Kd', rank + 'h'), 0, 1) for rank in '23456789TJQ']
    monkeypatch.setattr(select_lines, 'population', lambda: population)
    first, second = tmp_path / 'first', tmp_path / 'second'
    p1_tasks.generate(*inputs, first, flop_counts={'srp': 4})
    p1_tasks.generate(*inputs, second, flop_counts={'srp': 4})
    assert (first / 'flops-srp.txt').read_bytes() == (second / 'flops-srp.txt').read_bytes()
    assert len((first / 'flops-srp.txt').read_text().splitlines()) == 4
    assert (first / 'tasks.tsv').read_bytes() == (second / 'tasks.tsv').read_bytes()


def test_command_line(inputs, tmp_path):
    out = tmp_path / 'cli'
    subprocess.run([sys.executable, str(Path(p1_tasks.__file__)), *map(str, inputs),
                    '--out-dir', str(out), '--max-time', '20s'], check=True)
    with (out / 'tasks.tsv').open(encoding='utf-8', newline='') as stream:
        assert [row['MAXTIME'] for row in csv.DictReader(stream, delimiter='\t')] == ['20s'] * 3
