"""Repeat the native early PF export after changing only the HU action menu in training."""
from argparse import ArgumentParser
import os
from pathlib import Path
import tomllib

from menu_transfer import SEEDS,checksum,load,write,trial,HU,MW
from split_native import oracle


def setup(study,records,c,g):
    old=study/'study163'/c/g
    bank=study/'study178'/c/'bank'
    base=load(records/f'split-native-{c}-{g}.json')
    price=load(records/f'menu-transfer-{c}.json')
    prev=load(old/'trial.json')
    source=load(bank/'trial.json')
    if (prev['seed']!=base['seed'] or base['control']!=checksum(old/'pf-all.json') or
            base['config']!=checksum(old/'input.toml') or prev['binary']!=base['binary'] or
            source['seed']==prev['seed'] or checksum(bank/'trial.json')!=price['trial'] or
            checksum(bank/'input.toml')!=price['bank']['input.toml']):
        raise ValueError('different PF or continuation source')
    before=(old/'input.toml').read_text(encoding='utf8')
    after=(bank/'input.toml').read_text(encoding='utf8')
    text=before[:before.index(HU)]+after[after.index(HU):after.index(MW)]+before[before.index(MW):]
    cfg=tomllib.loads(text)
    other=tomllib.loads(after)
    if cfg['solver']['values']['solve']['seed']!=prev['seed'] or cfg['solver']['stop']['max_iterations']!=base['end']:
        raise ValueError('inconsistent seed or length')
    for v in (cfg,other):
        v['solver']['values']['solve'].pop('seed')
        v['solver'].pop('stop')
    if cfg!=other or text==before or cfg['table']['players'] not in (3,4):
        raise ValueError('training and grade game differ')
    return prev,base,text


def measure(a,c,g):
    root=a.study/'study181'/c
    folder=root/g
    prev,base,text=setup(a.study,a.records,c,g)
    if checksum(a.binary)!=base['binary']:
        raise ValueError('wrong research build')
    if a.stage=='learn':
        root.mkdir(parents=True,exist_ok=True)
        os.environ.update(SYNC_PLANES='1',SYNC_MATCH='1')
        os.environ.pop('SYNC_INITIAL',None)
        trial(a.binary,root,g,prev['seats'],prev['steps'],prev['boards'],prev['eval_boards'],prev['first'],
              prev['seed'],prev['window'],'single',arm=prev['arm'],threads=prev['threads'],eval_seed=prev['eval_seed'],
              make_fixture=lambda *_:text)
    t=load(folder/'trial.json')
    if ((folder/'input.toml').read_bytes()!=text.encode() or t['binary']!=base['binary'] or
            any(t[k]!=prev[k] for k in ('seed','seats','steps','boards','first','eval_boards','window','threads','arm','eval_seed'))):
        raise ValueError('training protocol changed')
    lines=(folder/'stderr.log').read_text(encoding='utf8').splitlines()
    def parts(tag):
        row,=[x.split()[1:] for x in lines if x.startswith(tag+' ')]
        return row
    cut,entries,copy=parts('SPLIT_CAPTURE')
    end,count,compute,save=parts('SPLIT_PROFILE')
    step,_,_,duration=parts('JOINT_STEP')
    end,cut=int(end),int(cut)
    copy,compute,save=map(float,(copy,compute,save))
    extra=float(duration)-compute-save
    proof=oracle(folder,cut,end)
    files={k:checksum(folder/f'pf-{k}.json') for k in ('cut','original','all','first')}
    if (end!=base['end'] or cut!=base['cut'] or int(step)!=end-1 or len(set(files.values()))!=len(files) or
            int(entries)!=proof['entries'] or int(count)!=proof['initial'] or min(copy,compute,save,extra)<=0 or
            any(proof[k]!=base['proof'][k] for k in ('initial','entries'))):
        raise ValueError('split or timing mismatch')
    result=dict(case=c,seed=t['seed'],binary=t['binary'],config=t['config'],prefix=t['prefix'],wall=t['wall'],
                control=base['control'],source=checksum(folder/'trial.json'),cut=cut,end=end,capture=copy,compute=compute,
                save=save,cost=copy+compute+save,extra=extra,files=files,proof=proof)
    dest=a.records/f'menu-train-{c}-{g}.json'
    if a.stage=='check':
        if load(dest)!=result:
            raise ValueError('training receipt mismatch')
    else:
        write(dest,result)
    print('TRAINED',c,g,t['seed'],proof,round(result['cost'],5),round(extra,5),flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ('binary','study','records'):
        p.add_argument(key,type=Path)
    p.add_argument('stage',choices=('learn','collect','check'))
    p.add_argument('case',choices=SEEDS)
    p.add_argument('learners',nargs='+',choices=('a','b'))
    a=p.parse_args()
    for g in a.learners:
        measure(a,a.case,g)
