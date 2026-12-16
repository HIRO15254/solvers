import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

PATH = Path(__file__).resolve().parents[1] / 'aws' / 'matrix_run.py'
spec = importlib.util.spec_from_file_location('matrix_run', PATH)
matrix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(matrix)


def inputs(tmp_path, variants):
    (tmp_path / 'bands.txt').write_text('srp lines-srp.txt flops-srp.txt\n')
    (tmp_path / 'lines-srp.txt').write_text('fold/call;raise/call\n')
    (tmp_path / 'flops-srp.txt').write_text('As Kh Qd\n')
    p = tmp_path / 'variants.json'
    p.write_text(json.dumps({'variants': variants}))
    return p


def variant(name, dependency=None, threads=1):
    return {'name': name, 'depends_on': dependency, 'threads': threads,
            'train_flags': [], 'diag_flags': []}


def test_generated_band_indices(tmp_path):
    p = inputs(tmp_path, [variant('s0')])
    _, rows = matrix.load_inputs(tmp_path, p)
    assert [(row[0], row[1], row[2]) for row in rows] == [
        ('srp', 1, 'fold/call'), ('srp', 2, 'raise/call')]


@pytest.mark.parametrize('variants', [
    [variant('a', 'b'), variant('b', 'a')],
    [variant('a', 'missing')], [variant('../bad')],
    [variant('a'), variant('a')], [variant('a', threads=0)],
])
def test_rejects_invalid_variants(tmp_path, variants):
    p = inputs(tmp_path, variants)
    with pytest.raises(ValueError):
        matrix.load_inputs(tmp_path, p)


def test_dependency_resume_and_failure(tmp_path, monkeypatch):
    p = inputs(tmp_path, [variant('s0'), variant('sbn', 's0')])
    (tmp_path / 'lines-srp.txt').write_text('fold/call\n')
    for name in ('eval-tree.toml', 'profile.json', 'v2-f32-t32-r32.postcard',
                 'v2-f128-t128-r128.postcard', 'solver', 'diag'):
        (tmp_path / name).write_text(name)
    args = SimpleNamespace(input=tmp_path, results=tmp_path / 'results', spec=p,
                           solver=tmp_path / 'solver', diag=tmp_path / 'diag',
                           tables=tmp_path, cpus=2, time='time', diag_boards=4,
                           rivers=1, flops_override=None)
    calls = []
    def fake_run(cmd, stdout, stderr, check):
        executable = Path(cmd[4]).name
        calls.append(executable)
        if executable == 'solver':
            Path(cmd[cmd.index('--output-postflop') + 1]).write_text('snapshot')
        else:
            stdout.write('diagnosis')
    monkeypatch.setattr(matrix.subprocess, 'run', fake_run)
    matrix.run(args)
    assert calls == ['solver', 'diag', 'solver', 'diag']
    progress = (args.results / 'progress.txt').read_text()
    assert progress.index('STEP_DONE s0') < progress.index('STEP_START sbn')
    assert not list(args.results.rglob('postflop.bin'))
    matrix.run(args)
    assert len(calls) == 4
    (tmp_path / 'solver').write_text('rebuilt on another machine')
    matrix.run(args)
    assert len(calls) == 4  # a rebuilt binary must not repeat finished steps
    (args.results / 'out/srp/own-sbn/diag1.txt').unlink()
    matrix.run(args)
    assert len(calls) == 8  # prerequisite snapshot must be rebuilt
    (args.results / 'out/srp/own-s0/diag1.txt').unlink()
    (args.results / 'out/srp/own-sbn/diag1.txt').unlink()
    def fail_run(*args, **kwargs):
        raise RuntimeError('solver failed')
    monkeypatch.setattr(matrix.subprocess, 'run', fail_run)
    with pytest.raises(RuntimeError, match='failed or blocked'):
        matrix.run(args)
    assert (args.results / 'out/srp/own-s0/train1/failed.json').exists()
    assert (args.results / 'out/srp/own-sbn/train1/failed.json').exists()


def test_time_none_runs_unwrapped_and_records_wall_clock(tmp_path, monkeypatch):
    p = inputs(tmp_path, [variant('s0')])
    (tmp_path / 'lines-srp.txt').write_text('fold/call\n')
    for name in ('eval-tree.toml', 'profile.json', 'v2-f32-t32-r32.postcard',
                 'v2-f128-t128-r128.postcard', 'solver', 'diag'):
        (tmp_path / name).write_text(name)
    args = SimpleNamespace(input=tmp_path, results=tmp_path / 'results', spec=p,
                           solver=tmp_path / 'solver', diag=tmp_path / 'diag',
                           tables=tmp_path, cpus=1, time='none', diag_boards=4,
                           rivers=1, flops_override=None)
    calls = []
    def fake_run(cmd, stdout, stderr, check):
        calls.append(Path(cmd[0]).name)
        if '--output-postflop' in cmd:
            Path(cmd[cmd.index('--output-postflop') + 1]).write_text('snapshot')
        else:
            stdout.write('diagnosis')
    monkeypatch.setattr(matrix.subprocess, 'run', fake_run)
    matrix.run(args)
    assert calls == ['solver', 'diag']
    train = args.results / 'out/srp/own-s0/train1'
    for name in ('train.time', 'diag.time'):
        assert 'Elapsed (wall clock) time' in (train / name).read_text()
