"""Use the same two-row arithmetic in both arms. Reprice the last fully finished PF in each time budget."""
import argparse
from dataclasses import asdict, replace
from functools import partial
import json
import os
from pathlib import Path
import tomllib

from bank_replay import replay
from screen import checksum
from sync_fixture import fixture
from sync_report import opener
from sync_run import trial
from transfer_game import GAMES, build
from transfer_scores import report


GAMES_TRAIN = {'A':replace(GAMES['G'], seats=4), **{c:GAMES[c] for c in 'BDE'}}
# Second-pass wall time only. Both runs also continue to an identical endpoint.
BUDGET = {'A':21, 'B':9, 'D':6, 'E':11}
MODES = ('all','expand')


def load(path):
    return json.loads(path.read_bytes())


def write(path, data):
    path.write_text(json.dumps(data, indent=1, allow_nan=False)+'\n', encoding='utf-8')


def inputs(folder):
    cfg = tomllib.loads((folder/'input.toml').read_text(encoding='utf-8'))
    return {key:cfg[key] for key in ('table','economics','ranges','tree')}


def measure(path, r, budget):
    lines = (path/'stderr.log').read_text(encoding='utf-8').splitlines()
    _,step,t,cap = next(s.split() for s in lines if s.startswith('SYNC_CLOCK '))
    _,after,over = next(s.split() for s in lines if s.startswith('SYNC_OVER '))
    if not (int(step)+1 == int(after) and float(t) <= float(cap) == budget < float(over)):
        raise ValueError('time limit not bracketed')
    return dict(step=int(step), seconds=float(t), next_seconds=float(over),
                final=r['time']['seconds'], prefix=r['prefix_seconds'], wall=r['wall'],
                strategy=checksum(path/'pf-clock.json'))


def endpoint(path, record):
    names = ['input.toml',f"prefix-{record['first']}.json",'pf-all.json','training.jsonl.zst',
             'frozen-tables.bin','hu-all.bin.zst',*(f'all-all-{s}.jsonl.zst' for s in (record['eval_seed'],record['eval_seed']+1))]
    return dict(sha256={k:checksum(path/k) for k in names},
                scores=[{k:s['eval'][k] for k in ('nash_conv','held_nash_conv','seats')} for s in record['scores']])


def learn(binary, root, code, g, original):
    game = GAMES_TRAIN[code]
    old = original/(g+'4-ref' if code=='A' else f'{code}/{g}')
    prior = load(old/'trial.json')
    # Retain the previous inputs in full so the historical training results can
    # serve as a separate differential oracle, not a timing baseline.
    seed = prior['seed']
    if prior['arm']!='seed3+shallow' or prior['mode']!='single' or prior['seats']!=game.seats:
        raise ValueError('wrong control')
    reference = endpoint(old, prior)
    result = dict(seed=seed, budget=BUDGET[code], steps=prior['steps'], binary=checksum(binary),
                  historical=prior['binary'], endpoint=reference, runs={})
    for mode in MODES if g=='a' else reversed(MODES):
        if mode=='expand':
            os.environ['SYNC_PLANES']='1'
        else:
            os.environ.pop('SYNC_PLANES',None)
        name = f'{g}-{mode}'
        record = trial(binary,root,name,game.seats,prior['steps'],prior['boards'],prior['eval_boards'],
                       prior['first'],seed,prior['window'],'single',seconds=BUDGET[code],
                       eval_seed=prior['eval_seed'],make_fixture=fixture if code=='A' else partial(build,game=game))
        now = endpoint(root/name, record)
        if now!=reference:
            diff = [k for k,h in now['sha256'].items() if reference['sha256'][k]!=h]
            raise ValueError(f'{code}/{name}: changed {diff}; metrics differ: {now["scores"]!=reference["scores"]}')
        result['runs'][mode] = measure(root/name,record,BUDGET[code])
        print('IDENTICAL',code,g,mode,result['runs'][mode],flush=True)
    write(root/f'{g}.json',result)


def grade(binary, root, code, original, cache, dense):
    if not cache or (dense and code!='A'):
        raise ValueError('expected replay cache, dense bank only for A')
    game = GAMES_TRAIN[code]
    bank = original/(('dense4' if dense else 'frozen4') if code=='A' else f'{code}/bank')
    settings = inputs(bank)
    source = load(bank/'trial.json')
    records = [load(root/f'{g}.json') for g in 'ab']
    paths = []
    if len({source['seed'],*(r['seed'] for r in records)})!=3 or records[0]['binary']!=records[1]['binary']:
        raise ValueError('not independent or mismatched learners')
    for g, r in zip('ab', records, strict=True):
        for mode in MODES:
            d = root/f'{g}-{mode}'
            p = d/'pf-clock.json'
            if checksum(p)!=r['runs'][mode]['strategy'] or inputs(d)!=settings:
                raise ValueError('wrong timed profile or game')
            paths.append(p)
    tag = 'dense' if dense else 'base'
    dest = root/tag
    if dest.exists():
        raise ValueError('expected a new grading directory')
    # Score on new draws rather than selecting the draws used for the open study.
    seed = 61000 + (100 if dense else 0) + 10*list(GAMES_TRAIN).index(code)
    scores = replay(binary,cache,bank,dest,paths,seed=seed)
    write(dest/'prices.json',scores)
    summarize(root,code,tag,original)


def summarize(root,code,tag,original):
    game = GAMES_TRAIN[code]
    dest = root/tag
    scores = load(dest/'prices.json')
    records = [load(root/f'{g}.json') for g in 'ab']
    source = original/(('dense4' if tag=='dense' else 'frozen4') if code=='A' else f'{code}/bank')
    bank = load(source/'trial.json')
    if any(checksum(source/k)!=v for k,v in scores['sha256'].items()):
        raise ValueError('continuation changed')
    timed = []
    full = []
    missing = []
    for i, (g, r) in enumerate(zip('ab', records, strict=True)):
        for j, mode in enumerate(MODES):
            path = root/f'{g}-{mode}'/'pf-clock.json'
            if not checksum(path)==scores['profiles'][2*i+j]==r['runs'][mode]['strategy']:
                raise ValueError('different timed profile')
        path = root/f'{g}-all'/'pf-clock.json'
        timed.append(path)
        for node in load(path)['nodes']:
            if opener(node) and not any(.1<=p<=.9 for _,p in node['probabilities']):
                missing.append(dict(learner=i, seat=node['actor']))
        endpoint_path = path.with_name('pf-all.json')
        if checksum(endpoint_path)!=r['endpoint']['sha256']['pf-all.json']:
            raise ValueError('different endpoint')
        full.append(endpoint_path)
    # Never remove an empty seat or silently reinterpret the original criterion.
    # A second, separately labelled panel fixes hands at the matched endpoint.
    def price(paths):
        return report(root,game,scores,modes=MODES,prices_dir=dest,fixed_paths=paths)
    common = price(full)
    clock = None if missing else price(timed)
    scores.pop('scores')
    data = dict(code=code,game=asdict(game),training=records,bank={**scores,'seed':bank['seed']},
                missing=missing,clock=clock,common=common)
    write(root/f'{tag}.json',data)
    print('SCORED',code,tag,'missing',missing, 'endpoint',common['summary'],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('binary','out','original'):
        p.add_argument(key,type=Path)
    p.add_argument('code',choices=GAMES_TRAIN)
    p.add_argument('tasks',nargs='+',choices=('a','b','base','dense','summarize','summarize-dense'))
    p.add_argument('--cache',type=Path)
    a=p.parse_args()
    folder=a.out/a.code
    folder.mkdir(parents=True,exist_ok=True)
    for task in a.tasks:
        if task in ('a','b'):
            learn(a.binary,folder,a.code,task,a.original)
        elif task.startswith('summarize'):
            summarize(folder,a.code,'dense' if task=='summarize-dense' else 'base',a.original)
        else:
            grade(a.binary,folder,a.code,a.original,a.cache,task=='dense')
