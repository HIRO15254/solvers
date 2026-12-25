"""Deal per seat only in HU descendants of the first-in SB, without solving two PF policies."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
from statistics import mean

from id_bvb import checksum,load,write,in_branch,rfi,validate_prices,paths,report,measure,replay,cohort,rfi_rows,DRAWS
from held_train import endpoint,trial
from ordered_train import inputs
from paired_bank import original_price


def run(a,c,g,mode):
    home=a.study/'study194'/c/g/'same'
    proof=load(a.records/f'id-grades-{c}.json')['native'][g]['native']
    old=load(home/'trial.json')
    if checksum(home/'trial.json')!=proof['trial'] or checksum(home/'input.toml')!=old['config']:
        raise ValueError('modified reference')
    root=a.study/'study195'/c/g
    dest=root/mode
    if a.stage=='learn' and not (dest/'trial.json').exists():
        root.mkdir(parents=True,exist_ok=True)
        os.environ.update(HU_VIEW='normal',ACTIVE_ROWS='full',SYNC_PLANES='1')
        for k in ('SYNC_MATCH','SYNC_INITIAL','SIBLING','PAIR_BOARDS','DUEL_DRAWS'):
            os.environ.pop(k,None)
        if mode=='duel':
            os.environ['DUEL_DRAWS']='1'
        text=(home/'input.toml').read_text(encoding='utf8')
        trial(a.binary,root,mode,old['seats'],old['steps'],old['boards'],old['eval_boards'],old['first'],old['seed'],old['window'],
              'single',arm=old['arm'],threads=old['threads'],eval_seed=old['eval_seed'],make_fixture=lambda *_:text)
    r=load(dest/'trial.json')
    if (r['binary']!=checksum(a.binary) or checksum(dest/'input.toml')!=r['config'] or
            any(r[k]!=old[k] for k in ('config','seed','prefix','seats','steps','boards','eval_boards','first','arm','eval_seed','window','threads','variant','mode')) or
            [int(t.split()[2]) for t in r['tables'] if t.startswith('TABLE 2 ')]!=[1,8,16]):
        raise ValueError('changed inputs')
    tags=[l.split()[1:] for l in (dest/'stderr.log').read_text(encoding='utf8').splitlines() if l.startswith('DUEL ')]
    base=dict(old,scores=[s for s in old['scores'] if s['name']=='all-all'])
    if mode=='native':
        if endpoint(dest,r)!=endpoint(home,base) or tags:
            raise ValueError('changed controls')
    else:
        (_,n,total),=tags
        if not 0<int(n)<int(total):
            raise ValueError('invalid leaf selection')
        if checksum(dest/'frozen-tables.bin')!=checksum(home/'frozen-tables.bin'):
            raise ValueError('unrelated three-way subgames changed')
        changes=[]
        for x,y in zip(*(load(p/'pf-all.json')['nodes'] for p in (home,dest)),strict=True):
            if any(x[k]!=y[k] for k in ('path','actor','actions')):
                raise ValueError('changed tree')
            if x!=y:
                if not in_branch(x,r['seats']):
                    raise ValueError(('changed outside subtree',x['path']))
                changes.append(x['path'])
        if not changes:
            raise ValueError('unmodified profile')
        if rfi(home/'training.jsonl.zst')!=rfi(dest/'training.jsonl.zst'):
            raise ValueError('nonblind training changed')
        for d in (r['eval_seed'],r['eval_seed']+1):
            validate_prices(*(rfi(p/f'all-all-{d}.jsonl.zst') for p in (home,dest)),c)
    print('DUEL_OK',c,g,mode,tags,round(r['time']['seconds'],4),flush=True)
    return dict(trial=checksum(dest/'trial.json'),proof=endpoint(dest,r),seconds=r['time']['seconds'],prefix=r['prefix_seconds'],
                wall=r['wall'],tags=tags,changed=changes if mode=='duel' else [])


def score(a,c,training):
    root=a.study/'study195'/c
    ref=a.records/f'id-grades-{c}.json'
    prior=load(ref)
    home=a.study/'study178'/c/'bank'
    _,game,selector=paths(a.study,c)
    fixed=selector/'pf-all.json'
    src=a.records/f'paired-end-{c}.json'
    old=load(src)
    menu=load(a.records/f'menu-transfer-{c}.json')
    if (checksum(src)!=prior['source'] or checksum(fixed)!=menu['cohort'] or checksum(home/'trial.json')!=menu['trial'] or
            checksum(a.reader)!=prior['bank']['binary'] or any(checksum(home/k)!=v for k,v in prior['bank']['sha256'].items())):
        raise ValueError('changed independent inputs')
    files=[root/g/'duel'/'pf-all.json' for g in 'ab']
    if any(inputs(p.parent)!=inputs(home) for p in files):
        raise ValueError('incompatible bank')
    dest=root/'live.json';folder=root/'live'
    if a.stage=='grade':
        write(dest,replay(a.reader,a.cache,home,folder,files,seed=DRAWS[c]))
    prices=load(dest)
    if prices['profiles']!=[checksum(f) for f in files] or any(prices[k]!=prior['bank'][k] for k in ('sha256','binary','eval_seed','threads','eval_boards')):
        raise ValueError('changed replay')
    paired=report(root,game,prices,modes=['duel'],prices_dir=folder,fixed_paths=[fixed,fixed])['paired']['duel']
    prices.pop('scores')
    for row,base in zip(paired,prior['paired']['native'],strict=True):
        i,d=row['learner'],row['draw']
        p=original_price(a.study,c,old,'shared',i,d)
        if (i,d)!=(base['learner'],base['draw']) or checksum(p)!=base['prices']:
            raise ValueError('different training or draw')
        f=folder/f'control{i}-all-{d}.jsonl.zst'
        validate_prices(rfi(p),rfi(f),c)
        other=a.study/'study181'/c/'ba'[i]/'pf-original.json'
        if checksum(other)!=load(a.records/f"menu-train-{c}-{'ba'[i]}.json")['files']['original']:
            raise ValueError('cross selector changed')
        row.pop('other')
        row.update(prices=checksum(f),cross=measure(rfi_rows(f),cohort(other,f'raise-to:{game.opening}')))
    out=a.records/f'id-duel-{c}.json'
    result=dict(source=checksum(ref),patch=checksum(a.records/'scripts/id-duel.patch'),binary=checksum(a.binary),training=training,bank=prices,paired=paired)
    if a.stage=='check':
        if load(out)!=json.loads(json.dumps(result,allow_nan=False)):
            raise ValueError('receipt changed')
    else:
        write(out,result)
    for i,g in enumerate('ab'):
        print(c,g,'change',[(k,round(mean(r[k]-b[k] for r,b in zip(paired,prior['paired']['native']) if r['learner']==i),6)) for k in ('conv','held','absolute','bias')],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','reader','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('learn','grade','collect','check'))
    p.add_argument('case',choices=DRAWS)
    a=p.parse_args()
    training={g:{m:run(a,a.case,g,m) for m in (('native','duel') if g=='a' else ('duel','native'))} for g in 'ab'}
    if a.stage!='learn':
        score(a,a.case,training)
