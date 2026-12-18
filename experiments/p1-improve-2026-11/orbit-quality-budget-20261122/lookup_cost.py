"""Pair two literal-member query implementations against the very same immutable source .sol."""
import argparse
import json
import os
from pathlib import Path
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter

from measure import ROOT, SOURCE, sha
from query_cost import PANEL, output

QUESTIONS = [('starting-street', 'x', 'AdAh'), ('after-two-deals', 'xx[2s]xx[4d]', 'QcQd')]
SEMANTIC = ('requested_history','literal_member_history','requested_combo','source_board','member_board',
            'source_history','source_combo','seat','actions','probabilities','source_iterations',
            'member_training_iterations','source_representation','source_to_member_at_node_cdhs')


def measure(binary, config, sol, history, hand, rss_path):
    argv=['/usr/bin/time','-f','%M','-o',rss_path,binary,'query-sol',config,sol,history,hand]
    start=perf_counter()
    p=subprocess.run(argv,capture_output=True,timeout=75,env={**os.environ,'RAYON_NUM_THREADS':'1'})
    wall=perf_counter()-start
    if p.returncode:raise RuntimeError(p.stderr.decode(errors='replace'))
    result=json.loads(p.stdout)
    if result['source_iterations']!=150 or result['member_training_iterations']!=0 or result['source_representation']!='full-sol-u16':
        raise ValueError(('unexpected artifact origin',result))
    return {'seconds':wall,'maxRssKiB':int(rss_path.read_text())},{k:result[k] for k in SEMANTIC}


def run(a):
    if a.out.exists():raise FileExistsError(a.out)
    bins={k:getattr(a,k).resolve(strict=True) for k in ('solver','planner','prior','candidate')}
    digests={k:sha(p.read_bytes()) for k,p in bins.items()}
    if digests['prior']==digests['candidate']:raise ValueError('same binary in both arms')
    data={'baseline':SOURCE,'priorTransferSource':'9857b07a827408ae7b2d112f16caafd679003ab2','binaries':digests,
          'driverSha256':sha(Path(__file__).read_bytes()),'threadsPerSolve':32,'threadsPerQuery':1,
          'roundsAfterOneWarmup':5,'cases':{}}
    os.environ['RAYON_NUM_THREADS']='32'
    a.scratch.mkdir(exist_ok=True,parents=True)
    with TemporaryDirectory(dir=a.scratch) as tmp:
        w=Path(tmp); cfg=w/'template.toml'; panel=w/'boards.txt'
        raw=(ROOT/'examples/hu-postflop/flop_4bp.toml').read_text(encoding='utf-8')
        marker='[solver.stop]\ntarget = "0.1%pot"'
        if raw.count(marker)!=1 or '[solver]' in raw or '[run]' in raw:raise ValueError('source config changed')
        cfg.write_bytes(raw.replace(marker,'[solver]\nstorage = "f32"\n[solver.stop]\nmax_iterations = 150\ncheck_every = 150\n[run]\nthreads = 32\nfinal_checkpoint = false').encode())
        panel.write_bytes(('\n'.join(PANEL)+'\n').encode()); inputs=w/'all'; output(bins['planner'],'raw',cfg,panel,inputs)
        plan=output(bins['planner'],'plan',cfg,panel)
        if [x['representative'] for x in plan['original']] != [0,0,1,1] or len(plan['group'])!=24:raise ValueError('invalid exact orbit')
        for first,family in ((0,'rainbow'),(2,'monotone')):
            source=inputs/f'{first:05}.toml';member=inputs/f'{first+1:05}.toml'; dest=w/family
            subprocess.run([bins['solver'],'solve',source,'--out',dest],stdout=subprocess.DEVNULL,check=True)
            sol=dest/'solution.sol'
            if json.loads((dest/'run.json').read_bytes())['iterations']!=150 or (dest/'checkpoint.ckpt').exists():raise ValueError('wrong run')
            saved=sha(sol.read_bytes())
            for label,history,hand in QUESTIONS:
                pairs=[]; ref=None
                for k in range(-1,5):
                    pair={}
                    for method in (('prior','candidate') if k%2==0 else ('candidate','prior')):
                        pair[method],answer=measure(bins[method],member,sol,history,hand,w/'rss.txt')
                        if ref is None:ref=answer
                        if answer!=ref:raise ValueError((family,label,method,answer,ref))
                    if k>=0:pairs.append(pair)
                if sha(sol.read_bytes())!=saved:raise ValueError('query mutated the source')
                ratio={m:median(p['candidate'][m]/p['prior'][m] for p in pairs) for m in ('seconds','maxRssKiB')}
                data['cases'][family+'-'+label]={'sourceSolutionSha256':saved,'sourceConfigSha256':sha(source.read_bytes()),
                                                  'memberConfigSha256':sha(member.read_bytes()),'pairs':pairs,'answer':ref,
                                                  'medianPairedRatio':ratio}
                print('LOOKUP',family,label,ratio,flush=True)
    a.out.write_bytes((json.dumps(data,indent=2,allow_nan=False)+'\n').encode())


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('solver','planner','prior','candidate','out'):p.add_argument(name,type=Path)
    p.add_argument('--scratch',type=Path,required=True);run(p.parse_args())
