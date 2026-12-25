"""Change only the independent continuation learner's HU menu; never optimize against the test boards."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
from statistics import mean
import tomllib

from split_rebank import SEEDS,FIELDS,paths,checksum,load,write,report
from sync_run import trial
from triple_transfer import HU,MW,admission


MODES=('control','first')


def manifest(a,c):
    _,game,selector=paths(a.study,c)
    source=a.study/'study147'/c/'bank'
    prior=load(source/'trial.json')
    record=a.records/f'split-rebank-{c}.json'
    ref=load(record)
    base=ref['bank']
    seed,draw=SEEDS[c]
    cohort=selector/'pf-all.json'
    if (checksum(source/'trial.json')!=ref['trial'] or prior['seed']!=seed or base['eval_seed']!=draw or
            checksum(a.binary)!=prior['binary'] or checksum(cohort)!=ref['cohort'] or
            any(checksum(source/name)!=value for name,value in base['sha256'].items())):
        raise ValueError('unmatched independent reference')
    files=[a.study/'study163'/c/g/f'pf-{suffix}.json' for g in 'ab' for suffix in ('all','first')]
    if [checksum(f) for f in files]!=base['profiles']:
        raise ValueError('changed PFs')
    old=(source/'input.toml').read_text(encoding='utf8')
    cfg=a.study/'shelter/part1000-run/run.toml'
    if checksum(cfg)!=load(a.records/'size-sample.json')['source']['run.toml']:
        raise ValueError('changed Large script')
    script=tomllib.loads(cfg.read_text(encoding='utf8'))['tree']['script']
    text=old[:old.index(HU)]+script[script.index(HU):script.index(MW)]+old[old.index(MW):]
    if (text==old or game.seats not in (3,4) or old.count(HU)!=1 or old.count(MW)!=1 or
            prior['eval_boards']!=base['eval_boards'] or prior['threads']!=base['threads']):
        raise ValueError('invalid menu change')
    root=a.study/'study178'/c
    bank=root/'bank'
    if a.stage=='train':
        root.mkdir(parents=True)
        for i,path in enumerate(files):
            (root/f'pf-{i}.json').hardlink_to(path)
        for k in ('SYNC_PLANES','SYNC_MATCH','SYNC_INITIAL'):
            os.environ.pop(k,None)
        trial(a.binary,root,'bank',game.seats,prior['steps'],prior['boards'],prior['eval_boards'],prior['first'],seed,
              prior['window'],'single',arm='base',threads=prior['threads'],eval_seed=draw,
              make_fixture=lambda *_:text,compare=[('.',str(i)) for i in range(len(files))])
    current=load(bank/'trial.json')
    if (any(prior[k]!=current[k] for k in ('binary','threads','seed','steps','boards','first','eval_boards','window','arm','mode')) or
            (bank/'input.toml').read_bytes()!=text.encode() or current['config']!=checksum(bank/'input.toml') or
            current['eval_seed']!=draw or current['compare']!=[['.',str(i)] for i in range(4)] or
            [checksum(root/f'pf-{i}.json') for i in range(4)]!=base['profiles']):
        raise ValueError('different continuation protocol')
    hashes={k:checksum(bank/k) for k in base['sha256']}
    if hashes['hu-all.bin.zst']==base['sha256']['hu-all.bin.zst']:
        raise ValueError('unchanged HU source')
    topology=admission(a.probe,bank/'input.toml')['shape']
    if topology!=load(a.records/f'triple-transfer-{game.seats}a.json')['coverage']['positive']['shape']:
        raise ValueError('wrong HU action shape')
    panel=report(root,game,current,modes=MODES,fixed_paths=[cohort,cohort])['paired']
    for m in MODES:
        for row,old_row in zip(panel[m],ref['paired'][m],strict=True):
            row.pop('other')
            if (any(row[k]!=old_row[k] for k in ('learner','draw')) or
                    any({str(s):v[k] for s,v in row['seat'].items()}!={s:v[k] for s,v in old_row['seat'].items()} for k in ('weight','classes'))):
                raise ValueError('changed cohort or board seed')
    out=dict(case=c,reference=checksum(record),trial=checksum(bank/'trial.json'),seed=seed,draw=draw,shape=topology,
             eval_boards=current['eval_boards'],steps=current['steps'],prefix=current['first'],boards=current['boards'],
             wall=current['wall'],binary=current['binary'],cohort=ref['cohort'],profiles=base['profiles'],bank=hashes,
             changed=[k for k in hashes if hashes[k]!=base['sha256'][k]],paired=panel)
    dest=a.records/f'menu-transfer-{c}.json'
    if a.stage=='check':
        if load(dest)!=json.loads(json.dumps(out,allow_nan=False)):
            raise ValueError('receipt mismatch')
    else:
        write(dest,out)
    print('SOURCES',c,out['changed'],round(out['wall'],2),flush=True)
    for tag,t in [('single',ref['paired']),('large',panel)]:
        for i in range(2):
            print(c,tag,i,[round(mean(x[k]-y[k] for x,y in zip(t['first'],t['control'],strict=True) if x['learner']==i),8)
                           for k in FIELDS],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ('binary','probe','study','records'):
        p.add_argument(key,type=Path)
    p.add_argument('stage',choices=('train','collect','check'))
    p.add_argument('cases',nargs='+',choices=SEEDS)
    a=p.parse_args()
    for c in a.cases:
        manifest(a,c)
