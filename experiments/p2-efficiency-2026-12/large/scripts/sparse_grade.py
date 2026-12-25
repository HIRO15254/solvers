"""Grade sparse-refresh forks from the repo root: sparse_grade.py [4x60 6x150 btn12].

Scores use the other seed's native warm mixed cohort. Time matches interpolate
scores (including paired board scores), never policies. Physical intervals
measure test-board noise conditional on the trained runs, not seed variation.
"""
import argparse
from collections import defaultdict
import json
import math
import tomllib

import numpy as np
import rank_live_grade as live
from sparse_panel import ARMS, BIN, DATES, OUT, RUN, SHIFT
from switch_grade import JUDGES, metrics, physical
from switch_panel import FORK, GAMES, RUN as HISTORY, SEEDS, digest, save
MATCHES = (*map(str, DATES), 'time')
CONTRASTS = tuple((arm, 'native') for arm in ARMS) + (('both', 'pulse'),)


class PhysicalLog:
    """Adapt sparse log diagnostics to the switch physical parser."""

    def __init__(self, path):
        self.path = path

    def read_text(self):
        with self.path.open(encoding='utf-8') as f:
            return ''.join(line for line in f if line.startswith(('PHYSICAL ', 'BOARD ', 'MEAN ')))


def run_files(folder, game, seed, ev, arm, state):
    root = folder / f'{game}-{seed}-{arm}'
    data, log = root.with_suffix('.jsonl'), root.with_suffix('.log')
    meta = json.loads(root.with_suffix('.json').read_bytes())
    run = meta['run']
    assert (run['game'], run['seed'], run['ev'], run['arm']) == (game, seed, ev, arm), root
    assert meta['state'] == state and meta['data'] == digest(data), root
    return data, log, meta


def checkpoints(data, game, seed, ev, arm, dates, ids, paths):
    with data.open('rb') as f:
        for t in dates:
            judges = []
            for judge in JUDGES:
                offset = f.tell()
                raw = json.loads(f.readline())
                assert (raw['game'], raw['seed'], raw['eval_seed'], raw['arm'], raw['t'], raw['judge']) == (
                    game, seed, ev, arm, t, judge), (data, t, judge)
                assert all(live.finite(raw[k]) for k in ('seconds', 'nash', 'held')), (data, t, judge)
                cp = live.Checkpoint(t, raw['seconds'], raw['nash'], raw['held'], offset, t)
                judges.append((cp, live.load_nodes(f, cp, ids, paths)))
            (a, native), (b, ordered) = judges
            assert a.seconds == b.seconds > 0 and native.keys() == ordered.keys(), (data, t)
            assert all(n.actions == ordered[i].actions and n.strategy == ordered[i].strategy
                       for i, n in native.items()), (data, t)
            yield t, judges
        assert not f.read(1), data


def rfi_ranges(game, seed, ev, arm, nodes):
    seen = set()
    for node_id, node in sorted(nodes.items()):
        width = len(node.actions)
        opens = [i for i, action in enumerate(node.actions) if 'fold' in node.actions
                 and live.subgroup(node.path, action, 'fold') == 'rfi']
        if not opens:
            continue
        assert node.seat not in seen, (game, node.seat)
        seen.add(node.seat)
        pct = [100 * sum(node.strategy[c * width + i] for i in opens) for c in range(live.NCLASS)]
        yield dict(game=game, seed=seed, eval_seed=ev, arm=arm, t=DATES[-1], seat=node.seat,
                   node_id=node_id, open_pct=math.fsum(n * p for n, p in zip(live.COMBOS, pct)) / live.NCOMBO,
                   **dict(zip(live.HANDS, pct)))
    # The blind check/raise option is not a fold-vs-open decision.
    assert seen, game


def read_game(game, binary, ledger, ranges):
    ids, paths, warm, states, samples = {}, {}, {}, {}, {}
    config = RUN / f'{game}-{DATES[-1]}.toml'
    config_sha = digest(config)
    archived = tomllib.loads((HISTORY / f'{game}.toml').read_text(encoding='utf-8'))
    current = tomllib.loads(config.read_text(encoding='utf-8'))
    archived['solver']['stop']['max_iterations'] = DATES[-1]
    assert current == archived, config

    for seed, ev in SEEDS:
        states[seed] = digest(HISTORY / f'{game}-{seed}.state')
        data, _, meta = run_files(HISTORY, game, seed, ev, 'warm', states[seed])
        (_, judges), = checkpoints(data, game, seed, ev, 'native', (FORK,), ids, paths)
        cp, nodes = judges[0]
        assert cp.seconds == meta['seconds'] and nodes.keys() == ids.keys(), data
        warm[seed] = nodes, meta['data']
    assert all(nodes.keys() == ids.keys() for nodes, _ in warm.values()), game

    for seed, old_ev in SEEDS:
        ev = old_ev + SHIFT
        other, = (s for s, _ in SEEDS if s != seed)
        nodes, cohort_sha = warm[other]
        cohort = list(live.frozen_cohort(nodes, paths))
        expected_counts = None
        for arm, (mode, regret_multiplier) in ARMS.items():
            data, log, meta = run_files(RUN, game, seed, ev, arm, states[seed])
            assert digest(log) == meta['log'], log
            assert (meta['run']['config'], meta['run']['binary']) == (config_sha, binary), data
            panels = physical(PhysicalLog(log), 'native')
            assert tuple(panels) == DATES, log
            seconds = 0
            for t, judges in checkpoints(data, game, seed, ev, arm, DATES, ids, paths):
                cp, nodes = judges[0]
                assert nodes.keys() == ids.keys() == warm[other][0].keys(), (data, t)
                assert cp.seconds > seconds, (data, t)
                seconds = cp.seconds
                x, counts, _ = panels[t]
                if expected_counts is None:
                    expected_counts = counts
                np.testing.assert_array_equal(counts, expected_counts, err_msg=f'{data}, {t}')
                samples[game, seed, arm, str(t)] = dict(metrics(judges, x, cohort),
                                                       seconds=seconds, effective_t=t)
                ledger.append(dict(game=game, seed=seed, arm=arm, t=t, seconds=seconds,
                                   eval_seed=ev, physical_seed=ev + 1200001, deals_seed=ev + 1200002,
                                   boards=len(counts), accepted=counts.sum(), cohort_seed=other,
                                   cohort_t=FORK, cohort_data=cohort_sha, state=states[seed],
                                   training_mode=mode or 'native', regret_multiplier=regret_multiplier,
                                   config=config_sha, binary=binary, data=meta['data'], log=meta['log']))
                if t == DATES[-1]:
                    ranges.extend(rfi_ranges(game, seed, ev, arm, nodes))
            assert seconds == meta['seconds'], data
    return samples


def align_time(samples, games):
    for game in games:
        for seed, _ in SEEDS:
            cap = min(samples[game, seed, a, str(DATES[-1])]['seconds'] for a in ARMS)
            for arm in ARMS:
                lo, hi = (samples[game, seed, arm, str(t)] for t in DATES)
                start, end = lo['seconds'], hi['seconds']
                if cap < start:
                    values = None
                elif cap == start:
                    values = lo
                elif cap == end:
                    values = hi
                else:
                    assert start < cap < end
                    f = (cap - start) / (end - start)
                    values = {k: (1 - f) * v + f * hi[k] for k, v in lo.items()}
                    values['seconds'] = cap
                yield (game, seed, arm, 'time'), cap, values


def summarize(samples, games, fields):
    for game, subset in [('ALL', games), *((g, [g]) for g in games)]:
        keys = [(g, seed) for g in subset for seed, _ in SEEDS]
        for match in MATCHES:
            for arm, ref in CONTRASTS:
                pairs = [(seed, samples[g, seed, arm, match], samples[g, seed, ref, match]) for g, seed in keys]
                valid = [(seed, a, b) for seed, a, b in pairs if a is not None and b is not None]
                n = len(valid)
                status = 'ok' if n == len(pairs) else 'partial_overlap' if n else 'no_overlap'
                row = dict(game=game, match=match, arm=arm, reference=ref, status=status,
                           pairs=len(pairs), valid_pairs=n, seed_banks=len({seed for seed, _, _ in valid}))
                for m in fields:
                    x, y = (np.asarray([p[i][m] for p in valid]) for i in (1, 2))
                    delta = x - y
                    row[m] = x.mean() if n else None
                    row[m + '_ref'] = y.mean() if n else None
                    row[m + '_delta'] = delta.mean() if n else None
                    if m == 'seconds' or m.endswith(('_nash', '_abs')):
                        base = row[m + '_ref']
                        row[m + '_ratio'] = row[m] / base if base else None
                    if m.startswith('physical'):
                        if n:
                            # Sum paired differences at each board index within a seed bank first.
                            # Games sharing a bank are not independent; each game/seed pair has equal weight.
                            banks = defaultdict(list)
                            for (seed, _, _), d in zip(valid, delta, strict=True):
                                banks[seed].append(d)
                            se = math.sqrt(sum(np.sum(ds, axis=0).var(ddof=1) for ds in banks.values())
                                           / delta.shape[1]) / n
                            diff = row[m + '_delta']
                            row.update({m + '_se': se, m + '_low': diff - 1.98 * se, m + '_high': diff + 1.98 * se})
                            delta = delta.mean(axis=1)
                        else:
                            row.update({m + suffix: None for suffix in ('_se', '_low', '_high')})
                    row[m + '_lower'] = int((delta < 0).sum())
                yield row


def grade(games):
    ledger, ranges, samples = [], [], {}
    binary = digest(BIN)
    for game in games:
        samples.update(read_game(game, binary, ledger, ranges))
    fields = tuple(next(iter(samples.values())))
    targets = {}
    for key, cap, values in align_time(samples, games):
        samples[key] = values
        targets[key] = cap
    scores = [dict(game=g, seed=s, arm=a, match=m, target_seconds=targets.get((g, s, a, m)),
                   status='no_overlap' if values is None else 'ok',
                   **{k: None if values is None else np.mean(values[k]) for k in fields})
              for (g, s, a, m), values in samples.items()]
    summary = list(summarize(samples, games, fields))
    OUT.mkdir(parents=True, exist_ok=True)
    for name, rows in [('scores', scores), ('summary', summary), ('ranges', ranges), ('ledger', ledger)]:
        save(OUT / f'sparse-{name}.csv', rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('games', nargs='*', metavar='GAME')
    args = parser.parse_args()
    games = list(dict.fromkeys(args.games or GAMES))
    if any(game not in GAMES for game in games):
        parser.error(f'GAME must be one of {", ".join(GAMES)}')
    grade(games)
