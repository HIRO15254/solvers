"""Single-axis postflop interventions. Only the three-seat research fixture is written."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import tomllib

from audit_prices import FRESH, root, price, replay
from audit_training import SEEDS, EVAL, trial, load, write, checksum, inputs, endpoint
from sync_fixture import fixture


LANES = {'boards':('half','double','quad'), 'tables':('refresh','precision','both','both-shallow'),
         'cards':('coarse','fine','levels'), 'menu':('large','detail')}
SIZES={'half':4,'double':16,'quad':32}
SIMPLE='flop, turn, river when flop_players == 2 { replace bet [50%] remove raise }'
LARGE='''flop, turn, river when flop_players == 2 {
  replace bet [50%, a]
  when aggressions == 1 { replace raise [50%, 100%, a] }
}'''


def make(mode,*args):
    text=fixture(*args)
    if mode in ('large','detail'):
        menu=LARGE if mode=='large' else LARGE.replace('[50%, a]','[33%, 50%, 100%, a]')
        if text.count(SIMPLE)!=1:
            raise ValueError('unexpected original postflop script')
        text=text.replace(SIMPLE,menu)
    elif mode in ('coarse','fine'):
        text=text.replace('buckets = 4','buckets = '+('2' if mode=='coarse' else '16'))
    elif mode=='levels':
        text=text.replace('levels = 1','levels = 4')
    return text


def validate(path,base,mode):
    def load_cfg(p):
        return tomllib.loads((p/'input.toml').read_text(encoding='utf8'))
    control=load_cfg(base)
    cfg=load_cfg(path)
    control['solver']['leaves']['boards']=SIZES.get(mode,8)
    if mode in ('large','detail'):
        tree=control['tree']
        key,=[k for k,v in tree.items() if isinstance(v,str) and SIMPLE in v]
        tree[key]=tree[key].replace(SIMPLE,LARGE if mode=='large' else LARGE.replace('[50%, a]','[33%, 50%, 100%, a]'))
    if mode in ('coarse','fine'):
        control['solver']['leaves']['buckets']=2 if mode=='coarse' else 16
    if mode=='levels':
        control['solver']['leaves']['levels']=4
    table=control['solver']['values']['solve']
    if mode in ('refresh','both','both-shallow'):
        table['refresh_until']=64
    if mode in ('precision','both','both-shallow'):
        table['value_deals']=256
    if cfg!=control:
        raise ValueError(('unmatched setting',path))
    def shape(p):
        return [(n['actor'],n['path'],n['actions']) for n in load(p/'pf-all.json')['nodes']]
    if shape(base)!=shape(path):
        raise ValueError('different PF decisions')


def main(a):
    home=a.study/'study201'
    bank=home/'bank'
    arms=load(a.records/'audit-prices-arms.json')
    if arms['bank']['binary']!=checksum(a.reader):
        raise ValueError('wrong evaluator')
    for key in ('SYNC_PLANES','SIBLING','SYNC_MATCH','SYNC_INITIAL','PAIR_BOARDS','DUEL_DRAWS','HU_VIEW'):
        os.environ.pop(key,None)
    os.environ['ACTIVE_ROWS']='full'
    out=[]
    paths=[]
    for i,seed in enumerate(SEEDS):
        base=home/f'{seed}-initial'
        cases=LANES[a.lane]
        for mode in cases if i==0 else reversed(cases):
            name=f'{seed}-post-{mode}'
            dest=home/name
            days=64 if mode in ('refresh','both','both-shallow') else 16
            deals=256 if mode in ('precision','both','both-shallow') else 16
            arm='seed3+shallow' if mode=='both-shallow' else 'seed3'
            if a.action=='learn' and not (dest/'trial.json').exists():
                trial(a.binary,home,name,3,64,SIZES.get(mode,8),16,8,seed,32,'single',arm=arm,threads=2,
                      eval_seed=EVAL,refresh_until=days,value_deals=deals,make_fixture=lambda *args:make(mode,*args))
            t=load(dest/'trial.json')
            validate(dest,base,mode)
            if (t['arm']!=arm or t['seed']!=seed or t['eval_seed']!=EVAL or t['threads']!=2 or t['steps']!=64
                    or t['binary']!=checksum(a.binary) or t['config']!=checksum(dest/'input.toml')
                    or t['prefix']!=checksum(dest/'prefix-8.json') or t['mode']!='single'
                    or [tuple(map(int,s.split()[2:5])) for s in t['tables'] if s.startswith('TABLE 2 ')]!=
                       [(i,7,0) for i in (1,*range(8,days+1,8))]):
                raise ValueError(('wrong control',mode))
            p=dest/'pf-all.json'
            paths.append(p)
            own=[price(dest/f"all-all-{s['seed']}.jsonl.zst",root(p),s,arms['cohorts']) for s in t['scores']]
            if [s['draw'] for s in own]!=[EVAL,EVAL+1]:
                raise ValueError('incomplete native draws')
            out.append(dict(mode=mode,seed=seed,name=name,arm=arm,wall=t['wall'],seconds=t['time']['seconds'],
                            slots=t['time']['slots'],hashes=endpoint(dest,t)['sha256'],native=own))
    folder=home/f'prices-post-{a.lane}'
    if a.action=='learn' and not (folder/'replay.json').exists():
        data=replay(a.reader,a.cache,bank,folder,paths,seed=FRESH)
        write(folder/'replay.json',data)
    rec=load(folder/'replay.json')
    if ({k:v for k,v in rec.items() if k not in ('profiles','scores','wall')}!=
            {k:v for k,v in arms['bank'].items() if k not in ('profiles','wall')}
            or rec['profiles']!=[checksum(p) for p in paths] or len(rec['scores'])!=2*len(paths)):
        raise ValueError('not the same evaluation bank')
    for i,(row,p) in enumerate(zip(out,paths,strict=True)):
        scores=rec['scores'][2*i:2*i+2]
        if [(s['name'],s['seed']) for s in scores]!=[(f'control{i}-all',FRESH+j)for j in range(2)]:
            raise ValueError('unmatched replay')
        row['common']=[price(folder/f"{s['name']}-{s['seed']}.jsonl.zst",root(p),s,arms['cohorts']) for s in scores]
        print(row['name'],row['seconds'],[round(s['conv'],5) for s in row['common']])
    file=a.records/f'audit-post-{a.lane}.json'
    if a.action=='check':
        if load(file)!=out:
            raise ValueError('different price record')
    else:
        write(file,out)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','reader','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('lane',choices=LANES)
    p.add_argument('action',choices=('learn','check'))
    main(p.parse_args())
