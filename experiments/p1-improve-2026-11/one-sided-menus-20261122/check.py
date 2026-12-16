import hashlib, json, pathlib, tomllib

ROOT = pathlib.Path(__file__).resolve().parents[3]
RUN = ROOT / 'runs/p1-menus-1122'
DEST = RUN / 'summary.json'
CASES = ('dry', 'paired', 'flush', 'turn')
def load(p): return json.loads(p.read_text(encoding='utf-8'))
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    if DEST.exists():
        raise FileExistsError(DEST)
    result = {}
    for case in CASES:
        data = {}
        configs = {}
        for seat in ('full', 'oop', 'ip'):
            name = case + '-' + seat
            configs[seat] = tomllib.loads((RUN / (name + '.toml')).read_text(encoding='utf-8'))
            r = load(RUN / name / 'run.json')
            v = load(RUN / (name + '-validate.stdout'))
            t = load(RUN / (name + '-tree.stdout'))
            meta = load(RUN / (name + '-solve.meta.json'))
            assert meta['exit'] == 0 and v['status'] == 'valid'
            assert abs(r['evP0'] + r['evP1'] - v['start']['pot']) < 1e-5
            assert abs(r['explP0'] + r['explP1'] - r['nashConv']) < 1e-8
            data[seat] = {'run': r, 'pot': v['start']['pot'], 'nodes': v['resources']['nodes'], 'storage_bytes': v['resources']['f32Bytes'], 'tree': t, 'elapsed_seconds': meta['seconds'], 'solution_bytes': (RUN / name / 'solution.sol').stat().st_size, 'config_sha256': sha(RUN / (name + '.toml'))}
        full = data['full']
        for seat in ('oop', 'ip'):
            assert {k:v for k,v in configs[seat].items() if k != 'tree'} == {k:v for k,v in configs['full'].items() if k != 'tree'}
        assert configs['full']['economics'] == {'kind': 'cash', 'rake': {'rate': 0, 'cap': 0}}
        for seat in ('full', 'oop', 'ip'):
            script = configs[seat]['tree']['script']
            assert 'replace bet [33%, 75%, a]' in script and 'replace raise [a]' in script
            assert ('when !in_position { replace bet [33%, a] }' in script) == (seat == 'oop')
            assert ('when in_position { replace bet [33%, a] }' in script) == (seat == 'ip')
        indexed = {n['history']: n for n in full['tree']}
        assert len(indexed) == len(full['tree'])
        for seat in ('oop', 'ip'):
            d = data[seat]
            assert d['pot'] == full['pot']
            counts = {'opponent_nodes': 0, 'restricted_nodes': 0, 'opponent_facing_bet': 0, 'removed_action_nodes': 0}
            for n in d['tree']:
                f = indexed[n['history']]
                assert n['actor'] == f['actor'] and n['street'] == f['street'] and n['pot'] == f['pot']
                assert set(n['actions']) <= set(f['actions'])
                if n['actor'] != seat:
                    assert n['actions'] == f['actions'], (case, seat, n, f)
                    counts['opponent_nodes'] += 1
                    counts['opponent_facing_bet'] += 'fold' in n['actions']
                else:
                    counts['restricted_nodes'] += 1
                    counts['removed_action_nodes'] += n['actions'] != f['actions']
            assert counts['removed_action_nodes'] and counts['opponent_facing_bet']
            d['support_check'] = counts
        p = full['pot']
        def br(d, i): return d['run']['evP' + str(i)] + d['run']['explP' + str(i)]
        f = br(full, 0) + br(full, 1) - p
        assert abs(f - full['run']['nashConv']) < 1e-5
        upper = br(data['oop'], 1) + br(data['ip'], 0) - p
        lower_raw = p - br(data['ip'], 1) - br(data['oop'], 0)
        assert upper >= -1e-5 and lower_raw <= upper + 1e-5
        result[case] = {'pot': p, 'full_identity_gap': f, 'certificate_upper': upper, 'abstraction_lower': max(0, lower_raw), 'abstraction_upper': upper, 'unclipped_lower': lower_raw, 'solver_error_budget': data['oop']['run']['nashConv'] + data['ip']['run']['nashConv'], 'paired_elapsed_seconds': data['oop']['elapsed_seconds'] + data['ip']['elapsed_seconds'], 'solves': {seat: {k:v for k,v in d.items() if k != 'tree'} for seat,d in data.items()}}
    DEST.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')
    for c, d in result.items():
        print(c, 'bracket BB', round(d['abstraction_lower'],6), round(d['abstraction_upper'],6), 'full gap', round(d['full_identity_gap'],6), 'time', round(d['paired_elapsed_seconds'],3), 'support', d['solves']['oop']['support_check'], d['solves']['ip']['support_check'])
if __name__ == '__main__': main()
