"""Locate the largest hand-level EV difference, and check it against a longer independent re-solve."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from measure import HERE, PLAN, QUALITY, roots, sha


def key(row):
    return row['history'], row['seat'], row['combo']


def hand(combo):
    if len(combo) != 4:
        raise ValueError(combo)
    return {combo[:2], combo[2:]}


def main(binary, results, out, scratch):
    if out.exists():
        raise ValueError('use a new path')
    observed = json.loads(results.read_bytes())
    binary = binary.resolve(strict=True)
    os.environ['RAYON_NUM_THREADS'] = '2'
    selected = {'driverSha256': sha(Path(__file__).read_bytes()), 'planSha256': observed['planSha256'],
                'binarySha256': sha(binary.read_bytes()), 'refResultsSha256': sha(results.read_bytes()), 'cases': {}}
    scratch.mkdir(exist_ok=True, parents=True)
    for family, source in PLAN['cases'].items():
        reference = observed['cases'][family+'-32']
        with tempfile.TemporaryDirectory(dir=scratch) as tmp:
            d = Path(tmp); sols = {}; groups = {}; base = (HERE.parents[2]/source).read_text(encoding='utf-8')
            for mode in ('full', 'no-rivers'):
                config = d/(mode+'.toml'); config.write_bytes((base + f'\n[output]\nsolution_streets = "{mode}"\n[run]\nfinal_checkpoint = false\n').encode())
                dest = d/mode
                subprocess.run([binary,'solve',config,'--threads','2','--out',dest], stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,check=True)
                run = json.loads((dest/'run.json').read_bytes())
                for name in QUALITY:
                    # Platforms can differ at floating-point roundoff. Same comparison should reproduce on same build.
                    expected = reference['pairs'][0][mode]['quality'][name]
                    if abs(run[name]-expected)>1e-7: raise ValueError((family,mode,name,run[name],expected))
                sol = dest/'solution.sol'; sols[mode] = sol; nodes=roots(binary,sol,family)
                if nodes != reference['pairs'][0][mode]['riverRoots']: raise ValueError('sample changed')
                args=[binary,'export',sol,'ev']
                for node in nodes: args+=['--node',node]
                if mode=='no-rivers':args+=['--resolve-rivers','--river-iterations','500']
                rows=json.loads(subprocess.check_output(args)); groups[mode]={key(r):r for r in rows}
                if len(rows)!=len(groups[mode]):raise ValueError('duplicate EV key')
            orig, again = groups['full'], groups['no-rivers']
            k = max(sorted(orig.keys() & again.keys()),key=lambda k:abs(orig[k]['ev']-again[k]['ev']))
            h,seat,combo=k; cards=hand(combo)
            runs={}
            for mode,table in groups.items():
                same=[row for (hist,s,c),row in table.items() if hist==h and s==seat]
                opp=[row for (hist,s,c),row in table.items() if hist==h and s!=seat]
                compatible=sum(row['weight'] for row in opp if not cards.intersection(hand(row['combo'])))
                total_opp=sum(row['weight'] for row in opp)
                runs[mode]={'evBB':table[k]['ev'],'ownWeight':table[k]['weight'],
                            'ownWeightFractionOfExportedSeat':table[k]['weight']/sum(row['weight'] for row in same),
                            'opponentCompatibleWeightOverExportedOpponentMass':compatible/total_opp,
                            'opponentCompatibleWeight':compatible}
            export=[binary,'export',sols['no-rivers'],'ev','--node',h,'--resolve-rivers','--river-iterations','2000']
            extra=next(row for row in json.loads(subprocess.check_output(export)) if key(row)==k)
            gap=abs(orig[k]['ev']-again[k]['ev'])
            stored=reference['riverDifferences'][h]['ev']['bySeat'][seat]['max']
            if abs(stored-gap)>1e-4:raise ValueError(('different outlier',family,k,gap,stored))
            selected['cases'][family]={'history':h,'seat':seat,'combo':combo,'measurements':runs,'absDifferenceBB':gap,
                                       'resolved2000EVBB':extra['ev'], 'fullOnlyRows':len(orig.keys()-again.keys()),
                                       'resolvedOnlyRows':len(again.keys()-orig.keys())}
    out.write_bytes((json.dumps(selected,indent=2,allow_nan=False)+'\n').encode())
    print(json.dumps(selected['cases'],indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path);p.add_argument('results',type=Path);p.add_argument('out',type=Path);p.add_argument('--scratch',type=Path,required=True)
    a=p.parse_args();main(a.binary,a.results,a.out,a.scratch)
