"""Four requested literal boards through one concrete hand answer each, including disk and mapping costs."""
import argparse
import json
import os
from pathlib import Path
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter

from measure import BOARDS, METRICS, ROOT, SOURCE, sha

# These are the two independently audited multistreet pairs. No assumptions about the others.
PANEL = [BOARDS[i] for i in (0, 1, 6, 7)]
HISTORY, HAND = 'x', 'AdAh'


def output(*cmd):
    return json.loads(subprocess.check_output(cmd, stderr=subprocess.PIPE))


def stock(binary, sol, history, hand):
    cards = {hand[:2], hand[2:]}
    matches = [r for r in output(binary, 'export', sol, 'strategy', '--node', history)
               if {r['combo'][:2], r['combo'][2:]} == cards and r['history'] == history]
    if len(matches) != 1: raise ValueError(('missing strategy', str(sol), history, hand))
    return matches[0]['probabilities']


def experiment(args):
    if args.out.exists(): raise FileExistsError(args.out)
    binary, planner, transfer = (p.resolve(strict=True) for p in (args.binary,args.planner,args.transfer))
    os.environ['RAYON_NUM_THREADS']='32'
    args.scratch.mkdir(parents=True, exist_ok=True)
    data = {'source':SOURCE,'boards':PANEL,'history':HISTORY,'combo':HAND,'iterations':150,'threads':32,
            'driverSha256':sha(Path(__file__).read_bytes()),'binaries':{n:sha(p.read_bytes()) for n,p in
                [('solver',binary),('planner',planner),('transfer',transfer)]},'trials':[]}
    with TemporaryDirectory(dir=args.scratch) as temp:
        work=Path(temp); panel=work/'boards.txt';panel.write_bytes(('\n'.join(PANEL)+'\n').encode())
        cfg=work/'template.toml';text=(ROOT/'examples/hu-postflop/flop_4bp.toml').read_text(encoding='utf-8')
        marker='[solver.stop]\ntarget = "0.1%pot"'
        if text.count(marker)!=1 or '[run]' in text or '[solver]' in text:raise ValueError('changed source')
        cfg.write_bytes(text.replace(marker,'[solver]\nstorage = "f32"\n[solver.stop]\nmax_iterations = 150\ncheck_every = 150\n[run]\nthreads = 32\nfinal_checkpoint = false').encode())
        members=work/'original-inputs';output(planner,'raw',cfg,panel,members);data['templateSha256']=sha(cfg.read_bytes())
        for k in range(3):
            row={}
            for mode in (('raw','plan') if k%2==0 else ('plan','raw')):
                with TemporaryDirectory(dir=work) as scratch:
                    w=Path(scratch); configs=w/'configs';t0=perf_counter()
                    plan=output(planner,mode,cfg,panel,configs)
                    if len(plan['group'])!=24 or [x['representative'] for x in plan['original']] != ([0,1,2,3] if mode=='raw' else [0,0,1,1]): raise ValueError('orbit map')
                    runs=[]
                    for j,rep in enumerate(plan['representatives']):
                        dest=w/f'run-{j}';cc=configs/f'{j:05}.toml'
                        subprocess.run([binary,'solve',cc,'--out',dest],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,check=True)
                        runs.append((rep['input_index'],dest))
                    trained=perf_counter();answers=[]
                    for i,orig in enumerate(plan['original']):
                        literal,dest=runs[orig['representative']]; sol=dest/'solution.sol'
                        if literal==i:
                            probs=stock(binary,sol,HISTORY,HAND); ans={'kind':'native-export','probabilities':probs}
                        else:
                            ans=output(transfer,'query-sol',members/f'{i:05}.toml',sol,HISTORY,HAND)
                            if ans['member_training_iterations']!=0 or ans['source_iterations']!=150 or ans['source_representation']!='full-sol-u16' or ans['member_board']!=PANEL[i].split():raise ValueError(('transfer provenance',ans))
                            ans['kind']='mapped-sol'; probs=ans['probabilities']
                        if abs(sum(probs)-1)>4e-5 or not all(0<=p<=1 for p in probs):raise ValueError(probs)
                        answers.append(ans)
                    end=perf_counter(); details={}
                    for literal,dest in runs:
                        summary=json.loads((dest/'run.json').read_bytes()); manifest=json.loads((dest/'manifest.json').read_bytes())
                        if (manifest['state'], manifest['completion'],summary['iterations'])!=('completed','max-iterations',150) or (dest/'checkpoint.ckpt').exists():raise ValueError('stopping/output changed')
                        details[literal]={s:summary[s] for s in METRICS};details[literal]['bytes']=(dest/'solution.sol').stat().st_size
                    for orig,ans in zip(plan['original'],answers,strict=True):
                        if ans['kind']=='mapped-sol':
                            source=runs[orig['representative']][1]/'solution.sol'; ps=stock(binary,source,ans['source_history'],''.join(ans['source_combo']))
                            delta=max(abs(x-y) for x,y in zip(ps,ans['probabilities'],strict=True)); ans['stockSourceMaxDifference']=delta
                            if delta>3e-5:raise ValueError(('mapped strategy differs from its stored source',delta))
                    row[mode]={'throughAnswersSeconds':end-t0,'throughWritesSeconds':trained-t0,'queriesSeconds':end-trained,'literalResults':answers,'actualSolves':details}
            for i in (0,2):
                if row['raw']['literalResults'][i]!=row['plan']['literalResults'][i]:raise ValueError('literal representative differs')
                if any(row['raw']['actualSolves'][i][s]!=row['plan']['actualSolves'][i][s] for s in METRICS):raise ValueError('representative quality differs')
            data['trials'].append(row)
    data['medianPairedRatio']={key:median(r['plan'][key]/r['raw'][key] for r in data['trials']) for key in ('throughAnswersSeconds','throughWritesSeconds','queriesSeconds')}
    args.out.write_bytes((json.dumps(data,indent=2,allow_nan=False)+'\n').encode());print('THROUGH_HAND_ANSWERS',data['medianPairedRatio'])


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('binary','planner','transfer','out'):p.add_argument(name,type=Path)
    p.add_argument('--scratch',type=Path,required=True)
    experiment(p.parse_args())
