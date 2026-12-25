"""Measure the scoring regression, not a change of PF, HU, T3, or the learning rule."""
from argparse import ArgumentParser
import json
from math import fsum, isclose, isfinite
from pathlib import Path
from statistics import mean

from anchor_score import ESTIMATORS
from balance_deep import PLANS, checksum, load, replay, write
from compare import CLASSES
from transfer_loss import price_rows
from transfer_scores import cohort


NEW = {'U': (202031,), 'B': (202035,), 'A': (202041, 202043)}
METHODS = ('unit', 'current', 'anchor')
SEATS = ('BTN', 'SB', 'BB', 'UTG', 'HJ', 'CO')
HIGH = 202051
HIGH_RUNS = ('negative', str(HIGH))


def high_bank(a, create=False):
    src = a.study/PLANS['U'][1]
    bank = a.study/'study202/dense3'
    before = (src/'input.toml').read_bytes()
    if before.count(b'eval_boards = 48\n') != 1:
        raise ValueError('different starting board count')
    cfg = before.replace(b'eval_boards = 48\n', b'eval_boards = 1024\n')
    spec = load(src/'trial.json')
    target = load(a.records/'balance-deep-U.json')['bank']
    if create:
        bank.mkdir()
        (bank/'input.toml').write_bytes(cfg)
        for name in target['sha256']:
            if name != 'input.toml':
                (bank/name).hardlink_to(src/name)
    hashes = dict(target['sha256'], **{'input.toml':checksum(bank/'input.toml')})
    keep = ('case','seed','arm','mode','first','prefix','threads','window','eval_seed')
    meta = dict({k:spec[k] for k in keep}, config=hashes['input.toml'], eval_boards=1024, parent=checksum(src/'trial.json'))
    if create:
        write(bank/'trial.json',meta)
    if load(bank/'trial.json') != meta or (bank/'input.toml').read_bytes() != cfg:
        raise ValueError('only change eval_boards')
    return bank, dict(target, sha256=hashes, eval_boards=1024)


def generate(a, binary, cache):
    if checksum(binary) != load(a.records/'anchor-G.json')['bank']['binary']:
        raise ValueError('use the original four-fit build')
    for c, seeds in NEW.items():
        src, bank, *_ = PLANS[c]
        for seed in seeds:
            dest = a.study/'study202'/str(seed)
            profiles = [a.study/src.format(g)/'pf-all.json' for g in 'ab']
            write(dest/'prices.json', replay(binary, cache, a.study/bank, dest, profiles, seed=seed))
    bank, _ = high_bank(a, create=True)
    for g,folder in zip('ab',HIGH_RUNS,strict=True):
        dest = a.study/'study202'/folder
        profile = a.study/PLANS['U'][0].format(g)/'pf-all.json'
        write(dest/'prices.json', replay(binary, cache, bank, dest, [profile], seed=HIGH))


def blocks(c, i):
    if c == 'G':
        if not i:
            yield 'study99/G', 69000
            yield 'study114/base', 71400
        else:
            yield 'study113/b', 69000
            yield 'study116', 71510
    else:
        if c != 'A':
            yield f'study99/{c}', PLANS[c][-1]
        for seed in NEW[c]:
            yield f'study202/{seed}', seed


def read_pair(a, folder, first, c, reference, digest, fixed):
    base = a.study/folder
    log = base/'prices' if (base/'prices').is_dir() else base
    prices = load(base/'prices.json')
    target = reference['bank']
    if first == HIGH:
        _, target = high_bank(a)
    if c == 'G' and first != 69000:
        target = load(a.records/'six-early.json')['trial']
        if any(v != reference['bank']['sha256'][k] for k,v in target['sha256'].items() if k != 'input.toml'):
            raise ValueError('changed six-seat continuation')
    if (any(prices[k] != target[k] for k in ('sha256', 'threads', 'eval_boards')) or prices['eval_seed'] != first
            or prices['binary'] != load(a.records/'anchor-G.json')['bank']['binary'] or prices['profiles'].count(digest) != 1):
        raise ValueError(f'changed inputs in {folder}')
    index = prices['profiles'].index(digest)
    game = PLANS[c][2]
    count = game.seats * len(ESTIMATORS)
    fit = [json.loads(x.split('ANCHOR ',1)[1]) for x in (log/'stderr.log').read_text(encoding='utf8').splitlines() if 'ANCHOR ' in x]
    if len(fit) != len(prices['scores'])*count:
        raise ValueError('partial replay')
    pair = []
    for rep in range(2):
        pos = index*2+rep
        part = fit[pos*count:(pos+1)*count]
        src = prices['scores'][pos]
        if src['seed'] != first+rep or src['name'] != f'control{index}-all':
            raise ValueError('mismatched draw')
        path = log/f"{src['name']}-{src['seed']}.jsonl.zst"
        quotes = price_rows(path)
        if quotes.keys() != fixed.keys():
            raise ValueError('missing opening seat')
        for s, (line, keys) in fixed.items():
            q = quotes[s]
            if (q['path'] != line or q['actions'] != ['fold', f'raise-to:{game.opening}'] or
                    any(q['reach'][k] <= 0 for k in keys)):
                raise ValueError('missing opening hand')
        result = {}
        for k in ESTIMATORS:
            seats = [x for x in part if x['fit'] == k]
            if [r['seat'] for r in seats] != list(range(game.seats)):
                raise ValueError('missing seat')
            ev = {}
            for r, original in zip(seats, src['eval']['seats'], strict=True):
                if k == 'lab' and (r['gain'], r['value'], r['held']) != (original['gain'], original['value'], original['held_gain']):
                    raise ValueError('reference score mismatch')
                if not r['open']:
                    continue
                row, = r['open']
                s = r['seat']
                raw = row['ev']
                if row['path'] != quotes[s]['path'] or len(raw) != 338 or not all(map(isfinite, raw)):
                    raise ValueError('invalid quote')
                if k == 'lab' and any(not isclose(x,y,rel_tol=1e-7,abs_tol=1e-10) for x,y in zip(raw, (v for q in quotes[s]['ev'] for v in q), strict=True)):
                    raise ValueError('reference action mismatch')
                ev[s] = [v-u for u,v in zip(raw[::2],raw[1::2],strict=True)]
            if ev.keys() != fixed.keys():
                raise ValueError('incomplete RFI matrix')
            result[k] = dict(ev=ev, conv=mean(r['gain'] for r in seats), held=mean(r['held'] for r in seats))
        result.pop('lab')
        pair.append(dict(draw=src['seed'], boards=prices['eval_boards'], file=checksum(path), result=result))
    return pair


def panel(draws, refs, fixed):
    # Independent labels: the other pair, or the other replicate within the 24-board six-seat pair.
    def avg(r, method, s, h):
        return mean(t['result'][method]['ev'][s][h] for t in r)
    hands = []
    for s, (path, weights) in fixed.items():
        seat = 'CO' if s == 3 and len(fixed) == 2 and not path else SEATS[s]
        for h, w in weights.items():
            values = {m:[d['result'][m]['ev'][s][h] for d in draws] for m in METHODS}
            labels = {m:[avg(group,m,s,h) for group in refs] for m in ('unit','current')}
            hands.append(dict(seat=seat, hand=CLASSES[h], weight=w, values=values, labels=labels))
    def weighted(fn):
        return fsum(r['weight']*fn(r) for r in hands)/fsum(r['weight'] for r in hands)
    def metric(fn):
        return weighted(lambda r: mean(fn(r['values'], r['labels'], j) for j in range(2)))
    scores = {}
    for m in METHODS:
        scores[m] = dict(conv=mean(t['result'][m]['conv'] for t in draws), held=mean(t['result'][m]['held'] for t in draws),
            signed=metric(lambda v,l,j:v[m][j]), absolute=metric(lambda v,l,j:abs(v[m][j])),
            plus=[sum(r['values'][m][j]>0 for r in hands) for j in range(2)],
            delta=metric(lambda v,l,j:abs(v[m][j]-v['unit'][j])),
            repeat=weighted(lambda r:(r['values'][m][0]-r['values'][m][1])**2/2),
            flips=sum((x>0)!=(y>0) for r in hands for x,y in zip(r['values'][m],r['values']['unit'],strict=True)),
            mse={k:metric(lambda v,l,j:(v[m][j]-l[k][j])**2) for k in ('unit','current')},
            decision=metric(lambda v,l,j:((v['unit'][j]>0)-(v[m][j]>0))*l['unit'][j]))
    return dict(hands=hands, scores=scores)


def study(a, c, i):
    path = a.records/f'balance-deep-{c}.json'
    base = load(path)
    src, _, game, _, _ = PLANS[c]
    files = [a.study/src.format(g)/'pf-all.json' for g in 'ab']
    training = base['training']
    if [checksum(f) for f in files] != [t['before'] for t in training]:
        raise ValueError('changed training profile')
    fixed = [cohort(f, f'raise-to:{game.opening}') for f in files]
    union = {s:(p,w | fixed[1][s][1]) for s,(p,w) in fixed[0].items()}
    pairs = [read_pair(a,folder,seed,c,base,training[i]['before'],union) for folder,seed in blocks(c,i)]
    seeds = [t['seed'] for t in training]+[base['bank']['seed']]+[d['draw'] for pair in pairs for d in pair]
    if len(set(seeds)) != 7:
        raise ValueError('reused seed')
    if c == 'U':
        if {HIGH, HIGH+1}.intersection(seeds):
            raise ValueError('not a fresh high-count comparison')
        pairs.append(read_pair(a,f'study202/{HIGH_RUNS[i]}',HIGH,c,base,training[i]['before'],union))
    for j, pair in enumerate(pairs):
        if j == 2 or (c == 'G' and j):
            refs = [[pair[1]], [pair[0]]]
        else:
            refs = [pairs[1-j]]*2
        own = panel(pair, refs, fixed[i])
        other = panel(pair, refs, fixed[1-i])
        if c == 'G' or (not j and c != 'A'):
            if c == 'G':
                prev = load(a.records/('six-control.json' if j else 'six-effect.json'))['data'][i]['all']
            else:
                prev = [r['estimates'] for r in load(a.records/f'anchor-{c}.json')['results'] if r['learner']==i and r['profile']=='all']
            for m in METHODS:
                for key in ('conv','held','signed','absolute'):
                    if abs(mean(r[m][key] for r in prev)-own['scores'][m][key])>1e-10:
                        raise ValueError('archived result differs')
        result = dict(code=c, seed=training[i]['seed'], bank=seeds[2], source=checksum(path), boards=pair[0]['boards'],
                      draws=[t['draw'] for t in pair], targets=[[v['draw'] for v in t] for t in refs],
                      files=[d['file'] for d in pair], own=own, other=other)
        if len(pairs) == 3 and j < 2:
            for key,g in [('own',i), ('other',1-i)]:
                result[key]['high'] = panel(pair,[pairs[2]]*2,fixed[g])['scores']
        yield result


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('study', type=Path)
    p.add_argument('records', type=Path)
    p.add_argument('--generate', nargs=2, type=Path, metavar=('BINARY','CACHE'))
    p.add_argument('--check', action='store_true')
    a = p.parse_args()
    if a.generate:
        generate(a,*a.generate)
    rows = [x for c in 'BUAG' for i in range(2) for x in study(a,c,i)]
    dest = a.records/'rfi-fit.json'
    if a.check:
        if load(dest) != rows:
            raise ValueError('different paired RFI estimates')
    else:
        write(dest,rows)
    print('RFI pairs',len(rows),'hand/draw observations',sum(2*len(r['own']['hands']) for r in rows))
