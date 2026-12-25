"""Dry-run IP cold-call restrictions on scratch inputs only; never invoke solve."""
import json
import tomllib
from hashlib import sha256

from seat_capacity import (BASE, STUDY, RECORDS, GIB, COMPONENTS, fixture,
                           replace_once, validate)
from id_persistence import checksum, load, write


def run():
    previous = load(RECORDS / 'seat-capacity.json')
    source = STUDY/BASE
    binary = STUDY/'study201/build/release/solvers.exe'
    assert checksum(source) == previous['base']['sha256'] and checksum(binary) == previous['binary_sha256']
    base = source.read_bytes().decode('utf8')
    original = tomllib.loads(base)
    directory = STUDY/'study212/size'
    directory.mkdir(exist_ok=True, parents=True)
    anchor = '  when flats >= 2 { remove call }'
    early = ['UTG1', 'LJ']
    tests = [(8,'HJ',early,[]), (8,'CO',early+['HJ'],[]),
             (8,'BTN',early+['HJ','CO'],[]), (7,'CO',['LJ','HJ'],[]), (7,'HJ',['LJ'],[]),
             (8,'HJ_noCOover',early,['CO']), (8,'HJ_noIPover',early,['CO','BTN']),
             (8,'any_noIPover',[],['LJ','HJ','CO','BTN']),
             (8,'overBTN',[],['LJ','HJ','CO']), (8,'overCO',[],['LJ','HJ','BTN']),
             (8,'overLate',[],['LJ','HJ']), (8,'overEarly',[],['CO','BTN'])]
    rows = []
    baseline = {}
    for n, first, seats, over in tests:
        if n not in baseline:
            control = directory/f'{n}p-control.toml'
            control.write_bytes(fixture(base, original, n, 32, 32, 'full'))
            rc, output, err, _ = validate(binary, directory, control)
            if rc:
                raise ValueError(err.read_text(encoding='utf8'))
            reference = load(output)
            prior = next(x for x in previous['rows'] if x['seats']==n and x['threads']==32)
            assert reference['configHash'] == prior['config_hash']
            assert reference['resources']['memoryEstimateBytes'] == prior['resources']['memoryEstimateBytes']
            baseline[n] = reference['tree']
        rules, expected = [], []
        for positions, condition in [(seats, ''), (over, 'flats == 1 && ')]:
            if not positions:
                continue
            pred = 'when aggressions == 1 && ' + condition + 'position in '
            rules.append(pred + '[' + ', '.join(positions) + '] { remove call }')
            expected.append('preflop ' + pred + json.dumps(positions) + ' { remove call }')
        rule = '\n  '.join(rules)
        for threads in (16, 20, 24, 32):
            scratch = fixture(base, original, n, threads, 32, 'full').decode('utf8')
            data = replace_once(scratch, anchor, anchor+'\n  '+rule)
            path = directory/f'{n}p-{first}-{threads}t.toml'
            path.write_bytes(data.encode('utf8'))
            rc, out, err, _ = validate(binary, directory, path)
            if rc:
                raise ValueError(err.read_text(encoding='utf8'))
            report = load(out)
            assert report['status']=='valid' and report['table']['players']==n
            assert report['effectiveConfig']['run']['threads']==threads
            assert report['effectiveConfig']['solver']['leaves']['boards']==32
            before = baseline[n]
            tree = report['tree']
            assert tree['rules'][3:3+len(expected)] == expected
            del tree['rules'][3:3+len(expected)]
            assert tree == before
            r = report['resources']
            total = r['memoryEstimateBytes']
            assert total == sum(r[k] for k in COMPONENTS)
            assert r['nodes'] < next(x['resources']['nodes'] for x in previous['rows'] if x['seats']==n)
            rows.append(dict(seats=n, first=first, rule=rule, threads=threads, blocked=seats, over=over,
                             sha256=sha256(data.encode('utf8')).hexdigest(), nodes=r['nodes'],
                             bytes=total, fits64=total<=64*GIB*4//5))
            print(path.stem, r['nodes'], round(total/GIB,3), rows[-1]['fits64'])
    return dict(source=previous['base'], binary_sha256=previous['binary_sha256'], rows=rows)


if __name__ == '__main__':
    write(RECORDS/'cold-capacity.json', run())
