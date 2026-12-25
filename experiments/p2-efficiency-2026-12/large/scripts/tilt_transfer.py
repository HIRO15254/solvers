"""Transfer the five preselected postprocessing rules to two other cash games."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from screen import checksum, FIXTURES


def transfer(a,game):
    source=FIXTURES/f'{game}.toml'
    text=source.read_text(encoding='utf8')
    before=text.split('[solver]')[0]
    for key,value in [('first_pass_iterations',16),('max_iterations',96),('check_every',96),
                      ('boards',16),('eval_boards',128)]:
        old,=[s for s in text.splitlines()if s.startswith(key+' = ')]
        text=text.replace(old,f'{key} = {value}')
    if before!=text.split('[solver]')[0]:
        raise ValueError('game has changed')
    with tempfile.TemporaryDirectory(dir=a.dest)as tmp:
        root=Path(tmp);run=root/'run';cfg=root/'input.toml';cfg.write_text(text,encoding='utf8',newline='\n')
        with (a.dest/f'{game}.log').open('wb')as log:
            subprocess.run([a.binary,'solve',cfg,'--out',run,'--threads','2'],stdout=log,stderr=subprocess.STDOUT,
                           env=dict(os.environ,LARGE_TELEMETRY=str(root)),check=True)
        subprocess.run([sys.executable,'-B','-u',Path(__file__).with_name('tilt.py'),a.binary,a.reader,run,
                        root/'2-96.json',root/'test','--boards','64','--seeds','12033','12034'],check=True)
        doc=json.loads((root/'test/tilt.json').read_bytes())
        doc.update(input=checksum(cfg),fixture=checksum(source),game=game)
        with (a.dest/f'{game}.json').open('x',encoding='utf8')as f:
            json.dump(doc,f,indent=2,allow_nan=False);f.write('\n')
        print('TRANSFER',game,flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path);p.add_argument('reader',type=Path);p.add_argument('dest',type=Path)
    p.add_argument('--games',choices=['g3','g4c'],nargs='+',default=['g4c','g3'])
    args=p.parse_args();args.dest.mkdir(parents=True,exist_ok=False)
    for game in args.games:
        transfer(args,game)
