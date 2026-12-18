"""Score pre-registered seat and class predictions from local self3 outputs."""
import argparse
import json
import math
from pathlib import Path

DEFAULT = Path('E:/solvers-data/p2-verify/self3')
FORMS = ('P0', 'B0', 'B', 'C', 'Ca')


def mean(values, weights):
    total = sum(weights)
    if total <= 0:
        raise ValueError('seat has zero class weight')
    return sum(v * w for v, w in zip(values, weights)) / total


def same_sign(a, b):
    return (a > 0 and b > 0) or (a < 0 and b < 0) or (a == 0 and b == 0)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--directory', type=Path, default=DEFAULT)
    args = parser.parse_args()
    def load(name):
        return json.loads((args.directory / name).read_text(encoding='utf-8'))
    manifest = load('manifest.json')
    calibration = load('l1_calibration.json')
    cache = {}
    def output(name):
        if name not in cache:
            obj = load(manifest['files'][name]['output'])
            if obj['version'] != 'self3-output-v1' or obj['name'] != name:
                raise ValueError(f'invalid output: {name}')
            names = obj['class_names']
            if len(names) != 169 or len(set(names)) != 169:
                raise ValueError(f'invalid class names: {name}')
            obj['by_seat'] = {s['seat']: {k: dict(zip(names, s[k], strict=True)) for k in ('weight', 'value', 'checkdown', 'equity', 'share', 'win_value', 'lose_value')} for s in obj['seats']}
            cache[name] = obj
        return cache[name]
    def seat(name, s, classes):
        data = output(name)['by_seat'][s]
        if set(data['weight']) != set(classes):
            raise ValueError(f'class mismatch: {name}')
        return {k: [v[c] for c in classes] for k, v in data.items()}
    def correction(name, s):
        classes = output(name)['class_names']
        d = seat(name, s, classes)
        return mean([a-b for a, b in zip(d['value'], d['checkdown'])], d['weight'])
    checks = {}
    for opener, name in manifest['calibration'].items():
        tool = correction(name, 2)
        reference = calibration[name]
        ratio = tool / reference if reference else None
        ok = same_sign(tool, reference) and ratio is not None and 0.5 <= ratio <= 2
        checks[opener] = {'leaf': name, 'tool': tool, 'l1': reference, 'ratio': ratio, 'pass': ok}
    numer = dict.fromkeys(FORMS, 0.0)
    auxiliary = dict.fromkeys(FORMS, 0.0)
    denominator = 0.0
    bb_checks = {f: [] for f in FORMS}
    leaves = []
    for leaf in manifest['leaves']:
        name, x, reach = leaf['name'], leaf['raiser'], leaf['reach']
        classes = output(name)['class_names']
        active = {s: seat(name, s, classes) for s in output(name)['by_seat']}
        partners = {int(s): h for s, h in leaf['partners'].items()}
        if set(active) != {x, *partners}:
            raise ValueError(f'partner seats do not match {name}')
        hu = {y: {s: seat(h, s, classes) for s in (x, y)} for y, h in partners.items()}
        hweights = {y: manifest['files'][h]['reach'] for y, h in partners.items()}
        if sum(hweights.values()) <= 0:
            raise ValueError(f'zero partner reach: {name}')
        g = {y: {s: mean([a-b for a, b in zip(d['value'], d['checkdown'])], d['weight']) for s, d in seats.items()} for y, seats in hu.items()}
        adjusted = {y: {s: v - (g[y][x] + g[y][y]) / 2 for s, v in pair.items()} for y, pair in g.items()}
        b0 = {x: sum(pair[x] for pair in g.values()), **{y: g[y][y] for y in partners}}
        b = {x: sum(hweights[y] * adjusted[y][x] for y in partners) / sum(hweights.values()), **{y: adjusted[y][y] for y in partners}}
        ratios = {}
        for s in active:
            ys = list(partners) if s == x else [s]
            denom = sum(hweights[y] for y in ys)
            ratios[s] = [sum(hweights[y] * (hu[y][s]['share'][c] / hu[y][s]['equity'][c] if hu[y][s]['equity'][c] >= 0.02 else 1.0) for y in ys) / denom for c in range(169)]
        original_equity = sum(mean(d['equity'], d['weight']) for d in active.values())
        raw = {s: [e * r for e, r in zip(d['equity'], ratios[s])] for s, d in active.items()}
        raw_total = sum(mean(raw[s], d['weight']) for s, d in active.items())
        if raw_total == 0:
            raise ValueError(f'cannot normalize zero realized equity: {name}')
        scale = original_equity / raw_total
        # Ca: the same realization, normalized by one additive equity shift shared by the seats (stable when raw_total is near 0).
        shift = (original_equity - raw_total) / len(active)
        records = {}
        for s, d in active.items():
            truth_class = [a-b for a, b in zip(d['value'], d['checkdown'])]
            truth = mean(truth_class, d['weight'])
            pc = [(scale * r - e) * (win - lose) for r, e, win, lose in zip(raw[s], d['equity'], d['win_value'], d['lose_value'])]
            pa = [(r + shift - e) * (win - lose) for r, e, win, lose in zip(raw[s], d['equity'], d['win_value'], d['lose_value'])]
            predictions = {'P0': [0.0] * 169, 'B0': [b0[s]] * 169, 'B': [b[s]] * 169, 'C': pc, 'Ca': pa}
            seat_predictions = {f: mean(v, d['weight']) for f, v in predictions.items()}
            denominator += reach * abs(truth)
            for f in FORMS:
                numer[f] += reach * abs(seat_predictions[f] - truth)
                auxiliary[f] += reach * mean([abs(a-b) for a, b in zip(predictions[f], truth_class)], d['weight'])
                if s == 2:
                    bb_checks[f].append({'leaf': name, 'truth': truth, 'prediction': seat_predictions[f], 'pass': same_sign(truth, seat_predictions[f])})
            records[str(s)] = {'truth': truth, 'predictions': seat_predictions, 'class_truth': dict(zip(classes, truth_class)), 'class_predictions': {f: dict(zip(classes, v)) for f, v in predictions.items()}}
        leaves.append({'name': name, 'reach': reach, 'seats': records, 'g': g, 'normalization': scale})
    if denominator == 0:
        raise ValueError('all true seat corrections are zero; relative E is undefined')
    total_weight = sum(l['reach'] * len(l['seats']) for l in leaves)
    scores = {f: {'E': numer[f] / denominator, 'class_absolute_error': auxiliary[f] / total_weight, 'class_error_vs_P0': auxiliary[f] / auxiliary['P0'] if auxiliary['P0'] else None, 'bb_signs': bb_checks[f], 'all_bb_signs': len(bb_checks[f]) == len(leaves) and all(c['pass'] for c in bb_checks[f])} for f in FORMS}
    for f in FORMS:
        scores[f]['criterion_pass'] = scores[f]['E'] <= 0.5 and scores[f]['all_bb_signs']
    gate = all(v['pass'] for v in checks.values()) and len(checks) == 4
    eligible = next((f for f in ('B', 'C') if scores[f]['criterion_pass']), None)
    report = {'calibration_gate': gate, 'calibration': checks, 'forms': scores, 'preferred_form': eligible if gate else None, 'reference_only': not gate, 'leaves': leaves}
    (args.directory / 'score.json').write_text(json.dumps(report, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    lines = ['# Self3 score', '', f'Calibration gate: {"PASS" if gate else "FAIL (comparison is reference only)"}', '', '| Opener | H | tool g | L1 g | ratio | pass |', '|---|---|---:|---:|---:|---|']
    for opener, c in checks.items():
        lines.append(f"| {opener} | {c['leaf']} | {c['tool']:.6g} | {c['l1']:.6g} | {c['ratio'] if c['ratio'] is not None else 'undefined'} | {c['pass']} |")
    lines += ['', '| Form | E | BB signs | criterion | class absolute error | vs P0 |', '|---|---:|---|---|---:|---:|']
    for f, v in scores.items():
        lines.append(f"| {f} | {v['E']:.6g} | {v['all_bb_signs']} | {v['criterion_pass']} | {v['class_absolute_error']:.6g} | {v['class_error_vs_P0']} |")
    lines += ['', f'Preferred eligible form: {report["preferred_form"] or "none"}', '']
    for leaf in leaves:
        lines += [f"## {leaf['name']} (reach {leaf['reach']:.6g})", '', '| Seat | T | P0 | B0 | B | C |', '|---:|---:|---:|---:|---:|---:|']
        for s, row in leaf['seats'].items():
            lines.append('| ' + ' | '.join([s, f"{row['truth']:.6g}"] + [f"{row['predictions'][f]:.6g}" for f in FORMS]) + ' |')
        lines.append('')
    (args.directory / 'score.md').write_text('\n'.join(lines), encoding='utf-8')
    print('Calibration gate:', gate, 'preferred:', report['preferred_form'])
    for f in FORMS:
        print(f, scores[f]['E'], 'BB signs:', scores[f]['all_bb_signs'])


if __name__ == '__main__':
    main()
