"""Screen physically dealt 8-max paths without solving, editing or renormalizing the profiles."""
from collections import Counter
import numpy as np

from cold_call import prices
from compare import Document, seat_names
from id_persistence import checksum, load, write
from rare_capacity import STUDY, RECORDS, MENU
from seat_bunching import X, Y, CLASS

SEATS = seat_names(8)
KEYS = ['approved',*MENU]
N, BLOCKS = 32768, 32
CLASS_ID = np.full((52,52),-1,dtype=np.int16)
CLASS_ID[X,Y] = CLASS_ID[Y,X] = CLASS


def classify(history, actor, act):
    call, raise_ = act.startswith('call:'), act.startswith('raise-to:')
    if not (call or raise_):
        return []
    raises = [k for k,(_,s) in enumerate(history) if s.startswith('raise-to:')]
    if not raises:
        return []
    n = len(raises)
    flats = sum(s.startswith('call:') for _,s in history[raises[-1]+1:])
    blind = actor in (1,2)
    tags = []
    if n==1:
        if flats==1 and call:
            return [{1:'sb_over',2:'bb_over'}.get(actor,'approved')]
        if raise_ and flats==2 and actor==2:
            return ['bb_double']
        if raise_ and flats==1 and not blind:
            return ['ip_sq']
    if n==2 and raise_:
        if not any(i==actor and s.startswith(('call:', 'raise-to:')) for i,s in history):
            tags.append({1:'sb_cold',2:'bb_cold'}.get(actor,'ip_cold'))
            if any(s.startswith('call:') for _,s in history[raises[0]+1:raises[1]]):
                seat, size = history[raises[1]]
                if seat not in (1,2):
                    assert size=='raise-to:15'
                    tags.append('sq_cold')
                elif seat==1:
                    assert actor==2 and size=='raise-to:17'
                    tags.append('sb_sq_cold')
        elif flats:
            tags.append('flatter_4')
    if call and flats==1 and n in (2,3):
        tags.append('over3' if n==2 else 'over4')
    if n==3 and raise_ and not act.endswith(':all-in'):
        tags.append('five')
        if 8-sum(s=='fold' for _,s in history) >= 3:
            tags.append('five_multi')
    return tags


def graph(src, viewer):
    nodes = {}
    with src.open(encoding='utf8') as f:
        for node in Document(f).nodes():
            path = tuple(node['path'])
            nodes[path]=(node['actor'],node['actions'],node['probabilities'])
    paths = [()]
    parents = {():()}
    candidates = {}
    edges = {}
    tags = Counter()
    for idx,path in enumerate(paths):
        actor, acts, _ = nodes[path]
        history = parents.pop(path)
        for k,act in enumerate(acts):
            kinds = classify(history,actor,act)
            if kinds:
                candidates.setdefault(path,[]).append((idx,k,kinds))
                tags.update(kinds)
            child = path+(act,)
            if 'approved' not in kinds and child in nodes:
                parents[child] = history+((actor,act),)
                edges[idx,k] = len(paths)
                paths.append(child)
    assert tags['approved']==20 and set(tags)==set(KEYS)
    assert sum(len(n[1]) for n in nodes.values())+1==52350
    # Count the exact surviving branches of the saved tree, including terminals.
    surviving = 1+sum(len(nodes[p][1]) for p in paths)-tags['approved']
    assert surviving==21891, surviving
    del parents
    # Each menu cuts at most one edge on a trajectory. Independently check
    # the removed subtrees against the solver's admission estimate.
    sizes = [1]*len(paths)
    for i in reversed(range(len(paths))):
        sizes[i] += sum(sizes[edges[i,k]] if (i,k) in edges else 1
                        for k in range(len(nodes[paths[i]][1])))
    removed = Counter()
    for path, items in candidates.items():
        for i,k,names in items:
            for name in names:
                if name!='approved':
                    removed[name] += sizes[edges[i,k]] if (i,k) in edges else 1
            if 'bb_double' in names:
                assert nodes[path][1] == ['fold','raise-to:16']
            if 'five' in names:
                assert any(x.startswith('raise-to:') and x.endswith(':all-in') for x in nodes[path][1])
    for tag, r in load(RECORDS/'rare-capacity.json')['cases'].items():
        assert surviving-removed[tag]==r['nodes'], (tag,surviving-removed[tag],r['nodes'])
    values = prices(viewer, set(candidates))
    size = len(paths)
    width = max(len(nodes[p][1]) for p in paths)
    acting = np.empty(size,np.int8)
    prob = np.zeros((size,169,width))
    targets = np.full((size,width),-1,np.int32)
    codes = np.zeros((size,width),np.int32)
    gap = np.zeros_like(prob)
    for idx,path in enumerate(paths):
        actor, acts, rows = nodes.pop(path)
        acting[idx] = actor
        prob[idx,:,:len(acts)] = rows
        for k in range(len(acts)):
            targets[idx,k]=edges.get((idx,k),-1)
        if path not in candidates:
            continue
        labels, saved = values[path]
        assert labels==acts and np.max(np.abs(saved[:,:,0]-rows)) < 2/65535
        for _,k,kinds in candidates[path]:
            codes[idx,k] = sum(1<<KEYS.index(tag) for tag in kinds)
            other = np.delete(saved[:,:,1], k, axis=1)
            gap[idx,:,k] = np.maximum(0, saved[:,k,1]-other.max(1))
    assert np.isfinite(gap).all() and abs(prob.sum(2)-1).max()<1e-9
    return acting, targets, codes, prob, gap, paths, tags


def deals(rng):
    cards = rng.integers(52,size=(16,N),dtype=np.int16)
    for j in range(1,16):
        duplicate = (cards[:j]==cards[j]).any(0)
        while duplicate.any():
            cards[j,duplicate] = rng.integers(52,size=duplicate.sum(),dtype=np.int16)
            duplicate = (cards[:j]==cards[j]).any(0)
    hands = CLASS_ID[cards[::2],cards[1::2]]
    assert hands.min()>=0
    return hands


def run(key, folder, saved):
    src = STUDY/folder/'2-1000.json'
    assert checksum(src)==saved['source']
    acting, targets, codes, prob, gap, paths, tags = graph(src,STUDY/'public'/saved['viewer'])
    rng = np.random.default_rng(215)
    width = prob.shape[2]
    multi = np.arange(1+codes.max())[:,None] & (1<<np.arange(len(KEYS))) != 0
    cdf = np.cumsum(prob,axis=2)
    totals = np.zeros((BLOCKS,len(KEYS),3))
    by_edge = np.zeros_like(codes,dtype=float)
    for batch in range(BLOCKS):
        hands = deals(rng)
        ids = np.arange(N)
        state = np.zeros(N,np.int32)
        while ids.size:
            hand = hands[acting[state],ids]
            # Integrate the current action instead of counting just the sampled one.
            candidate = codes[state]
            at,k = np.nonzero(candidate)
            if len(k):
                s,h = state[at],hand[at]
                mask = candidate[at,k]
                p = prob[s,h,k]
                g = gap[s,h,k]
                np.add.at(by_edge,(s,k),p)
                for column,weight in enumerate((p,g,g*p)):
                    hist = np.bincount(mask,weights=weight)
                    totals[batch,:,column] += hist @ multi[:len(hist)]
            choice = (cdf[state,hand,:width-1] <= rng.random((len(ids),1))).sum(1)
            following = targets[state,choice]
            keep = following>=0
            ids,state = ids[keep],following[keep]
    totals /= N
    out = {}
    for j,tag in enumerate(KEYS):
        freq,risk,used = totals[:,j].mean(0)
        se = totals[:,j,0].std(ddof=1)/np.sqrt(BLOCKS)
        i,k = np.unravel_index(np.argmax(by_edge*((codes & (1<<j))!=0)),codes.shape)
        assert used<=risk+1e-12 and 0<=freq<=1
        out[tag]=dict(frequency=freq,se=se,opportunity=risk,used=used,actions=tags[tag],
                      example=dict(path=paths[i],actor=SEATS[acting[i]],mass=by_edge[i,k]/(BLOCKS*N)))
        print(key,tag, tags[tag], 'per 10k, SE, favorable bb/100',*(round(v,5) for v in (freq*1e4,se*1e4,risk*100)),flush=True)
    # Independent check against the 20-path, conditioned card-removal calculation.
    ref = saved['groups']['any_noIPover']
    assert abs(out['approved']['frequency']-ref['called'])<6*(ref['se']+out['approved']['se'])
    return out


if __name__=='__main__':
    source = load(RECORDS/'cold-call.json')['profiles']
    result = {k:run(k,folder,source[k]) for k,folder in [('public','shelter'),('standard','steady')]}
    write(RECORDS/'rare-lines.json',dict(seed=215,blocks=BLOCKS,per_block=N,profiles=result))
