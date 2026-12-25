"""Cross BB after SB check against all other first-decision shifts, holding the HU bank fixed."""
from argparse import ArgumentParser
from math import fsum
from pathlib import Path

from compare import COMBOS
from bank_replay import replay
from joint_export import setup
from ordered_report import validate
from ordered_train import load,write
from overlay_inversions import sources,store
from screen import checksum
from transfer_scores import report


CASES={'new40':('D',True),'old40':('D',False),'ante80':('I',False),'four':('A',False)}
ORDER=('joint','check','others','overlay')


def paths(study,c,g,native):
    if native:
        folder=study/f'study125/{c}/{g}'
        return folder/'pf-original.json',folder/'pf-both.json',folder/'pf-overlay.json'
    folder=study/f'study124/{c}'
    return sources(study,Path(),c,g)[0]/'pf-all.json',folder/f'{g}-joint.json',folder/f'{g}-overlay.json'


def cross(src,target,outputs,game):
    x,y=load(src),load(target)
    path=['fold']*(game.seats-2)+['check']
    move=None
    for u,v in zip(x['nodes'],y['nodes'],strict=True):
        if any(u[k]!=v[k] for k in ('path','actions','actor')):
            raise ValueError('tree mismatch')
        if u['path']==path:
            if move is not None or u['actor']!=2 or u['actions']!=['check',f'raise-to:{game.opening}']:
                raise ValueError('unexpected check menu')
            a,b=u['probabilities'],v['probabilities']
            moved=[w*(q[1]-p[1]) for w,p,q in zip(COMBOS,a,b,strict=True)]
            move=fsum(abs(x) for x in moved)/2
            if abs(fsum(moved))>1e-10 or move<=0:
                raise ValueError('not a balanced check swap')
            u['probabilities'],v['probabilities']=b,a
    if not move:
        raise ValueError('no check')
    return dict(combos=move,check=store(x,outputs[0]),others=store(y,outputs[1]))


def split(rows,key):
    def metric(row):
        if key.startswith('seat'):
            return row['gains'][key[4:]]
        return row[key]
    x,b,o,y=[metric(rows[m]) for m in ORDER]
    check=((b-x)+(y-o))/2
    others=((o-x)+(y-b))/2
    if abs(y-x-others-check)>1e-12:
        raise ValueError('decomposition mismatch')
    return dict(check=check,others=others,change=y-x,remove=o-y,alone=b-x)


def run(a):
    code,native=CASES[a.case]
    game,bank,_=setup(a.study,code)
    ref=a.records/f"{'native' if native else 'overlay'}-inversions-{code}.json"
    z=load(ref)
    root=a.out/a.case
    root.mkdir(parents=True,exist_ok=True)
    files=[]
    fixed=[]
    runs=[]
    for i,g in enumerate('ab'):
        base,source,target=paths(a.study,code,g,native)
        t=z['training'][i]
        if [checksum(p) for p in (base,source,target)]!=[t['profiles'][k] for k in ('all','joint','overlay')]:
            raise ValueError('different joint or overlay profile')
        fixed.append(base)
        outputs=[root/f'{g}-{k}.json' for k in ORDER[1:3]]
        if a.task=='grade':
            write(root/f'{g}.json',cross(source,target,outputs,game))
        row=load(root/f'{g}.json')
        if [checksum(f) for f in outputs]!=[row[k] for k in ORDER[1:3]]:
            raise ValueError('different crossover')
        runs.append(dict(seed=t['seed'],**row))
        files.extend(outputs)
    seed=z['bank']['eval_seed']
    if a.task=='grade':
        prices=replay(a.binary,a.cache,bank,root/'prices',files,seed=seed)
        write(root/'prices.json',prices)
    else:
        prices=load(root/'prices.json')
    if prices['profiles']!=[checksum(f) for f in files] or any(prices[k]!=z['bank'][k] for k in ('binary','sha256','threads','eval_seed','eval_boards')):
        raise ValueError('different bank or prices')
    result=report(root,game,prices,modes=ORDER[1:3],prices_dir=root/'prices',fixed_paths=fixed)
    for k in ('paired','summary'):
        for m in ('all','joint','overlay'):
            result[k][m]=z[k][m]
    for m in ORDER[1:3]:
        for r in result['paired'][m]:
            r['gains']={str(k):v for k,v in r['gains'].items()}
            for v in (r,r['other']):
                v['seat']={str(k):u for k,u in v['seat'].items()}
    validate(result,seed)
    parts=[]
    for j in range(4):
        panel={m:result['paired'][m][j] for m in ORDER}
        parts.append({k:split(panel,k) for k in ('conv','held','absolute','signed','bias',*(f'seat{i}' for i in range(game.seats)))})
    prices.pop('scores')
    result.update(case=a.case,code=code,source=checksum(ref),training=runs,bank=dict(prices,seed=z['bank']['seed']),parts=parts)
    write(a.records/f'check-exchange-{a.case}.json',result)
    for k in ('conv','held','seat1','seat2','absolute','bias'):
        print('CHECK_SPLIT',a.case,k,[round(fsum(r[k][m] for r in parts)/4,9) for m in ('change','check','others','remove')],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records','out'):
        p.add_argument(k,type=Path)
    p.add_argument('case',choices=CASES)
    p.add_argument('task',choices=('grade','score'))
    run(p.parse_args())
