"""Price the first blocked IP call at fixed 8-max strategies. No solve or strategy edits."""
import base64
import gzip
from io import BytesIO, TextIOWrapper
from itertools import combinations
import json
from math import comb

import numpy as np

from compare import Document, CLASSES
from id_persistence import checksum, load, write
from seat_bunching import (CLASS, X, Y, matrix, exact, live_after, live_joint, class_mass,
                            sampled, uniform_deals, se)
from seat_similarity import SEATS, ACTORS, W
from seat_capacity import RECORDS, STUDY

F, R, C = 'fold', 'raise-to:3', 'call:3'


def deal_mass(events):
    """Joint mass for each class at the next seat (before it acts)."""
    if len(events) < 3:
        return exact(events)[0]
    # Every suit permutation has equal weight. Fix one representative of the first
    # hand, enumerate every disjoint second hand, integrate the third and fourth.
    a, b, c = events
    indices = np.unique(CLASS, return_index=True)[1]
    mass = np.zeros(len(CLASS))
    for block in np.array_split(indices, 16):
        i, j = np.nonzero((X[block, None] != X) & (X[block, None] != Y) &
                          (Y[block, None] != X) & (Y[block, None] != Y))
        first = block[i]
        live = live_after(np.column_stack((X[first], Y[first], X[j], Y[j])))
        weight = W[CLASS[first]] * a[X[first], Y[first]] * b[X[j], Y[j]]
        mass += live_joint(live, weight, c)
    return class_mass(mass, 48) / comb(50, 2)


def paths():
    for j in range(1, 6):
        for i in range(j):
            for count in range(min(1, j-i-1)+1):
                for flats in combinations(range(i+1, j), count):
                    yield tuple(R if k == i else C if k in flats else F for k in range(j))


def prices(page, wanted):
    # The public viewer stores (frequency, action EV in bb) as float32 pairs.
    html = page.read_bytes()
    start = html.index(b'const bytes=decode("') + len(b'const bytes=decode("')
    payload = base64.b64decode(memoryview(html)[start:html.index(b'"', start)], validate=True)
    del html
    rows = {}
    with TextIOWrapper(gzip.GzipFile(fileobj=BytesIO(payload)), encoding='utf8') as f:
        text = f.read(16384).split('"nodes":[', 1)[1]
        decoder = json.JSONDecoder()
        while len(rows) < len(wanted):
            if len(text) < 32768:
                text += f.read(65536)
            row, end = decoder.raw_decode(text)
            path = tuple(row['path'])
            if path in wanted:
                values = np.frombuffer(base64.b64decode(row['values']), '<f4').reshape(169,-1,2)
                rows[path] = row['acts'], values.astype(float)
            if text[end] == ']':
                break
            text = text[end+1:]
    if wanted != rows.keys():
        raise ValueError(f'missing prices: {wanted - rows.keys()}')
    return rows


def profile(key, folder, viewer, old):
    src = STUDY / folder / '2-1000.json'
    assert checksum(src) == old['source']
    paths_cc = list(paths())
    wanted = {p[:i] for p in paths_cc for i in range(len(p)+1)}
    ev = prices(STUDY/'public'/viewer, wanted)
    table = {}
    with src.open(encoding='utf8') as stream:
        for node in Document(stream).nodes():
            path = tuple(node['path'])
            if path not in wanted:
                continue
            acts, values = ev[path]
            prob = np.array(node['probabilities'])
            assert node['actor'] == ACTORS[len(path)] and node['actions'] == acts
            np.testing.assert_allclose(prob, values[:,:,0], atol=2/65535, rtol=0)
            np.testing.assert_allclose(prob.sum(1), 1, atol=1e-10, rtol=0)
            assert np.isfinite(values).all()
            table[path] = dict(zip(acts, prob.T, strict=True))
            if len(table) == len(wanted):
                break
    assert table.keys() == wanted
    rows = []
    batches = [uniform_deals(np.random.default_rng(21200+i), 2048) for i in range(16)]
    over_se = {}
    for path in paths_cc:
        events = np.array([matrix(table[path[:i]][a]) for i,a in enumerate(path)])
        if len(path) <= 3:
            mass = deal_mass(events)
        else:
            # Integrate the prior call (or lone open) and target jointly; sample
            # the other seats using identical deals for both strategies.
            last = path.index(C if C in path else R)
            events = np.roll(events, len(events)-1-last, axis=0)
            batch = np.stack([sampled(events, d[:,:len(path)-1]) for d in batches])
            mass = batch.mean(0)
            over_se[path] = batch @ table[path][C]
        if len(path) == 3:
            np.testing.assert_allclose(mass.sum(), exact(events[:2])[0] @ table[path[:2]][path[2]], rtol=0, atol=1e-12)
        p = table[path][C]
        acts, values = ev[path]
        assert len(acts) == 3 and acts[:2] == [F, C] and acts[2].startswith('raise-to:')
        gap = values[:,1,1] - np.maximum(values[:,0,1], values[:,2,1])
        weight = mass * p
        rate = weight.sum() / mass.sum()
        rows.append(dict(path=path, actor=SEATS[len(path)], opener=SEATS[path.index(R)],
                         prior=SEATS[path.index(C)] if C in path else None, raise_to=acts[2],
                         raw=float(W @ p), reach=mass.sum(), frequency=rate, called=weight.sum(),
                         favorable=weight @ np.maximum(gap,0), net=weight @ gap,
                         probs=p.tolist(), gap=gap.tolist(), by_class=weight.tolist()))
        print(key, path, SEATS[len(path)], 'CC %, per 10k, positive bb/100',
              *(round(x,5) for x in (100*rate,10000*weight.sum(),100*rows[-1]['favorable'])))
    groups = {}
    for name, end, last in [('CO',3,0), ('HJ',2,0), ('HJ_noCOover',2,4), ('HJ_noIPover',2,5),
                            ('any_noIPover',0,5), ('BTN',4,0)]:
        # Only the first disallowed action counts; a later overcall would be unreachable.
        selected = [r for r in rows if (r['prior'] is None and len(r['path']) <= end) or
                    (r['prior'] and r['path'].index(C) > end and len(r['path']) <= last)]
        groups[name] = {k:sum(r[k] for r in selected) for k in ('called','favorable','net')}
        estimates = [over_se[r['path']] for r in selected if r['path'] in over_se]
        groups[name]['se'] = float(se(sum(estimates, start=np.zeros(len(batches)))))
        print(key,name,groups[name])
    return dict(source=old['source'], viewer=viewer, rows=rows, groups=groups)


if __name__ == '__main__':
    old = load(RECORDS/'seat-similarity.json')['profiles']
    result = {k:profile(k, folder, viewer, old[k]) for k,folder,viewer in
              [('public','shelter','solution-large.html'),('standard','steady','solution-std1000.html')]}
    write(RECORDS/'cold-call.json', dict(hands=CLASSES, profiles=result))
