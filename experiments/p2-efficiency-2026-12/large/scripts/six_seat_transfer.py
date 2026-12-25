"""Same second-pass shift rule as 222, on the untouched 190 small trees."""
import argparse
import json
import os
from pathlib import Path
from statistics import mean

from held_train import trial, load, checksum
from id_windows import snapshot, stats, gap, rfi
from six_live import LARGE, write_changed
from six_rfi_grade import RECORDS

ROOT = LARGE / 'study222'
DEST = RECORDS / 'six-seat-transfer.json'


def compare(case, g, binary):
    root = ROOT / case / g
    old = LARGE / 'study190' / case
    ref = old / g / 'normal'
    base = load(ref / 'trial.json')
    text = (ref / 'input.toml').read_text(encoding='utf8').replace('eval_boards = 8\n','eval_boards = 32\n')
    assert checksum(ref/'input.toml') == base['config'] and 'eval_boards = 32\n' in text
    # Select by the other training seed, before looking at either new learner.
    selector = old / ('b' if g == 'a' else 'a') / 'normal'
    hands = snapshot(selector)['hands']
    result = dict(seed=base['seed'], select=checksum(selector/'pf-all.json'), count=len(hands))
    mixed = {}
    for arm in (('shared','separate') if g=='a' else ('separate','shared')):
        folder = root / arm
        if binary and not (folder/'trial.json').exists():
            root.mkdir(exist_ok=True,parents=True)
            for k in ('SYNC_MATCH','SYNC_INITIAL','SIBLING','PAIR_BOARDS','ROLE_PF','SPLIT_TURNS','SAVE_DRIFT'):
                os.environ.pop(k,None)
            os.environ.update(HU_VIEW='normal',ACTIVE_ROWS='full',SYNC_PLANES='1')
            if arm=='separate':
                os.environ['SPLIT_TURNS']='1'
            trial(binary,root,arm,base['seats'],base['steps'],base['boards'],32,base['first'],base['seed'],
                  base['window'],'single',arm=base['arm'],threads=3,eval_seed=base['eval_seed']+22200,
                  make_fixture=lambda *_:text)
        run = load(folder/'trial.json')
        assert (folder/'input.toml').read_text(encoding='utf8') == text
        assert run['case']==arm and run['eval_boards']==32 and run['config']==checksum(folder/'input.toml')
        assert all(run[k]==base[k] for k in ('seats','steps','boards','first','seed','prefix','window','arm'))
        assert run['prefix']==checksum(folder/f"prefix-{run['first']}.json")
        assert [s['seed'] for s in run['scores']]==[base['eval_seed']+22200+i for i in range(2)]
        if binary:
            assert checksum(binary)==run['binary']
        paths = [folder/f"all-all-{s['seed']}.jsonl.zst" for s in run['scores']]
        inputs = [rfi(x) for x in paths]
        def price(h):
            return mean(gap(d[h['actor']]['ev'][h['index']]) for d in inputs)
        measures = stats(hands,price)
        own = snapshot(folder)['hands']
        mixed[arm] = {(h['actor'], h['index']):h for h in own}
        measures['dynamic'] = dict(count=len(own), **stats(own,price))
        result[arm] = dict(**measures, seconds=run['time']['seconds'],
            nash=mean(r['eval']['nash_conv']/run['seats'] for r in run['scores']),
            held=mean(r['eval']['held_nash_conv']/run['seats'] for r in run['scores']),
            binary=run['binary'],trial=checksum(folder/'trial.json'),pf=checksum(folder/'pf-all.json'),
            draws=[checksum(p) for p in paths])
        print(case,g,arm,{k:round(v,6) for k,v in result[arm].items() if isinstance(v,float)},flush=True)
    assert result['shared']['binary']==result['separate']['binary'] and result['shared']['pf']!=result['separate']['pf']
    # Symmetric weights on the overlap: neither arm gets to set all the weights.
    common = sorted(mixed['shared'].keys() & mixed['separate'].keys())
    both = [dict(actor=p, index=i, w=mean(d[p,i]['w'] for d in mixed.values())) for p,i in common]
    for arm, group in mixed.items():
        result[arm]['both'] = dict(count=len(both), **stats(both,
            lambda h:mean(group[h['actor'],h['index']]['prices']['all-all'])))
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['learn','collect','check'])
    parser.add_argument('--binary',type=Path)
    arg=parser.parse_args()
    assert (arg.action=='learn') == (arg.binary is not None)
    result={c:[compare(c,g,arg.binary) for g in 'ab'] for c in ('N3','N4')}
    if arg.action=='check':
        assert result==load(DEST)
    elif arg.action=='collect':
        write_changed(DEST,(json.dumps(result,indent=2,allow_nan=False)+'\n').encode())
