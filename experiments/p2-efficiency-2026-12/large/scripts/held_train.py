"""Read the same HU action probabilities on both seats' turns; keep the native PF update order."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path

from paired_train import LIMITS,endpoint,measure,load,write,checksum,trial,response,rows,summary

MODES=('normal','together')
DEPTH=('normal','single','reraised','together')


def design(c,depth):
    if not depth:
        return 'study189','held',MODES
    # Only the reraised arm cleared the three-player clock test. Freeze that choice for transfer.
    return 'study190','depth',DEPTH if c=='N3' else ('normal','reraised')


def collect(path,c,mode,r,limit):
    times=measure(path,r,limit)
    marks=[list(map(int,s.split()[1:])) for s in (path/'stderr.log').read_text(encoding='utf8').splitlines()
           if s.startswith('HU_VIEW ')]
    if mode=='normal':
        if marks:
            raise ValueError('unexpected sharing')
    elif (len(marks)!=r['steps'] or any(t!=i or not 0<used<=saved or peak<=0
                                       for i,(t,saved,used,peak) in enumerate(marks,1))):
        raise ValueError('missing reused HU strategies')
    table=[int(s.split()[2]) for s in r['tables'] if s.startswith('TABLE 2 ')]
    if table!=[1,8,16]:
        raise ValueError('unexpected refresh steps')
    key=['fold','raise-to:5'] if c=='N3' else ['fold','fold','raise-to:3']
    source=path/'training.jsonl.zst'
    node,=[v for v in rows(source) if v['path']==key and v['actor']==2]
    if node['actions'][0]!='fold' or not node['actions'][1].startswith('call:'):
        raise ValueError('wrong response')
    files=['pf-clock.json','pf-all.json']
    return dict(**times,hashes={k:checksum(path/k) for k in files},peak=max((v[3] for v in marks),default=0),
                saved=sum(v[1] for v in marks),used=sum(v[2] for v in marks),views=marks,
                training=checksum(source),trial=checksum(path/'trial.json'),bb=[response(path/k,r['seats']) for k in files],
                all=summary(node['all_ev']),recent=summary(node['recent_ev']),tables=table)


def scope(path,mode,rec):
    line,=[s.split() for s in (path/'stderr.log').read_text(encoding='utf8').splitlines() if s.startswith('HU_SCOPE ')]
    _,key,x,y,z=line
    single,reraised,total=map(int,(x,y,z))
    if (key!=mode or min(single,reraised)<=0 or total!=(0,single,reraised,single+reraised)[DEPTH.index(mode)] or
            any(saved>total for _,saved,_,_ in rec['views'])):
        raise ValueError('incorrect HU selection')
    return [single,reraised,total]


def run(a,c,g):
    ref=a.records/f'paired-train-{c}-{g}.json'
    old=load(ref)
    prev=a.study/'study186'/c/g/'shared'
    t=load(prev/'trial.json')
    if (checksum(prev/'trial.json')!=old['runs']['shared']['trial'] or (old['limit'],old['steps'])!=LIMITS[c] or
            t['config']!=checksum(prev/'input.toml') or t['seed']!=old['seed']):
        raise ValueError('changed baseline')
    text=(prev/'input.toml').read_text(encoding='utf8')
    study,tag,modes=design(c,a.depth)
    patch='view-scope' if a.depth else 'held-rows'
    root=a.study/study/c/g
    result=dict(reference=checksum(ref),case=c,seed=t['seed'],binary=checksum(a.binary),limit=old['limit'],steps=t['steps'],
                patch=checksum(a.records/f'scripts/{patch}.patch'),runs={})
    for mode in modes if g=='a' else reversed(modes):
        path=root/mode
        if a.stage=='learn' or (a.stage=='continue' and not (path/'trial.json').exists()):
            root.mkdir(parents=True,exist_ok=True)
            os.environ.update(HU_VIEW=mode,ACTIVE_ROWS='full',SYNC_PLANES='1')
            for k in ('SYNC_MATCH','SYNC_INITIAL','SIBLING','PAIR_BOARDS'):
                os.environ.pop(k,None)
            trial(a.binary,root,mode,t['seats'],t['steps'],t['boards'],t['eval_boards'],t['first'],t['seed'],t['window'],
                  'single',arm=t['arm'],threads=t['threads'],eval_seed=t['eval_seed'],seconds=old['limit'],make_fixture=lambda *_:text)
        r=load(path/'trial.json')
        if (r['binary']!=result['binary'] or r['config']!=checksum(path/'input.toml') or
                r['prefix']!=checksum(path/f"prefix-{r['first']}.json") or any(r[k]!=t[k] for k in
                ('config','seed','prefix','seats','steps','boards','eval_boards','first','arm','eval_seed','window','threads','variant','mode'))):
            raise ValueError('training configuration changed')
        if mode=='normal' and endpoint(path,r)!=old['proof']:
            raise ValueError('normal outputs changed')
        rec=collect(path,c,mode,r,old['limit'])
        if a.depth:
            rec['scope']=scope(path,mode,rec)
            if mode in MODES:
                previous=a.study/'study189'/c/g/mode
                receipt=load(a.records/f'held-train-{c}-{g}.json')['runs'][mode]
                if (checksum(previous/'trial.json')!=receipt['trial'] or
                        endpoint(path,r)!=endpoint(previous,load(previous/'trial.json'))):
                    raise ValueError('reference mode changed')
        result['runs'][mode]=rec
        print('VIEW',c,g,mode,rec['step'],round(rec['final'],3),'use',rec['used'],rec['saved'],'MiB',round(rec['peak']/2**20,2),
              'Call-Fold',round(rec['all']['call_fold'],4),'Call %',[round(100*v[1],2) for v in rec['bb']],flush=True)
    if a.depth and len({tuple(r['scope'][:2]) for r in result['runs'].values()})!=1:
        raise ValueError('different partition sizes')
    file=a.records/f'{tag}-train-{c}-{g}.json'
    if a.stage=='check':
        if load(file)!=json.loads(json.dumps(result,allow_nan=False)):
            raise ValueError('different HU view receipt')
    else:
        write(file,result)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('learn','continue','collect','check'))
    p.add_argument('case',choices=LIMITS)
    p.add_argument('learners',nargs='+',choices=('a','b'))
    p.add_argument('--depth',action='store_true')
    a=p.parse_args()
    for g in a.learners:
        run(a,a.case,g)
