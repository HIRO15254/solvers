"""Check retained evidence with direct f64 tree paths, without constructing an LP."""
import argparse
from fractions import Fraction
from pathlib import Path

from measure import CAPS, authenticate_inputs, previous, read, require, score_matches_margin, stop
from hand_screen import by_hand


def verify(capture, scratch, evidence):
    stop()
    previous.set_limits(4)
    import numpy as np

    evidence = read(evidence)
    require(set(evidence) == set(CAPS), 'missing cap')
    panel = {}
    for case in CAPS:
        stop()
        _, _, game, source, _, _ = authenticate_inputs(case, capture)
        m = previous.Original(game, source['configured_rake'], np)
        acquired = read(capture / case / 'acquire.stdout.json')['targets']
        early, latest = [m.columns(s['policy']) for s in acquired]
        latest_score = m.score(acquired[-1]['policy'])
        require(set(evidence[case]) == {'0', '1'}, 'missing mixed seat')
        panel[case] = {}
        for seat, saved in evidence[case].items():
            stop()
            hero = int(seat)
            opp = 1 - hero
            proof = saved['certificate']
            dual = {int(i): np.asarray(v) for i, v in proof['opposite_response_action_masses'].items()}
            require(set(dual) == {i for i in latest if m.nodes[i]['actor'] == opp}, 'incomplete dual witness')
            feasible = dict(latest)
            for i, values in dual.items():
                mass = values.clip(min=0.)
                sums = mass.sum(axis=0)
                rows = np.divide(mass, sums, out=latest[i].copy(), where=sums > 0.)
                require(rows.shape == latest[i].shape and np.all(rows >= 0.)
                        and np.max(np.abs(rows.sum(axis=0) - 1.)) < 1e-14, 'infeasible response column')
                feasible[i] = rows
            def response_plane(own):
                return by_hand(m, hero, own, feasible, opp) - by_hand(m, hero, own, latest, None)
            raw_oop_or_ip_br = latest_score['br_bb'][hero] - m.offset[hero]
            checked_lower = max(0., raw_oop_or_ip_br + float(np.minimum(response_plane(early), response_plane(latest)).sum()))
            folder = scratch / case / seat
            delivery = saved['delivery']
            sample = read(folder / 'candidate.json')
            require(previous.sha(folder / 'candidate.json') == delivery['policy_sha256']
                    and previous.digest(sample['policy']) == delivery['policy_rows_sha256']
                    and sample['compatibility_hash'] == source['compatibility_hash'], 'candidate artifact changed')
            exact_fixed = m.columns(sample['policy'])
            require(all(np.max(np.abs(exact_fixed[i] - latest[i])) <= 3e-16 for i in feasible if i in dual),
                    'fixed seat changed after delivery')
            candidate_score = m.score(sample['policy'])
            checked_upper = sum(candidate_score['gain_bb'])
            raw_replay = folder / 'stock-replay.stdout.json'
            replay = read(raw_replay)
            require(previous.sha(raw_replay) == delivery['stock']['raw_stdout_sha256']
                    and replay['iterations'] == 0 and replay['compatibility_hash'] == source['compatibility_hash']
                    and replay['metrics'] == delivery['stock']['metrics']
                    and previous.digest(replay['policy']) == delivery['readback_rows_sha256'], 'stock receipt changed')
            readback = m.score(replay['policy'])
            native_errors = score_matches_margin(m, readback, replay['metrics'])
            score_matches_margin(m, candidate_score, replay['metrics'])
            lower, upper, bench = [Fraction(*proof[f'fraction_exact_{key}']) for key in ('lower', 'upper', 'latest')]
            require(lower <= upper and lower <= bench and bench > 0, 'invalid exact interval')
            expected = 'qualifies' if upper <= bench / 2 else 'reject' if lower > bench / 2 else 'unresolved'
            independent_errors = {'lower': abs(float(lower) - checked_lower), 'upper': abs(float(upper) - checked_upper),
                                  'latest': abs(float(bench) - sum(latest_score['gain_bb']))}
            require(max(independent_errors.values()) < 2e-12 and expected == proof['status'], 'certificate mismatch')
            panel[case][seat] = {'verdict': expected, 'original_game_tree_abs_errors_bb': independent_errors,
                                 'stock_readback_abs_errors_bb': native_errors}
            print(case, seat, expected, independent_errors, flush=True)
    return panel


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('capture', type=Path)
    p.add_argument('scratch', type=Path)
    p.add_argument('evidence', type=Path)
    p.add_argument('output', type=Path)
    args = p.parse_args()
    report = verify(args.capture, args.scratch, args.evidence)
    stop()
    previous.emit(args.output, {'audit_lf_sha256': previous.source_hash(Path(__file__)),
                                'measurement_lf_sha256': previous.source_hash(args.evidence), 'cases': report})
