"""Matched cash-game transfer experiments. Only use a disposable sync study build."""
from argparse import ArgumentParser
from dataclasses import asdict, dataclass, replace
from functools import partial
import json
import os
from pathlib import Path
import subprocess
import tomllib

from open_extract import extract
from screen import checksum
from sync_fixture import fixture
from sync_run import trial


@dataclass(frozen=True)
class Game:
    stack:int
    bb:int
    ante:int
    rake:bool
    opening:int  # chips
    sb3:int      # bb
    bb3:int
    bet:int
    seats:int=3


GAMES={
    'B':Game(100,2,0,True,6,11,12,50),
    'C':Game(100,2,0,False,6,11,12,50),
    'D':Game(40,1,1,True,3,16,17,50),
    'E':Game(200,2,0,True,6,11,12,50),
    'F':Game(100,2,0,True,5,10,11,75),
    'G':Game(150,1,1,True,3,16,17,50,6),
    'H':Game(140,2,0,True,5,11,13,66),
    'I':Game(80,1,1,True,3,13,14,33),
}
OPEN_PAIRS={'J':'B','K':'F','L':'H'}
for code,source in OPEN_PAIRS.items():
    base=GAMES[source]
    GAMES[code]=replace(base,opening=5 if base.opening==6 else 6)
MODES=('all','mass','joint')


def build(seats,steps,boards,evaluation,first,seed,*,game):
    if seats!=game.seats:
        raise ValueError('seat mismatch')
    text=fixture(seats,steps,boards,evaluation,first,seed)
    text=text.replace(f'{seats}-max 150bb | 1/1/1 | Large PF local trial', f'{seats}-max {game.stack}bb transfer')
    text=text.replace('bb_chips = 1',f'bb_chips = {game.bb}').replace('stack = "150c"',f'stack = "{game.stack*game.bb}c"')
    text=text.replace('bb_ante = "1c"',f'bb_ante = "{game.ante}c"')
    if not game.rake:
        text=text[:text.index('[economics.rake]')]+text[text.index('[spot]'):]
    else:
        text=text.replace('cap = "4c"',f'cap = "{4*game.bb}c"')
    text=text.replace('remove call replace raise [3]',f'remove call replace raise [{game.opening/game.bb:g}]')
    text=text.replace('sb_three = 16',f'sb_three = {game.sb3}').replace('bb_three = 17',f'bb_three = {game.bb3}')
    text=text.replace('bet [50%]',f'bet [{game.bet}%]')
    parsed=tomllib.loads(text)
    if (parsed['table']['bb_chips']!=game.bb or parsed['table']['stack']!=f'{game.stack*game.bb}c' or
            parsed['table']['bb_ante']!=f'{game.ante}c' or ('rake' in parsed['economics'])!=game.rake or
            parsed['tree']['params']['sb_three']!=game.sb3 or parsed['tree']['params']['bb_three']!=game.bb3 or
            parsed['tree']['script'].count(f'bet [{game.bet}%]')!=2):
        raise ValueError('invalid game overrides')
    return text


def run(binary,out,code,task,seed_group=None):
    game=GAMES[code]
    root=out/code
    root.mkdir(parents=True,exist_ok=True)
    n=game.seats
    base=1103+100*list(GAMES).index(seed_group or OPEN_PAIRS.get(code,code))
    steps,first,boards=(80,8,8) if n==3 else (32,4,2)
    make=partial(build,game=game)
    evaluation=8 if n==6 else 24
    if task=='plan':
        path=root/'plan.toml'
        path.write_text(make(n,steps,boards,evaluation,first,base),encoding='utf-8',newline='\n')
        subprocess.run([binary,'validate',path,'--resources'],check=True)
        return
    if task in ('a','b'):
        os.environ['SYNC_PLANES']='1'
        t=trial(binary,root,task,n,steps,boards,8,first,base+10*(task=='b'),steps//4,'single',make_fixture=make)
        d=root/task
        data={}
        for mode in MODES[1:]:
            data[mode]=extract(d,d/f'pf-{mode}.json',n,mode,opening=f'raise-to:{game.opening}',small_blind_open=game.bb>1)
        data['training']={k:t[k] for k in ('seed','config','binary','prefix','time','wall','steps')}
        (d/'moves.json').write_text(json.dumps(data,indent=1,allow_nan=False)+'\n',encoding='utf-8')
        print('EXTRACTED',code,task,data['joint']['seconds'],flush=True)
        return
    sources=[]
    for g in 'ab':
        d=root/g
        proof=json.loads((d/'moves.json').read_bytes())
        if proof['training']['binary']!=checksum(binary) or proof['training']['config']!=checksum(d/'input.toml'):
            raise ValueError('different training source')
        for k in MODES[1:]:
            if (proof[k]['before']!=checksum(d/'pf-all.json') or proof[k]['after']!=checksum(d/f'pf-{k}.json') or
                    proof[k]['signals']!=checksum(d/'training.jsonl.zst')):
                raise ValueError('unexpected PF')
        sources.append(proof)
    os.environ.pop('SYNC_PLANES',None)
    t=trial(binary,root,'bank',n,steps,boards,evaluation,first,base+20,steps//4,'single',arm='base',
            compare=[(g,k) for g in 'ab' for k in MODES],eval_seed=43000+base,make_fixture=make)
    games=[tomllib.loads((root/path/'input.toml').read_bytes().decode()) for path in ('bank','a','b')]
    if any(u[key]!=games[0][key] for u in games[1:] for key in ('tree','table','economics','ranges')):
        raise ValueError('evaluation changed game')
    from transfer_scores import report
    data=report(root,game,t)
    data.update(code=code,game=asdict(game),training=sources,bank={k:t[k] for k in ('seed','config','prefix','eval_seed','eval_boards','wall','steps')})
    (root/'result.json').write_text(json.dumps(data,indent=1,allow_nan=False)+'\n',encoding='utf-8')
    print('SCORED',code,data['summary'],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('code',choices=GAMES)
    p.add_argument('--seed-group',choices=GAMES,help='match training, bank and grading draws of this game')
    p.add_argument('tasks',choices=('plan','a','b','bank'),nargs='+')
    a=p.parse_args()
    for task in a.tasks:
        run(a.binary,a.out,a.code,task,a.seed_group)
