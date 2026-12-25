"""Small full-range three-seat study. Compare paired BB policy substitutions.

Recompute reach-dependent HU mappings on each profile. The continuation
strategies are fixed, the sampled boards are paired within a bank, and all
EVs are per dealt hand. This is not the saved-action-EV counterfactual.
"""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import tempfile

from blind_price import line
from extend_pair import measure
from panel import gap, grade
from screen import checksum
from time_panel import matched_short


STAGES=('none','sb_first','sb','opponents','rest')


def hybrids(early,late,tmp):
    x=json.loads(early.read_bytes());y=json.loads(late.read_bytes())
    sb,bb=line(3)
    old=[];new=[];groups=[]
    for p,q in zip(x['nodes'],y['nodes'],strict=True):
        if any(p[k]!=q[k] for k in ('path','actions','actor')):
            raise ValueError('tree changed')
        path=tuple(p['path']);actor=p['actor']
        if path==bb:
            if actor!=2 or 'check' not in p['actions']:
                raise ValueError('unexpected BB')
            g=5
        elif path==sb:
            if actor!=1 or 'check' not in p['actions']:
                raise ValueError('unexpected SB')
            g=1
        else:
            g={0:3,1:2,2:4}[actor]
        groups.append(g);old.append(p);new.append(q)
    if set(groups)!={1,2,3,4,5} or groups.count(1)!=1 or groups.count(5)!=1:
        raise ValueError('missing decisions')
    paths=[]
    for stage in range(5):
        for changed in (False,True):
            nodes=[b if g<=stage or (changed and g==5) else a for a,b,g in zip(old,new,groups,strict=True)]
            if stage==0 and not changed:
                if nodes!=x['nodes']:raise ValueError('early mismatch')
                paths.append(early)
            elif stage==4 and changed:
                if nodes!=y['nodes']:raise ValueError('late mismatch')
                paths.append(late)
            else:
                target=tmp/f'{stage}-{int(changed)}.json'
                target.write_text(json.dumps(dict(x,nodes=nodes),separators=(',',':'),allow_nan=False),encoding='utf8')
                paths.append(target)
    return paths


def score(binary,folder,checkpoint,profile,ref,seed,paths):
    if checksum(folder/'run/checkpoint.mwckpt')!=checkpoint or checksum(profile)!=ref:
        raise ValueError('changed bank')
    result=grade(binary,folder/'run/checkpoint.mwckpt',[profile,*paths],['--seed',str(seed),'--eval-boards','32'])
    if gap(*result[:2])!=0 or len(result)!=12:
        raise ValueError('invalid replay')
    paired=[]
    for label,left,right in zip(STAGES,result[2::2],result[3::2],strict=True):
        if any(r['seats'][2]['seat']!=2 for r in [left,right]):
            raise ValueError('unexpected BB position')
        diffs={k:right['seats'][2][k]-left['seats'][2][k] for k in ('value','value_a','value_b','gain')}
        if abs(2*diffs['value']-diffs['value_a']-diffs['value_b'])>1e-10:
            raise ValueError('split values did not reconstruct the mean')
        paired.append(dict(stage=label,bb=diffs,before=measure(left),after=measure(right)))
        print('BLIND_RESPONSE',seed,label,*(round(diffs[k],6) for k in ('value','value_a','value_b')),flush=True)
    return dict(checkpoint=checkpoint,reference=ref,seed=seed,boards=32,rows=paired)


def main(a):
    os.environ['PANEL_VERIFY_FIRST']='1'
    state=a.original/'base'
    result=json.loads((a.original/'result.json').read_bytes())
    previous=next(v for v in result['cases'] if v['arm']=='base')
    continuation=json.loads((a.cross/'result.json').read_bytes())
    r=next(x for x in continuation['cases'] if x['origin']==x['donor']=='base')
    early=state/'512.json';late=a.cross/'base-base/1024.json'
    if (continuation['source']!=checksum(a.original/'result.json') or r['initial']!=checksum(early)
            or previous['points'][-1]['profile']!=r['initial'] or r['original']!=r['table']
            or r['seed']!=previous['seed'] or r['points'][-1]['profile']!=checksum(late)
            or r['config']!=checksum(state/'input.toml') or r['points'][-1]['t']!=1024):
        raise ValueError('not the standard continuation')
    bank=json.loads((a.bank/'scores.json').read_bytes())
    if (bank['input']!=checksum(a.bank/'input.toml') or not matched_short(state/'input.toml',a.bank/'input.toml')
            or bank['checkpoint']==r['state'] or bank['rows'][0]['profile']==r['initial']):
        raise ValueError('wrong independent bank')
    with tempfile.TemporaryDirectory(dir=a.out.parent) as tmp:
        paths=hybrids(early,late,Path(tmp))
        if (r['seed'],r['eval_seed'])!=(previous['seed'],previous['eval_seed']):
            raise ValueError('different recorded seeds')
        # The two files have different, mutually incompatible three-way
        # codecs. Require each to be read by its original study format.
        os.environ['PANEL_TRAINING_SEEDS']=f"{r['seed']}:{r['eval_seed']}"
        os.environ['PROBE_ARM']='base'
        try:
            native=score(a.native,state,r['state'],early,r['initial'],12421,paths)
        finally:
            del os.environ['PANEL_TRAINING_SEEDS'],os.environ['PROBE_ARM']
        scores=[native,score(a.binary,a.bank,bank['checkpoint'],a.bank/'2-512.json',bank['rows'][0]['profile'],12422,paths)]
        doc=dict(seed=r['seed'],native=checksum(a.native),binary=checksum(a.binary),
                 profiles=[checksum(p) for p in paths],scores=scores)
    with a.out.open('x',encoding='utf8') as f:
        json.dump(doc,f,indent=2,allow_nan=False);f.write('\n')


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('native',type=Path,help='seed-aware scorer built with the cross-study state codec')
    p.add_argument('binary',type=Path);p.add_argument('original',type=Path);p.add_argument('cross',type=Path)
    p.add_argument('bank',type=Path);p.add_argument('--out',type=Path,required=True)
    main(p.parse_args())
