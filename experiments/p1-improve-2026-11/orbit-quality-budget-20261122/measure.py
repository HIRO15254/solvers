"""Pay equal total CFR iterations for more accuracy across exact suit orbits on a held-out panel."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[3]
SOURCE = '4d15a79a628056db579bec0f926b005070a9b4da'
# Fixed in advance: one rainbow, one two-tone, one paired, and one monotone class, two suit-labelings per class.
BOARDS = ['Ac Kd 6h', 'As Kh 6d', '9d 8d 4c', '9h 8h 4s',
          '8c 8s 5d', '8h 8d 5c', 'Jc 6c 3c', 'Jh 6h 3h']
ARMS = [('raw', 150), ('plan', 150), ('plan', 300)]
METRICS = ('nashConv', 'explP0', 'explP1', 'evP0', 'evP1', 'iterations')

def sha(data):
    return hashlib.sha256(data).hexdigest()


def trial(binary, planner, config, panel, directory, mode, iters):
    configs = directory/'configs'
    start = perf_counter()
    plan = json.loads(subprocess.check_output([planner, mode, config, panel, configs]))
    rows = []
    for i, rep in enumerate(plan['representatives']):
        out = directory/f'run-{i}'
        cfg = configs/f'{i:05}.toml'
        subprocess.run([binary, 'solve', cfg, '--out', out], stdout=subprocess.DEVNULL,
                       stderr=subprocess.PIPE, check=True)
        rows.append((rep['input_index'], out, cfg))
    seconds = perf_counter()-start  # includes planning/config generation, startup, solving and .sol writes
    expected_count = 8 if mode == 'raw' else 4
    if len(rows) != expected_count or len(plan['group']) != 24 or len(plan['original']) != len(BOARDS):
        raise ValueError(('invalid orbit coverage', mode, len(rows), plan['group']))
    if mode == 'plan' and ([b['representative'] for b in plan['original']] != [0,0,1,1,2,2,3,3]
                           or any(r['multiplicity'] != 2 for r in plan['representatives'])):
        raise ValueError('mapped distinct rank classes or incorrect multiplicity')
    measured = {}
    for i, out, cfg in rows:
        manifest = json.loads((out/'manifest.json').read_bytes())
        summary = json.loads((out/'run.json').read_bytes())
        if (manifest['state'], manifest['completion'], summary['iterations']) != ('completed', 'max-iterations', iters):
            raise ValueError((manifest['state'], manifest['completion'], summary['iterations']))
        measured[str(i)] = {**{k:summary[k] for k in METRICS}, 'halfNashConvPctPot': summary['nashConv']*50/48.5,
                            'configSha256':sha(cfg.read_bytes()), 'solutionBytes':(out/'solution.sol').stat().st_size}
    return {'elapsed':seconds, 'mode':mode, 'iterationsPerSolve':iters, 'actualSolves':len(rows),
            'totalCfrIterations':len(rows)*iters, 'measured':measured}


def main(args):
    if args.out.exists() or args.rounds < 1:
        raise ValueError('fresh output and positive round count required')
    for name in ('binary', 'planner'):
        setattr(args,name,getattr(args,name).resolve(strict=True))
    args.scratch.mkdir(exist_ok=True,parents=True)
    text = (ROOT/'examples/hu-postflop/flop_4bp.toml').read_text(encoding='utf-8')
    marker = '[solver.stop]\ntarget = "0.1%pot"'
    if text.count(marker)!=1 or '[run]' in text or '[solver]' in text:
        raise ValueError('baseline changed')
    results={'source':SOURCE,'solverSha256':sha(args.binary.read_bytes()),'plannerSha256':sha(args.planner.read_bytes()),
             'driverSha256':sha(Path(__file__).read_bytes()),'machine':platform.platform(),'boards':BOARDS,
             'startingPotBB':48.5,'cases':{}}
    with tempfile.TemporaryDirectory(dir=args.scratch) as tmp:
        work=Path(tmp); panel=work/'boards.txt';panel.write_bytes(('\n'.join(BOARDS)+'\n').encode())
        for threads in args.threads:
            os.environ['RAYON_NUM_THREADS']=str(threads)
            configs={}
            for iters in (150,300):
                c=work/f'{threads}-{iters}.toml'; configs[iters]=c
                c.write_bytes(text.replace(marker,f'[solver]\nstorage = "f32"\n[solver.stop]\nmax_iterations = {iters}\ncheck_every = {iters}\n[run]\nthreads = {threads}\nfinal_checkpoint = false').encode())
            case={'trials':[]}; results['cases'][str(threads)]=case
            for n in range(args.rounds):
                arms=ARMS[n%3:]+ARMS[:n%3];round_data={}
                for mode,iters in arms:
                    with tempfile.TemporaryDirectory(dir=work) as d:
                        round_data[f'{mode}-{iters}']=trial(args.binary,args.planner,configs[iters],panel,Path(d),mode,iters)
                for i in (0,2,4,6):
                    a,b=(round_data[x]['measured'][str(i)] for x in ('raw-150','plan-150'))
                    if any(a[k]!=b[k] for k in METRICS):raise ValueError(('representative A/B changed',threads,i))
                case['trials'].append(round_data)
                args.out.write_bytes((json.dumps(results,indent=2,allow_nan=False)+'\n').encode())
            # Disjoint from timing: actually solve all eight at the deeper budget, including the four nonrepresentatives.
            with tempfile.TemporaryDirectory(dir=work) as d:
                audit=trial(args.binary,args.planner,configs[300],panel,Path(d),'raw',300)
            case['independentRaw300']=audit
            case['pairedMedianSecondsRatio']={key:median(q[key]['elapsed']/q['raw-150']['elapsed'] for q in case['trials']) for key in ('plan-150','plan-300')}
            print(threads,case['pairedMedianSecondsRatio'],flush=True)
            args.out.write_bytes((json.dumps(results,indent=2,allow_nan=False)+'\n').encode())


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path);p.add_argument('planner',type=Path);p.add_argument('out',type=Path)
    p.add_argument('--scratch',type=Path,required=True);p.add_argument('--threads',type=int,nargs='+',default=[16,32]);p.add_argument('--rounds',type=int,default=3)
    main(p.parse_args())
