"""Publish a conditional blind or button study, not a replacement PF solution."""
import argparse
import html
import json
from pathlib import Path

import numpy as np

from blind_windows import measure as one_size, split
from checked_blinds import CLASS, draws, extract
from reweight import mass
from compare import Document
from screen import checksum
from view import render_page, viewer


def branch(nodes, seats, *, button=False):
    prefix = ('fold',)*(seats-(3 if button else 2))
    result = {}
    for row in nodes:
        path = tuple(row['path'])
        if path[:len(prefix)] != prefix:
            continue
        key = path[len(prefix):]
        p = row['actor']
        labels = row['actions']
        a = np.asarray(row['probabilities'])
        valid = p == 1+len(key)%2
        if button:
            valid = p in (0, 1, 2) if key else p == 0
        if (key in result or not valid or not labels or len(set(labels)) != len(labels)
                or a.shape != (169, len(labels)) or not np.isfinite(a).all() or a.min() < 0.
                or not np.allclose(a.sum(axis=1), 1., rtol=0, atol=1e-6)):
            raise ValueError(f'bad blind decision: {key}')
        result[key] = row
    if not result or any(k and k[-1] not in result[k[:-1]]['actions'] for k in result):
        raise ValueError('missing blind path')
    return result


def baseline(path, seats, *, button=False):
    with path.open(encoding='utf8') as stream:
        return branch(Document(stream).nodes(), seats, button=button)


def match(reference, trial):
    if (reference.keys() != trial.keys() or any(reference[k]['actions'] != v['actions']
                                               or reference[k]['actor'] != v['actor']
                                               for k, v in trial.items())):
        raise ValueError('missing decision or changed actions')


def plan(prefix, rows):
    def prob(key, action):
        node = rows[key]
        p = np.asarray(node['probabilities'])
        return p[:, node['actions'].index(action)] / p.sum(axis=1)
    # Split cumulative plans per action, not conditional percentages. Multiple
    # raises (including all-in) need separate fold probabilities by size.
    sb, bb = prob((), 'check'), prob(('check',), 'check')
    result = {}
    for pos, key in enumerate(((), ('check',))):
        for a in rows[key]['actions']:
            if a == 'check':
                continue
            if not a.startswith('raise-to:'):
                raise ValueError('expected a raise after excluding check')
            raised = prob(key, a)
            folded = prob((*key,a), 'fold')
            if pos == 0:
                result[pos,a] = np.vstack((prefix, 1.-raised, bb, folded, np.zeros(169)))
            else:
                result[pos,a] = np.vstack((prefix, sb, 1.-raised, np.zeros(169), sb*folded))
    return result


def measure(plans, cards):
    # Keep the exact two-hand integration of blind_windows. A synthetic
    # complement at one size is not a check: use only that raise's two masses.
    by_size = {k: one_size(v, cards)['mass'] for k,v in plans.items()}
    a = [v for (p,_),v in by_size.items() if p == 0]
    b = [v for (p,_),v in by_size.items() if p == 1]
    at = a[0][0]
    sr, sf = sum(v[1] for v in a), sum(v[2] for v in a)
    facing = b[0][3]
    br, bf = sum(v[4] for v in b), sum(v[5] for v in b)
    np.testing.assert_allclose(at, sr+facing, atol=1e-10, rtol=0.)
    if br > facing+1e-10 or at < 0:
        raise ValueError('invalid action mass')
    def ratio(x,y):
        return x/y if y > 1e-13 else None
    return dict(at=at, raise_sb=ratio(sr,at), fold_bb=ratio(sf,sr), raise_bb=ratio(br,facing),
                fold_sb=ratio(bf,br), xx=max(0.,facing-br), uncontested=sf+bf,
                raises=[dict(actor=pos+1, action=action, mass=v[1 if pos==0 else 4],
                             won=v[2 if pos==0 else 5]) for (pos,action),v in by_size.items()])


def button_plan(rows, seats, prefix):
    node = rows[()]
    prob = np.asarray(node['probabilities'])
    prob = prob / prob.sum(axis=1, keepdims=True)
    button_fold = prob[:, node['actions'].index('fold')]
    blinds = branch(rows.values(), seats)
    return prob, plan(np.vstack((prefix, button_fold)), blinds)


def button_weights(prefix, cards):
    # The last sampled hand is BTN, followed by exact SB/BB integration.
    hands = CLASS[cards[:, ::2], cards[:, 1::2]]
    prior = prefix[np.arange(len(prefix)), hands[:, :-1]].prod(axis=1)
    return np.bincount(hands[:, -1], weights=prior, minlength=169) / len(cards)


def button_stats(weights, labels, prob, blinds):
    if (not np.isfinite(prob).all() or prob.min() < -1e-9 or prob.max() > 1+1e-9
            or not np.allclose(prob.sum(axis=1), 1., atol=1e-9, rtol=0.)):
        raise ValueError('inconsistent button window')
    at = weights.sum()
    if at <= 0.:
        raise ValueError('button unreachable')
    shares = dict(zip(labels, (weights @ prob.clip(0., 1.) / at).tolist(), strict=True))
    np.testing.assert_allclose(at*shares['fold'], blinds['at'], rtol=0., atol=1e-10)
    blinds['button'] = dict(at=at, shares=shares)


def page(args, profiles):
    labels = [s for s,_ in profiles]
    if len(set(labels)) != len(labels):
        raise ValueError('duplicate label')
    # The viewer starts at this decision: everything before it is given,
    # and neither of these players has previously acted.
    data = dict(labels=labels, ref=None, bb=1,
                nodes=viewer.build(profiles, ['BTN', 'SB', 'BB'], {}, {}, {}))
    folds = args.seats - (3 if args.button else 2)
    caption = (f'前の{folds}席が全員Foldした時点を起点とする比較。再学習は前の席の戦略を固定した条件付きの試験で、全卓の新しい解ではありません。'
               if folds else '3人用の木の先頭からの比較です。')
    if folds:
        caption += ' 表示頻度は先に降りた席のカード除去を含まない累積値です。'
    caption += (' 学習時のショーダウンのボード補正あり。' if args.board_ranks
                else ' 学習時のショーダウンのボード補正なし。')
    extra = '''
const caption=document.createElement('div');
caption.style.cssText='padding:9px 15px;background:#fff6df;color:#553b10;border-bottom:1px solid #cdb98c;font:14px system-ui;line-height:1.6';
caption.textContent='CAPTION';
const pane=document.createElement('div');
pane.style.cssText='display:flex;flex:1;min-height:0';
pane.append(document.getElementById('side'), document.getElementById('main'));
document.body.style.flexDirection='column';document.body.prepend(caption,pane);
'''.replace('CAPTION', caption)
    render_page(args.page, data, extra_script=extra)


def run(a):
    reference, other = [baseline(p, a.seats, button=a.button) for p in (a.reference, a.other)]
    match(reference, other)
    # All comparisons, including the other original strategy, use the same
    # card distribution from the earlier seats of the reference profile.
    prefix = extract(a.reference, a.seats)[0][:-(3 if a.button else 2)]
    cards = draws(a.seats, a.seed, a.count)
    profiles = [(html.escape(a.first), reference), (html.escape(a.second), other)]
    if a.button:
        weights = button_weights(prefix, cards)
        labels = reference[()]['actions']

    def plans(nodes):
        return button_plan(nodes, a.seats, prefix) if a.button else (None, plan(prefix, nodes))

    def stats(prob, paths):
        result = measure(paths, cards)
        if a.button:
            button_stats(weights, labels, prob, result)
        return result

    report = dict(seats=a.seats, seed=a.seed, deals=len(cards), reference=checksum(a.reference),
                  other=checksum(a.other), decisions=len(reference),
                  controls=[stats(*plans(rows)) for _, rows in profiles], windows=[])
    t = 0
    prior = {}
    for step in a.steps:
        file = a.folder/f'rows-{step}.json'
        source = json.loads(file.read_bytes())
        rows = branch(source, a.seats, button=a.button)
        if len(rows) != len(source) or step <= t:
            raise ValueError('unexpected decision or snapshot order')
        match(reference, rows)
        prob, p = plans(rows)
        full = stats(prob, p)
        segment = full
        if t:
            fresh = {k:split(prior[k],v,t,step) for k,v in p.items()}
            current = None
            if a.button:
                ratio = mass(t) / mass(step)
                current = (prob - ratio*previous) / (1. - ratio)
            segment = stats(current, fresh)
        entry = dict(start=t+1, end=step, data=checksum(file), whole=full, segment=segment)
        report['windows'].append(entry)
        print('FOCUS_WINDOW',step,*(entry['segment'][k] for k in ('raise_sb','fold_bb','raise_bb','fold_sb')))
        previous, prior, t = prob, p, step
    profiles.append((html.escape(a.label)+f'・{t}回',rows))
    if a.page:
        page(a,profiles)
    with a.out.open('x', encoding='utf8') as f:
        json.dump(report,f,indent=2,allow_nan=False)
        f.write('\n')


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('reference','other','folder','out'):
        p.add_argument(name,type=Path)
    p.add_argument('--seats',type=int,choices=range(3,10),required=True)
    p.add_argument('--steps',type=int,nargs='+',required=True)
    p.add_argument('--seed',type=int,default=62003)
    p.add_argument('--count',type=int,default=8192)
    p.add_argument('--first',default='標準')
    p.add_argument('--second',default='加速')
    p.add_argument('--label',default='条件付き再学習')
    p.add_argument('--button', action='store_true', help='include all decisions from BTN onward')
    p.add_argument('--board-ranks', action='store_true', help='label results trained with board-card correction')
    p.add_argument('--page',type=Path)
    run(p.parse_args())
