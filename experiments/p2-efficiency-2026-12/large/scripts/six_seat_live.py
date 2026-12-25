"""Publish study223 only. Compare the two cold starts at identical pass-two counts."""
import json
from six_live import LARGE, STEPS, generate, mixed_cohort, mixed_metrics, read_object, write_changed

RUN = LARGE / 'study223'
REF = LARGE / 'study219'
PUBLIC = LARGE / 'public'


def compare(ref, run):
    pairs = []
    anchor = read_object(ref / 'six-live-cache/part5500.json')['point']
    pilot = mixed_cohort(anchor,10)
    pilot.pop('SB')
    if anchor['t'] != 5500 or sum(map(len,pilot.values())) != 41:
        raise ValueError('unexpected pilot cohort')
    for t in STEPS:
        caches = [root / f'six-live-cache/part{t}.json' for root in (ref,run)]
        if not all(x.exists() for x in caches):
            continue
        a,b = [read_object(x)['point'] for x in caches]
        if a['t'] != t or b['t'] != t or a['first'] != 500 or b['first'] != 500:
            raise ValueError('unpaired milestone')
        selectors = [mixed_cohort(x,10) for x in (a,b)]
        row = {'iteration':t}
        for name, root, x in (('shared',ref,a), ('separate',run,b)):
            summary = read_object(root/f'part{t}-run/run.json')
            row[name] = dict(nash_per_seat=x['nash']/6,held_per_seat=summary['evaluation']['held_nash_conv']/6,
                             pilot_41=mixed_metrics(x,pilot),
                             fixed_shared=mixed_metrics(x,selectors[0]),fixed_separate=mixed_metrics(x,selectors[1]))
        pairs.append(row)
    return pairs


if __name__=='__main__':
    stage = RUN / 'preview.html'
    saved = {int(p.parent.name[4:-4]) for p in RUN.glob('part*-run/proof.json')}
    target = read_object(RUN/'live.json')['target']
    steps = sorted(saved | set(STEPS) | set(range(6500,target+1,500)))
    generate(RUN, stage, RUN/'build/release/solvers.exe', steps)
    page = stage.read_text(encoding='utf8').replace('6-max Large｜計算ライブ','6-max Large｜席別ボード・新規学習')
    nav = '<p><a href="six-live.html">従来版（共有ボード）</a> · <a href="six-seat-pairs.json">同じ反復数での比較（JSON）</a></p>'
    # Do not imply that an iteration-matched baseline exists after 6000.
    extra = []
    anchor = read_object(REF/'six-live-cache/part5500.json')['point']
    pilot = mixed_cohort(anchor,10)
    pilot.pop('SB')
    for n in sorted(saved-set(STEPS)):
        cache = RUN/f'six-live-cache/part{n}.json'
        if cache.is_file():
            x = read_object(cache)['point']
            extra.append(dict(iteration=n,nash_per_seat=x['nash']/6,pilot_41=mixed_metrics(x,pilot),
                              dynamic=mixed_metrics(x,mixed_cohort(x,10))))
    report = dict(first=500, target=target, paired_through=6000, unpaired=extra, seats=6, boards_per_seat=32, cold_start=True,
                  cutoff_percent=10, evaluation='saved', pilot_41='shared 5500, UTG through BTN', points=compare(REF,RUN))
    write_changed(PUBLIC/'six-seat-pairs.json',(json.dumps(report,indent=2,allow_nan=False)+'\n').encode())
    write_changed(PUBLIC/'six-seat-live.html',page.replace('</header>',nav+'</header>',1).encode())
