"""Use the measured full second pass of each plain training run as its longer budget."""
from argparse import ArgumentParser
from functools import partial
import os
from pathlib import Path
import tomllib

from bank_replay import replay
from ordered_train import GAMES_TRAIN, inputs, load, measure, write
from screen import checksum
from sync_fixture import fixture
from sync_run import trial
from transfer_game import build
from transfer_scores import report


LIMITS = {'A':128,'B':256}


def learn(binary,src,out,code,g):
    plain = src/f'{g}-all'
    old = load(plain/'trial.json')
    proof = load(src/f'{g}.json')
    limit = proof['runs']['all']['final']
    if limit!=old['time']['seconds'] or proof['binary']!=checksum(binary):
        raise ValueError('not the matched control time or binary')
    steps = LIMITS[code]
    os.environ['SYNC_PLANES']='1'
    rec = trial(binary,out,g,old['seats'],steps,old['boards'],old['eval_boards'],old['first'],old['seed'],
                steps//4,'single',seconds=limit,eval_seed=old['eval_seed'],
                make_fixture=fixture if code=='A' else partial(build,game=GAMES_TRAIN[code]))
    if rec['prefix']!=old['prefix']:
        raise ValueError('different initial pass')
    def config(d,expected):
        c = tomllib.loads((d/'input.toml').read_text(encoding='utf-8'))
        for key in ('max_iterations','check_every'):
            if c['solver']['stop'].pop(key)!=expected:
                raise ValueError('unexpected stop')
        return c
    if config(plain,old['steps'])!=config(out/g,steps):
        raise ValueError('not an extension of this control')
    clock = measure(out/g,rec,limit)
    row = dict(seed=rec['seed'], binary=rec['binary'], old_steps=old['steps'], budget=limit,
               source=proof['endpoint']['sha256']['pf-all.json'], prefix=rec['prefix'],
               steps=steps, config=rec['config'], clock=clock)
    write(out/f'{g}.json',row)
    print('LATER',code,g,limit,clock,flush=True)


def grade(binary,cache,src,out,original,code,tag):
    if not cache or (tag=='dense' and code!='A'):
        raise ValueError('invalid grading setup')
    bank=original/(('dense4' if tag=='dense' else 'frozen4') if code=='A' else f'{code}/bank')
    early=load(src/f'{tag}.json')['bank']
    paths=[]
    trained=[]
    for g in 'ab':
        control=src/f'{g}-all'/'pf-all.json'
        candidate=out/g/'pf-clock.json'
        r=load(out/f'{g}.json')
        if checksum(candidate)!=r['clock']['strategy'] or checksum(control)!=r['source']:
            raise ValueError('changed strategy')
        if inputs(bank)!=inputs(out/g) or inputs(bank)!=inputs(control.parent):
            raise ValueError('different game')
        trained.append(r)
        paths.extend((control,candidate))
    dest=out/tag
    scores=replay(binary,cache,bank,dest,paths,seed=early['eval_seed'])
    write(dest/'prices.json',scores)
    if any(scores[k]!=early[k] for k in ('sha256','binary','eval_seed','eval_boards','threads')):
        raise ValueError('different bank or grading environment')
    data=report(out,GAMES_TRAIN[code],scores,modes=('all','expand'),prices_dir=dest,fixed_paths=paths[::2])
    scores.pop('scores')
    data.update(code=code,training=trained,bank={**scores,'seed':early['seed']})
    write(out/f'{tag}.json',data)
    print('LATE_SCORE',code,tag,data['summary'],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ('binary','src','out','original'):
        p.add_argument(key,type=Path)
    p.add_argument('code',choices=LIMITS)
    p.add_argument('tasks',nargs='+',choices=('a','b','base','dense'))
    p.add_argument('--cache',type=Path)
    a=p.parse_args()
    root=a.out/a.code
    root.mkdir(parents=True,exist_ok=True)
    for task in a.tasks:
        if task in ('a','b'):
            learn(a.binary,a.src/a.code,root,a.code,task)
        else:
            grade(a.binary,a.cache,a.src/a.code,root,a.original,a.code,task)
