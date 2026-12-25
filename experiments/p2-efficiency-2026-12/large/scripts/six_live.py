"""Publish saved 6-max final-pass milestones. Run with no arguments from the repo root."""

import json
import math
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile
import tomllib


LARGE = Path('runs/large')
BINARIES = (LARGE / 'study201/build/release/solvers.exe', Path('target/release/solvers.exe'))
STEPS = tuple(range(500, 6001, 500))
POSITIONS = ('UTG', 'HJ', 'CO', 'BTN', 'SB', 'BB')
SELECTORS = ['root'] + ['/'.join(['fold'] * i) for i in range(1, 5)]
RANKS = 'AKQJT98765432'
CLASSES = tuple(
    a + b + ('s' if i < j else '') if i <= j else b + a + 'o'
    for i, a in enumerate(RANKS) for j, b in enumerate(RANKS)
)
COMBOS = tuple(4 if c.endswith('s') else 12 if c.endswith('o') else 6 for c in CLASSES)
CACHE_VERSION = 1


def read_object(path):
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise ValueError(f'{path.name}: expected a JSON object')
    return data


def write_changed(path, payload):
    """Keep stable output/mtime on no-op invocations; never publish an incomplete file."""
    try:
        if path.read_bytes() == payload:
            return
    except FileNotFoundError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, prefix=path.name + '.', suffix='.tmp', delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(payload)
            f.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def stamp(path):
    stat = path.stat()
    if stat.st_size == 0:
        raise ValueError(f'{path.name}: empty file')
    return [stat.st_size, stat.st_mtime_ns, stat.st_ino]


def number(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None


def progress_at(path, t, total):
    endpoint = None
    with path.open('rb') as stream:
        for line in stream:
            if not line.endswith(b'\n'):
                break  # CLI progress may be copied while the last line is being written.
            row = json.loads(line)
            if row.get('phase') == 'final-pass' and row.get('phase_iteration') == t:
                if row.get('iteration') == total:
                    endpoint = row
    if endpoint is None:
        raise ValueError('最終パスの完了行が progress.jsonl にありません')
    return endpoint


def read_endpoint(t, folder):
    summary = read_object(folder / 'run.json')
    config = tomllib.loads((folder / 'run.toml').read_text(encoding='utf-8-sig'))
    if config['table']['players'] != 6 or summary.get('utilityUnit') != 'BB':
        raise ValueError('6-max キャッシュ (BB) の解ではありません')
    first, total = summary['pass1Iterations'], summary['iterations']
    if summary['phase'] != 'final-pass' or total - first != t:
        raise ValueError('最終パス反復数がフォルダー名と一致しません')
    logged = progress_at(folder / 'progress.jsonl', t, total)
    result = summary['evaluation']
    if result is None or number(result['nash_conv']) is None:
        raise ValueError('保存済みの最終評価がありません')
    if logged['nash_conv'] != result['nash_conv']:
        raise ValueError('progress.jsonl と run.json の NashConv が一致しません')
    gains = {row['position']: number(row['gain']) for row in result['seats']}
    if set(gains) != set(POSITIONS):
        raise ValueError('6席の評価が揃っていません')
    return dict(t=t, first=first, nash=result['nash_conv'], gains=gains)


def export_positions(binary, solution):
    if binary is None:
        raise ValueError('solvers.exe が見つかりません')
    command = [binary, 'export', solution, 'decision']
    for selector in SELECTORS:
        command.extend(['--node', selector])
    result = subprocess.run(command, capture_output=True, timeout=45)
    if result.returncode:
        detail = result.stderr.decode('utf-8', errors='replace').strip()
        raise ValueError(f'保存解を開けません: {detail.splitlines()[-1] if detail else result.returncode}')
    return position_nodes(json.loads(result.stdout))


def position_nodes(data):
    if [row['actor'] for row in data['tree']] != list(POSITIONS[:-1]):
        raise ValueError('全員フォールド後の手番が想定した順序と異なります')
    nodes = {}
    by_history = {}
    for row in data['tree']:
        seat, actions = row['actor'], row['actions']
        baseline = 'check' if seat == 'SB' and 'check' in actions else 'fold'
        raises = [i for i, a in enumerate(actions) if a.startswith('raise to ') or a == 'all-in']
        if not raises or baseline not in actions:
            raise ValueError(f'{seat}: オープンと比較行動がありません')
        node = dict(actions=actions, baseline=actions.index(baseline), raises=raises)
        nodes[seat] = node
        by_history[row['history']] = seat

    def class_rows(key, actor, column):
        rows = {seat: {} for seat in nodes}
        for row in data[key]:
            seat = by_history[row['history']]
            if row[actor] == seat:
                rows[seat][row['class']] = row[column]
        return rows

    probabilities = class_rows('strategy', 'actor', 'probabilities')
    evs = class_rows('ev', 'seat', 'action_ev')
    for seat, node in nodes.items():
        width = len(node['actions'])
        cells = []
        for c in CLASSES:
            p, ev = probabilities[seat].get(c), evs[seat].get(c)
            if p is not None and (len(p) != width or any(number(x) is None for x in p)):
                raise ValueError(f'{seat} {c}: 不正な行動頻度')
            if ev and len(ev) != width:
                raise ValueError(f'{seat} {c}: 不正な行動別EV')
            ev = [number(x) for x in ev] if ev else None
            open_p = sum(p[i] for i in node['raises']) if p is not None else None
            ref = ev[node['baseline']] if ev else None
            opened = [ev[i] for i in node['raises']] if ev else []
            gap = max(opened) - ref if ref is not None and all(x is not None for x in opened) else None
            cells.append([open_p, gap, p, ev])
        node['cells'] = cells
    return nodes


def snapshot(folder, t, binary, binary_key, failures):
    paths = tuple(folder / f for f in ('run.json', 'run.toml', 'progress.jsonl', 'solution.mwsol'))
    cache = folder.parent / 'six-live-cache' / f'part{t}.json'
    try:
        key = [stamp(p) for p in paths]
        try:
            cached = read_object(cache)
        except (OSError, ValueError):
            cached = {}
        if (cached.get('version') == CACHE_VERSION and cached.get('inputs') == key
                and (binary_key is None or cached.get('binary') == binary_key)):
            return cached['point']
        point = read_endpoint(t, folder)
        point['nodes'] = export_positions(binary, paths[-1])
        if key != [stamp(p) for p in paths]:
            raise ValueError('取り込み中に入力が更新されました')
        try:
            payload = dict(version=CACHE_VERSION, inputs=key, binary=binary_key, point=point)
            write_changed(cache, json.dumps(payload, separators=(',', ':'), allow_nan=False).encode())
        except OSError as e:
            print(f'{cache}: {e}', file=sys.stderr)
        return point
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as e:
        failures[t] = '成果物の転送待ち' if isinstance(e, FileNotFoundError) else str(e)
        return None


BANDS = (5, 10, 20, 30, 40)


def mixed_cohort(point, cutoff):
    low, high = cutoff / 100, (100 - cutoff) / 100
    return {
        seat: [(i, COMBOS[i] * p[0] * p[2][node['baseline']])
               for i, p in enumerate(node['cells']) if p[0] is not None and low <= p[0] <= high
               and low <= p[2][node['baseline']] <= high]
        for seat, node in point['nodes'].items()
    }


def mixed_metrics(point, cohort):
    absolute = signed = bias = weights = positive = ties = 0.0
    present = higher = near = 0
    total = sum(map(len, cohort.values()))
    for seat, members in cohort.items():
        seat_signed = 0.0
        for i, weight in members:
            gap = point['nodes'][seat]['cells'][i][1]
            if gap is not None:
                present += 1
                higher += gap > 0
                near += abs(gap) <= 0.01
                absolute += weight * abs(gap)
                seat_signed += weight * gap
                weights += weight
                positive += weight if gap > 0 else 0
                ties += weight if gap == 0 else 0
        signed += seat_signed
        bias += abs(seat_signed)
    # Missing EVs must not change the denominator or look like ties.
    complete = total and present == total
    return dict(present=present, total=total,
                higher=higher if complete else None, near=near if complete else None,
                absolute=absolute / weights if complete else None,
                signed=signed / weights if complete else None,
                bias=bias / weights if complete else None,
                positive=(positive + ties / 2) / weights if complete else None)


def summarize_cohort(point, cohort):
    metrics = mixed_metrics(point, cohort)
    metrics['seats'] = {
        seat: dict(mixed_metrics(point, {seat: members}), ids=[i for i, _ in members])
        for seat, members in cohort.items()
    }
    return metrics


def public_regions(raw):
    """Project the monitoring report onto fields safe to publish."""
    def text(value):
        return value if isinstance(value, str) else None

    def integer(value):
        return value if type(value) is int else None

    def objects(value):
        return (item for item in value if isinstance(item, dict)) if isinstance(value, list) else ()

    def zone(raw):
        rates = raw.get('rates')
        eligible = raw.get('eligible')
        return dict(zone=text(raw.get('zone')), score=integer(raw.get('score')),
                    rates={k: number(v) for k, v in rates.items()} if isinstance(rates, dict) else {},
                    eligible=[v for v in eligible if isinstance(v, str)] if isinstance(eligible, list) else None)

    def region(raw):
        return dict(region=text(raw.get('region')), quota=integer(raw.get('quota')),
                    lowest=number(raw.get('lowest')), status=text(raw.get('status')),
                    zones=[zone(z) for z in objects(raw.get('zones'))])

    candidate = raw.get('candidate')
    if isinstance(candidate, dict):
        candidate = {key: text(candidate.get(key)) for key in ('zone', 'region', 'machine')} | {
            'score': integer(candidate.get('score')),
            **{key: number(candidate.get(key)) for key in ('rate', 'transfer', 'savings')},
        }
    else:
        candidate = None
    return dict(utc=text(raw.get('utc')), home=text(raw.get('home')), zone=text(raw.get('zone')),
                cap=number(raw.get('cap')), regions=[region(r) for r in objects(raw.get('regions'))],
                decision=text(raw.get('decision')), candidate=candidate)


def generate(runtime, output, binary=None, steps=STEPS):
    binary_key = [str(binary.resolve()), *stamp(binary)] if binary is not None else None
    live, live_error = {}, False
    try:
        raw = read_object(runtime / 'live.json')
        live = {key: raw[key] for key in ('state', 'note', 'utc', 'checkpoint')
                if isinstance(raw.get(key), str)}
        live.update({key: number(raw.get(key)) for key in ('phase', 't', 'first', 'target', 'spent')})
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        live_error = True
    failures = {}
    points = []
    for t in steps:
        folder = runtime / f'part{t}-run'
        if folder.is_dir():
            point = snapshot(folder, t, binary, binary_key, failures)
            if point is not None:
                points.append(point)
        elif (preview := runtime / 'live-exports' / f'part{t}').is_dir():
            try:
                point = read_endpoint(t, preview)
                point['nodes'] = position_nodes(read_object(preview / 'decision.json'))
                points.append(point)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                failures[t] = str(exc)
    fixed = None
    for p in points:
        p['bands'] = {}
        for cutoff in BANDS:
            cohort = mixed_cohort(p, cutoff)
            p['bands'][cutoff] = summarize_cohort(p, cohort)
            if p['t'] == steps[0] and cutoff == 10:
                fixed = cohort
        if fixed is not None:
            p['bands']['fixed'] = (p['bands'][10] if p['t'] == steps[0]
                                   else summarize_cohort(p, fixed))
    data = dict(live=live, liveError=live_error, steps=steps, points=points, failures=failures,
                classes=CLASSES, combos=COMBOS, positions=POSITIONS, cutoffs=BANDS)
    try:
        data['regions'] = public_regions(read_object(runtime / 'regions.json'))
    except FileNotFoundError:
        pass
    except (OSError, ValueError, OverflowError):
        data['regionsError'] = True
    embedded = json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False).replace('<', '\\u003c')
    template = Path(__file__).with_name('six_live_template.html').read_text(encoding='utf-8')
    write_changed(output, template.replace('<!-- SIX_LIVE_DATA -->', embedded).encode('utf-8'))


def main():
    binary = next((candidate for candidate in BINARIES if candidate.is_file()), None)
    generate(LARGE / 'study219', LARGE / 'public/six-live.html', binary)


if __name__ == '__main__':
    main()
