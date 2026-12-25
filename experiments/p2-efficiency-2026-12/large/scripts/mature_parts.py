"""Disentangle the full matched-response allowance and the subsequent redistribution at T=240."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from bank_replay import replay
from full_next import error,oracle,prepare,transform
from long_bank import CASES,checksum,load,select,setup,strategies,write
from long_cross import FIELDS,contrast,measure,opener,rows


PARTS=('balance','allocate')


def make(study,records,c):
    root=study/'study153'/c
    root.mkdir(parents=True)
    report=[]
    for g in 'ab':
        src=study/'study151'/c/g
        prior=load(records/f'long-next-{c}-{g}.json')
        if (prior['steps']!=240 or checksum(src/'pf-all.json')!=prior['profiles']['following'] or
                checksum(src/'pf-combined.json')!=prior['profiles']['full']):
            raise ValueError('wrong timing or source')
        dest=root/f'{g}-balance.json'
        check=oracle(src,240,matched=dest)
        if any(v!=prior['check'][k] for k,v in check.items()):
            raise ValueError('different joint export')
        initial=load(src/'pf-all.json')
        p,w,_=prepare(initial)
        if error(p,prepare(load(src/'pf-next.json'))[0])!=0:
            raise ValueError('unexpected next step')
        match=load(dest)
        q=prepare(match)[0]
        drift=max(float(abs(w[k]@(p[k]-q[k])).max()) for k in p)
        shift=transform(initial,'redistribute')
        file=root/f'{g}-allocate.json'
        write(file,initial)
        delta=error(prepare(initial)[0],prepare(load(src/'pf-combined.json'))[0])
        # Matching never changes an actor's first decision on any path, even after earlier players act.
        visited={}
        for n in sorted(match['nodes'],key=lambda n:len(n['path'])):
            key=tuple(n['path'])
            prev=visited[key[:-1]] if key else 0
            seat=1<<n['actor']
            if not prev&seat and (p[key]!=q[key]).any():
                raise ValueError('first decision changed')
            visited[key]=prev|seat
        if not check['paired'] or delta<=0 or max(drift,shift['largest_shift'])>1e-10:
            raise ValueError('empty or unbalanced response')
        report.append(dict(learner=g,seed=prior['seed'],source=checksum(records/f'long-next-{c}-{g}.json'),check=check,
                           balance=checksum(dest),allocate=checksum(file),shift=shift['largest_shift'],matched_drift=drift,max_difference=delta))
    write(records/f'mature-parts-{c}.json',report)
    print('PARTS',c,[(x['check']['paired'],x['matched_drift'],x['max_difference']) for x in report],flush=True)


def score(a,c,root,tag,parts):
    game,_,_=setup(a.study,c)
    bank=a.study/'study152'/c/'bank'
    data=a.records/f'long-cross-{c}.json'
    source=load(data)
    baseline=source['matrix']['240']['240']['240']
    fp=a.records/f'long-bank-{c}.json'
    bank_info=load(fp)
    exports=a.records/f'{tag}-parts-{c}.json'
    records=load(exports)
    if (source['bank']!=checksum(fp) or checksum(bank/'trial.json')!=bank_info['trial'] or
            [checksum(a.records/f'long-next-{c}-{g}.json') for g in 'ab']!=[t['source'] for t in records]):
        raise ValueError('wrong training source')
    files=[root/f'{g}-{k}.json' for g in 'ab' for k in parts]
    if [checksum(p) for p in files]!=[t[k] for t in records for k in parts]:
        raise ValueError('wrong profile')
    controls=strategies(a.study,c)
    key=240,'a','following'
    anchor=list(controls).index(key)
    files.append(controls[key])
    draw=bank_info['draw']
    if a.stage=='grade':
        write(root/'scores.json',replay(a.binary,a.cache,bank,root/'prices',files,seed=draw))
    prices=load(root/'scores.json')
    if (prices['binary']!=checksum(a.binary) or prices['eval_seed']!=draw or prices['eval_boards']!=bank_info['boards'] or
            prices['profiles']!=[checksum(p) for p in files] or any(prices['sha256'][k]!=v for k,v in bank_info['hashes'].items()) or
            prices['profiles'][-1]!=bank_info['profiles'][anchor]):
        raise ValueError('different evaluation')
    fixed=select(bank,game)
    trials={(x['name'],x['seed']):x['eval'] for x in prices.pop('scores')}
    for j in (draw,draw+1):
        src=bank/f'control{anchor}-all-{j}.jsonl.zst'
        dest=root/'prices'/f'control{len(files)-1}-all-{j}.jsonl.zst'
        common=trials[f'control{len(files)-1}-all',j]
        before=baseline['following'][j-draw]
        if (checksum(src)!=checksum(dest) or common['nash_conv']/game.seats!=before['conv'] or
                common['held_nash_conv']/game.seats!=before['held']):
            raise ValueError('direct and replay prices disagree')
    panel={k:[] for k in parts}
    for i in range(len(files)-1):
        for j in (draw,draw+1):
            name=f'control{i}-all'
            ev=trials[name,j]
            if len(ev['seats'])!=game.seats or abs(sum(s['gain'] for s in ev['seats'])-ev['nash_conv'])>1e-9:
                raise ValueError('incorrect seat sum')
            file=root/'prices'/f'{name}-{j}.jsonl.zst'
            metric=measure({r['actor']:r for r in rows(file) if r['actor'] in fixed and opener(r)},fixed)
            panel[parts[i%len(parts)]].append(dict(learner=i//len(parts),draw=j,conv=ev['nash_conv']/game.seats,held=ev['held_nash_conv']/game.seats,**metric))
    write(a.records/f'{tag}-grade-{c}.json',dict(case=c,source=checksum(data),exports=checksum(exports),prices=prices,panel=panel))
    for k,v in {**panel,'full':baseline['full']}.items():
        d=contrast(v,baseline['following'])
        print('PARTS_GRADE',c,k,[round(mean(d[f]),8) for f in FIELDS],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=['make','grade','saved'])
    p.add_argument('cases',nargs='+',choices=CASES)
    a=p.parse_args()
    for c in a.cases:
        if a.stage=='make':
            make(a.study,a.records,c)
        else:
            score(a,c,a.study/'study153'/c,'mature',PARTS)
