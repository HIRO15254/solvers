"""Check a full forced HU line: the settlement amount is fixed, but its per-seat estimates need not sum to it."""
from argparse import ArgumentParser
from math import fsum
import os
from pathlib import Path
from audit_cash import solve, micro_config, model_rows
from audit_training import load, checksum, write


def values(binary,folder,name,text,fit,action):
    file=folder/f'{name}.toml'
    dest=folder/name
    if action=='grade' and not (dest/'run.json').exists():
        file.write_text(text,encoding='utf8')
        if fit:
            os.environ.pop('AUDIT_NO_FIT',None)
        else:
            os.environ['AUDIT_NO_FIT']='1'
        solve(binary,file,dest,limit_mib=1536)
    if file.read_text(encoding='utf8')!=text:
        raise ValueError('different forced actions')
    r=load(dest/'run.json')
    seats=r['evaluation']['seats']
    if len(seats)!=8 or abs(r['evaluation']['nash_conv'])>1e-10:
        raise ValueError('not forced')
    return {s['position']:s['value']for s in seats}


def run(a):
    folder=a.study/'study201'/'forced-hu'
    folder.mkdir(parents=True,exist_ok=True)
    src=a.study/'shelter'/'part1000-run'/'run.toml'
    ref=load(a.records/'audit-cash.json')
    controls=load(a.receipt)
    if (ref['inputs']!=controls['inputs'] or checksum(src)!=ref['inputs']['run_toml'] or
            ref['scenarios']!=model_rows() or ref['scenarios']!=controls['scenarios'] or controls['summary']['line_mismatch']):
        raise ValueError('changed cash controls')
    for k,s in ref['solver'].items():
        if s['solver_values']!=controls['solver'][k]['solver_values']:
            raise ValueError(('different original result',k))
    for k,s in controls['three_way_solve']['runs'].items():
        if s['solver_values']!=ref['three_way_solve']['runs'][k]['solver_values']:
            raise ValueError(('changed three-seat values',k))
    result=dict(input=ref['inputs'],reader=checksum(a.solver),cases=[])
    for name,row in ref['scenarios'].items():
        if '|' not in row['moves'] or row['flop_players']!=2:
            continue
        text=micro_config(src,row['moves'],None)
        for count in (64,1024):
            cfg=text.replace('eval_boards = 64',f'eval_boards = {count}')
            scores={}
            for fit in (True,False):
                key='fit' if fit else 'unfitted'
                seats=values(a.solver,folder,f'{name}-{count}-{key}',cfg,fit,a.action)
                if fit and count==64:
                    original=controls['solver'][name]['solver_values']
                    if max(abs(original[k]-v)for k,v in seats.items())>1e-10:
                        raise ValueError(('different production baseline',name))
                scores[key]=dict(values=seats,residual=fsum(seats.values())+row['rake'])
            print(name,count,*[round(x['residual'],9)for x in scores.values()],flush=True)
            result['cases'].append(dict(name=name,boards=count,rake=row['rake'],**scores))
    if len(result['cases'])!=10:
        raise ValueError('incomplete paired forced lines')
    file=a.records/'audit-settle.json'
    if a.action=='grade':
        write(file,result)
    elif load(file)!=result:
        raise ValueError('changed settlement residuals')


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('solver','study','records','receipt'):
        p.add_argument(k,type=Path)
    p.add_argument('action',choices=('grade','check'))
    run(p.parse_args())
