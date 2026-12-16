"""Pay for donor-centred positive certificates and full-BR fallback; Windows only."""
import argparse
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
from time import perf_counter

from joint import Box, CAPS, CORNERS, PANEL, Native, bound, geometry, partition, previous, require, stop

CELLS = [(300,330),(330,400),(301,329),(329,399)]
ENDS = sorted({c for seg in CELLS for c in seg})
TARGET = .05


class Settlement:
    def __init__(self, box):
        self.box = box
        m = box.model
        require(partition(box)[1]==[(300,400),(301,399)], 'withholding breakpoint inside benchmark')
        compat = box.allowed.astype(bool)
        self.leaves = []
        for t,_,gross,old in m.report['rake_oracle_terminals_node_action_matched_chips_rake_chips']:
            matched=(gross-m.game['pot_chips'])//2
            oop=m.raw[t][0]+m.game['nodes'][0]['contrib_chips'][0]+matched
            net=gross-old
            require(net>2,'rank not recoverable from integer awards')
            win=(oop==net)&compat; lose=(oop==0)&compat; tie=compat&~(win|lose)
            require(box.np.all(oop[tie]==(net+1)//2),'unrecognized showdown award')
            self.leaves.append((t,gross,net,win,lose,tie))

    def chips(self, cap):
        m=self.box.model
        for t,gross,old,win,lose,tie in self.leaves:
            net=gross-min(gross*self.box.rake['percent']//100,cap)
            delta=net-old
            yield t, (m.raw[t][0]+delta*win+((net+1)//2-(old+1)//2)*tie,
                      m.raw[t][1]+delta*lose+(net//2-old//2)*tie)

    def activate(self, cap):
        m=self.box.model
        m.bb={t:(a/m.scale,b/m.scale) for t,(a,b) in self.chips(cap)}


def qualifies(box, gains):
    return sum(gains)*50/box.model.pot<=TARGET


def worker(arm, folder):
    box=Box(); settle=Settlement(box)
    at=perf_counter(); ends={}
    if arm=='split':
        for c in ENDS:
            stop(); settle.activate(c)
            for w in CORNERS: ends[c,w]=box.direct(w)
    basis_s=perf_counter()-at; rows=[]; counts={'exact_vertex':0,'bound':0,'direct':0}
    for c in CAPS:
        stop(); active=False
        for w in PANEL:
            if (c,w) in ends:
                _,g=ends[c,w]; method='exact_vertex'
            elif ends and qualifies(box, (g:=bound(box,c,w,ends,CELLS)[1])):
                method='bound'
            else:
                if not active: settle.activate(c); active=True
                _,g=box.direct(w); method='direct'
            counts[method]+=1
            rows.append([c,list(w),g,qualifies(box,g)])
    path=folder/'answers.json'; bundle={'policy':box.policy,'source_game':box.model.report['export_sha256'],'threshold_pct':TARGET,'answers':rows}
    previous.emit(path,bundle)
    require(json.loads(path.read_bytes())==bundle,'answer file did not round-trip')
    return {'counts':counts,'answer_sha256':previous.sha(path),'bytes':path.stat().st_size,'vertex_s':basis_s}


def bench(scratch, audit):
    oracle=json.loads((Path(__file__).with_name('results-windows.json')).read_bytes())
    ref={(r['cap'],tuple(r['coord'])):r['gain_bb'] for r in oracle['rows']}
    box=Box(); settle=Settlement(box); cells_checked=0
    for c in CAPS:
        stop()
        path=audit/f'export-c{c}-w16-16.stdout.json'
        game=json.loads(path.read_bytes())['game']
        require(geometry(game)==geometry(box.game) and game['root_ranges']==box.game['root_ranges'],'audit target mismatch')
        direct=previous.Original(game,{**box.rake,'cap_chips':c},box.np)
        for t,payout in settle.chips(c):
            require(box.np.array_equal(payout,direct.raw[t]),'wrong reconstructed payout')
            cells_checked+=direct.raw[t].size
    pairs=[]; native=Native(None,scratch)
    for idx in range(4):
        pair={}
        for arm in (('direct','split') if idx%2==0 else ('split','direct')):
            stop(); folder=scratch/f'{idx}-{arm}';folder.mkdir(); at=perf_counter()
            with subprocess.Popen([sys.executable,'-B',__file__,'--child',arm,str(folder)],stdout=subprocess.PIPE) as proc:
                try:
                    stdout,_=proc.communicate(timeout=60)
                    require(proc.returncode==0,'delivery failed')
                    rec=json.loads(stdout); elapsed=perf_counter()-at; peak=native.peak(int(proc._handle))
                    require(peak and peak>0,'missing process high-water counter')
                finally:
                    if proc.poll() is None: proc.kill();proc.wait()
            pair[arm]={**rec,'wall_s':elapsed,'peak_bytes':peak}
            out=json.loads((folder/'answers.json').read_bytes()); require(out['policy']==box.policy and out['source_game']==box.model.report['export_sha256'],'wrong donor')
            require([(c,tuple(w)) for c,w,_,_ in out['answers']]==[(c,w) for c in CAPS for w in PANEL],'dropped or reordered request')
            for c,w,g,ok in out['answers']:
                exact=ref[c,tuple(w)]
                require(ok==qualifies(box,exact) and all(y>=x-1e-12 for x,y in zip(exact,g,strict=True)),'incorrect decision or bound')
                if arm=='direct': require(max(abs(y-x) for x,y in zip(exact,g,strict=True))<1e-12,'wrong full BR')
        pairs.append(pair)
    ratios={m:statistics.median(p['split'][m]/p['direct'][m] for p in pairs[1:]) for m in ('wall_s','peak_bytes')}
    return {'pairs_warm_first':pairs,'median_paired_ratios':ratios,'passed':ratios['wall_s']<=.9 and ratios['peak_bytes']<=1.1,'integer_entries_checked':cells_checked,'eligible':sum(qualifies(box,g) for g in ref.values()),'policy_sha256':box.digest,'source_export_sha256':box.model.report['export_sha256'],'bridge_sha256':previous.sha(box.bridge)}


if __name__=='__main__':
    for key in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS','RAYON_NUM_THREADS'):os.environ[key]='1'
    stop()
    if sys.argv[1]=='--child':
        previous.set_limits(4);print(json.dumps(worker(sys.argv[2],Path(sys.argv[3]))))
    else:
        p=argparse.ArgumentParser(description=__doc__);p.add_argument('audit',type=Path);p.add_argument('scratch',type=Path);p.add_argument('output',type=Path);args=p.parse_args()
        args.scratch.mkdir(parents=True,exist_ok=False); result=bench(args.scratch,args.audit);previous.emit(args.output,result);print(result['median_paired_ratios'],result['eligible'],result['pairs_warm_first'][1]['split']['counts'])
