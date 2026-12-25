"""Follow all four post-512 continuations. No line or action is pruned.

Origin = state at 512, donor = frozen 3-way table installed at step 512.
Score final PF strategies on a separate continuation with fresh cards.
The 3-seat blind-check probability is integrated without Monte Carlo.
"""
from argparse import ArgumentParser
from itertools import product
import json
import math
import os
from pathlib import Path

from checked_blinds import analyze, check_oracle
from extend_pair import measure
from panel import gap, grade
from screen import checksum, movement
from time_panel import matched_short


ORDER = list(product(('base','warm'), repeat=2))


def effects(values):
    bb, bw, wb, ww = values
    history = ((wb-bb)+(ww-bw))/2
    donor = ((bw-bb)+(ww-wb))/2
    if not math.isclose(ww-bb,history+donor,abs_tol=1e-13):
        raise ValueError('factor decomposition')
    return dict(history=history,table=donor,interaction=ww-wb-bw+bb,
                table_from_base=bw-bb,table_from_warm=ww-wb)


def series(folder):
    doc = json.loads((folder/'result.json').read_bytes())
    cases = {(c['origin'],c['donor']):c for c in doc['cases']}
    if len(doc['cases'])!=4 or set(cases)!=set(ORDER):
        raise ValueError('expected both controls and both swaps')
    for key in ['seed','eval_seed','prefix','config']:
        if len({v[key] for v in cases.values()})!=1:
            raise ValueError('mixed game or seeds')
    for (o,d), case in cases.items():
        if (case['table']!=cases[d,d]['original'] or case['state']!=cases[o,o]['state']
                or case['initial']!=cases[o,o]['initial'] or (o==d)!=(case['table']==case['original'])):
            raise ValueError('unexpected crossover')
        if [r['t'] for r in case['points']]!=[640,768,896,1024]:
            raise ValueError('incomplete trajectory')
    paths = {}
    rows = []
    for j,t in enumerate([512,640,768,896,1024]):
        norms = []
        for o,d in ORDER:
            path = folder/f'{o}-{d}'/f'{t}.json'
            case = cases[o,d]
            if checksum(path)!=(case['initial'] if not j else case['points'][j-1]['profile']):
                raise ValueError('changed profile')
            paths[o,d] = path
            if j:
                norms.append(case['points'][j-1]['native']['conv'])
        # Pair origins within each table and verify exact blind-card accounting.
        comparisons = [analyze(paths['base',d],paths['warm',d],3)['results'] for d in ['base','warm']]
        values = {}
        for key in ['xx','pre','sb_check','bb_check']:
            cells = []
            for which in ('from','to'):
                for pair in comparisons:
                    xx = pair[which]['value']
                    pre = pair['reach_'+which]['value']
                    sb = pair['sb_check_'+which]['value']
                    if not 0<sb<=pre<=1 or not 0<=xx<=sb:
                        raise ValueError('invalid blind masses')
                    cells.append(dict(xx=xx,pre=pre,sb_check=sb/pre,bb_check=xx/sb)[key])
            values[key]=dict(values=cells,**effects(cells))
        if not j and any(r['table'] or r['interaction'] for r in values.values()):
            raise ValueError('pre-intervention strategies changed')
        rows.append(dict(t=t,native=norms,**values))
        print('CROSS_FREQUENCY',case['seed'],t,[round(x*100,5) for x in values['xx']['values']],flush=True)
    return dict(seed=case['seed'],source=checksum(folder/'result.json'),binary=doc['binary'],
                rows=rows,config=case['config'],prefix=case['prefix'],prior=doc['source'],
                table_hashes=[cases[key]['table'] for key in ORDER],
                profile_hashes=[checksum(paths[key]) for key in ORDER]),[paths[key] for key in ORDER]


def approach(a):
    # No continuation values, card samples or EV weighting needed. The later
    # standard is a reference, not a target. Include the other training seed.
    if len(a.folders)!=2:
        raise ValueError('two independent seeds required')
    rows=[]
    for folder in a.folders:
        doc=json.loads((folder/'result.json').read_bytes())
        case=next(v for v in doc['cases'] if v['origin']==v['donor']=='base')
        ref=folder/'base-base/1024.json'
        if case['points'][-1]['t']!=1024 or checksum(ref)!=case['points'][-1]['profile']:
            raise ValueError('changed reference')
        for src in a.sources:
            if not matched_short(src,a.bank/'input.toml') or checksum(src)!=case['config']:
                raise ValueError('different game')
            prior=src.parent.parent
            record=json.loads((prior/'result.json').read_bytes())
            for old in record['cases']:
                path=prior/old['arm']/'512.json'
                if not (old['points'][-1]['t']==512 and checksum(path)==old['points'][-1]['profile']
                        and old['config']==case['config']):
                    raise ValueError('changed prior')
                diff=analyze(ref,path,3)['results']
                row=dict(reference=case['seed'],seed=old['seed'],arm=old['arm'],tv=movement(ref,path)['tv'],
                         xx_ref=diff['from']['value'],xx=diff['to']['value'],gap=diff['gap']['value'],
                         ref=checksum(ref),profile=checksum(path))
                rows.append(row)
                print('CROSS_LATER',row['reference'],row['seed'],row['arm'],round(row['tv'],7),flush=True)
    if len(rows)!=8 or len({(r['reference'],r['seed'],r['arm']) for r in rows})!=8:
        raise ValueError('missing paired distances')
    return rows


def main(a):
    check_oracle()
    reports,paths = zip(*(series(folder) for folder in a.folders),strict=True)
    if {r['seed'] for r in reports}!={140,141} or len({r['binary'] for r in reports})!=1:
        raise ValueError('unpaired runs')
    manifest = json.loads((a.bank/'scores.json').read_bytes())
    state = a.bank/'run/checkpoint.mwckpt'
    reference = a.bank/'2-512.json'
    if (checksum(state)!=manifest['checkpoint'] or checksum(reference)!=manifest['rows'][0]['profile']
            or checksum(a.bank/'input.toml')!=manifest['input']):
        raise ValueError('changed evaluation bank')
    for r,src in zip(reports,a.sources,strict=True):
        if (checksum(src)!=r['config'] or not matched_short(src,a.bank/'input.toml')
                or checksum(src.parent.parent/'result.json')!=r['prior']):
            raise ValueError('different study input')
    os.environ['PANEL_VERIFY_FIRST']='1'
    scores=grade(a.binary,state,[reference,*paths[0],*paths[1]],['--seed','12407','--eval-boards','64'])
    if gap(*scores[:2])!=0:
        raise ValueError('changed common evaluation')
    for i,(report,policies) in enumerate(zip(reports,paths,strict=True)):
        common=[measure(e) for e in scores[2+i*4:6+i*4]]
        report['final']=common
        report['effects']={k:effects([x[k] for x in common]) for k in common[0]}
        report['tv_vs_control']=[movement(policies[0],p)['tv'] for p in policies]
        if report['tv_vs_control'][0]!=0:
            raise ValueError('self-distance failed')
        print('CROSS_SCORE',report['seed'],[round(r['conv'],6) for r in common],flush=True)
    output=dict(order=ORDER,bank=manifest['checkpoint'],boards=64,eval_seed=12407,scorer=checksum(a.binary),
                check=measure(scores[0]),reports=reports,later=approach(a))
    with a.out.open('x',encoding='utf8') as f:
        json.dump(output,f,indent=2,allow_nan=False);f.write('\n')


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path);p.add_argument('bank',type=Path)
    p.add_argument('folders',type=Path,nargs=2)
    p.add_argument('--sources',type=Path,nargs=2,required=True)
    p.add_argument('--out',type=Path,required=True)
    main(p.parse_args())
