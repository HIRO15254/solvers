"""Challenge removal of the shallow adjustment with the same trainer, deal sequence, tree and independent bank."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean
import os
import psutil
from audit_training import checksum, load, write, inputs, trial
from bank_replay import replay
from transfer_scores import cohort, measure
from sync_report import rows, opener


def matched(a):
    four=a.code=='N4'
    base=a.study/('study131' if four else 'study69')/a.code
    bank=base/'bank'
    folder=a.study/'study201'/'transfer'/a.code
    folder.mkdir(parents=True,exist_ok=True)
    b=load(bank/'trial.json')
    if b['binary']!=checksum(a.trainer) or b['arm']!='base' or b['mode']!='single':
        raise ValueError('different bank training implementation')
    n=b['seats']
    bb=inputs(bank)['table']['bb_chips']
    opening=f'raise-to:{3*bb}'
    fixed=cohort(bank/'pf-all.json',opening)
    paths=[]
    data=[]
    os.environ['SYNC_PLANES']='1'
    for index,learner in enumerate('ab'):
        original=bank if four else base/learner
        old=load(original/'trial.json')
        if old['binary']!=b['binary'] or old['seats']!=n or old['config']!=checksum(original/'input.toml'):
            raise ValueError('stale trainer or fixture')
        seed=23041+index if four else old['seed']
        text=(original/'input.toml').read_text(encoding='utf8').replace(f"seed = {old['seed']}",f'seed = {seed}')
        if seed==b['seed']:
            raise ValueError('learner equals independent bank')
        modes=['seed3','seed3+shallow']
        if index:
            modes.reverse()
        pair=[]
        for arm in modes:
            name=f'{learner}-{arm}'
            existing=not four and arm=='seed3+shallow'
            dest=original if existing else folder/name
            if a.action=='learn' and not (dest/'trial.json').is_file():
                if existing or psutil.virtual_memory().available < (8 if n==6 else 6)*2**30:
                    raise ValueError('missing prior or insufficient memory reserve')
                trial(a.trainer,folder,name,n,old['steps'],old['boards'],old['eval_boards'],old['first'],seed,old['window'],
                      'single',arm=arm,threads=old['threads'],eval_seed=old['eval_seed'],make_fixture=lambda *_:text)
            t=load(dest/'trial.json')
            if (inputs(dest)!=inputs(bank) or t['seed']!=seed or t['arm']!=arm or t['config']!=checksum(dest/'input.toml')
                    or (dest/'input.toml').read_text(encoding='utf8')!=text or t['prefix']!=checksum(dest/f"prefix-{t['first']}.json")
                    or any(t[k]!=old[k] for k in ('variant','binary','mode','threads','first','boards','steps','eval_seed','window'))):
                raise ValueError(('not paired',name))
            pair.append(t['prefix'])
            paths.append(dest/'pf-all.json')
            data.append(dict(seed=seed,mode=arm,learner=learner,prefix=t['prefix'],config=t['config'],time=t['time']['seconds'],
                             table=checksum(dest/'frozen-tables.bin'),trial=checksum(dest/'trial.json'),
                             own=[dict(conv=x['eval']['nash_conv']/n,held=x['eval']['held_nash_conv']/n) for x in t['scores'] if x['name']=='all-all']))
        if len(set(pair))!=1:
            raise ValueError('different initial classification')
    os.environ.pop('SYNC_PLANES',None)
    record=folder/'replay.json'
    fresh={'B':83101,'C':83103,'D':83105,'N4':83107,'G':83109}[a.code]
    if a.action=='learn' and not record.exists():
        write(record,replay(a.reader,a.cache,bank,folder/'prices',paths,seed=fresh))
    replayed=load(record)
    if (replayed['profiles']!=[checksum(f) for f in paths] or replayed['binary']!=checksum(a.reader)
            or replayed['eval_seed']!=fresh or len(replayed['scores'])!=8
            or any(checksum(bank/k)!=v for k,v in replayed['sha256'].items())):
        raise ValueError('changed evaluation source')
    for i,item in enumerate(data):
        scores=[]
        for j in (0,1):
            raw=replayed['scores'][2*i+j]
            tag=f'control{i}-all'
            if (raw['name'],raw['seed'])!=(tag,fresh+j):
                raise ValueError('changed order')
            file=folder/'prices'/f'{tag}-{fresh+j}.jsonl.zst'
            rfi={x['actor']:x for x in rows(file) if opener(x)}
            if any(x['actions']!=['fold',opening]for x in rfi.values()):
                raise ValueError('wrong RFI')
            ev=raw['eval']
            gains=[s['gain'] for s in ev['seats']]
            if len(gains)!=n or abs(sum(gains)-ev['nash_conv'])>1e-9:
                raise ValueError('inconsistent score')
            scores.append(dict(conv=ev['nash_conv']/n,held=ev['held_nash_conv']/n,worst=max(gains),gains=gains,
                               prices=checksum(file),**measure(rfi,fixed)))
        item['scores']=scores
        print(a.code,item['seed'],item['mode'],[round(mean(x[k] for x in scores),6)for k in ('conv','held','absolute','signed','bias','worst')],flush=True)
    result=dict(code=a.code,seats=n,reader=replayed['binary'],trainer=b['binary'],bank=replayed['sha256'],
                eval_seed=fresh,boards=b['eval_boards'],profiles=replayed['profiles'],cases=data)
    dest=a.records/f'audit-transfer-{a.code}.json'
    if a.action=='check':
        import json
        if load(dest)!=json.loads(json.dumps(result,allow_nan=False)):
            raise ValueError('changed transfer data')
    else:
        write(dest,result)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('trainer','reader','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('code',choices=('B','C','D','N4','G'))
    p.add_argument('action',choices=('learn','check'))
    matched(p.parse_args())
