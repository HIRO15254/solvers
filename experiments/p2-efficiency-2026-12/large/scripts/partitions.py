"""Score early flop partitions with later ranges, without new solver passes."""
import argparse
import json
import os
from pathlib import Path
import subprocess

from screen import checksum


def inspect(binary, config, table, snapshots, threads):
    env = dict(os.environ, GAME_FILE=str(config.resolve()), EHS_FILE=str(table.resolve()),
               SNAPSHOTS=os.pathsep.join(str(p.resolve()) for p in snapshots),
               RAYON_NUM_THREADS=str(threads), RUST_TEST_THREADS='1')
    command = [binary,'partition_transfer','--ignored','--nocapture']
    output = subprocess.check_output(command,env=env,text=True,encoding='utf-8')
    rows = [json.loads(line.split('PARTITIONS ',1)[1]) for line in output.splitlines() if 'PARTITIONS ' in line]
    result, = rows
    sample = result['sample']
    if not sample or result['mass'] <= 0 or len(result['range_tv']) != len(snapshots):
        raise ValueError('missing partition observations')
    mass = sum(s['reach'] for s in sample)
    costs = [sum(s['reach'] * s['own'][i] for s in sample)/mass for i in range(len(snapshots))]
    global_cost = sum(s['reach'] * s['global'] for s in sample)/mass
    result.update(binary=checksum(binary),config=checksum(config),table=checksum(table),
                  profiles=[checksum(p) for p in snapshots],threads=threads,coverage=mass/result['mass'],
                  costs=costs,global_cost=global_cost,
                  relative=[c/costs[-1] for c in costs],global_relative=global_cost/costs[-1])
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('config',type=Path)
    p.add_argument('table',type=Path)
    p.add_argument('snapshots',type=Path,nargs='+',help='Last profile defines reference weights and leaf selection')
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--threads',type=int,default=2)
    args=p.parse_args()
    result=inspect(args.binary,args.config,args.table,args.snapshots,args.threads)
    args.out.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print('PARTITION',args.out, {k:result[k] for k in ['coverage','range_tv','relative','global_relative']},flush=True)
