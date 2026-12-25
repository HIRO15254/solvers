"""Independently audit all transfers and show where best-response gains changed."""
from argparse import ArgumentParser
from itertools import combinations
import json
from pathlib import Path

import numpy as np

from action_inversions import COUNT,PLANS,SEEDS
from ordered_report import validate
from ordered_train import load,write
from policy_curve import prepare
from screen import checksum
from sync_report import rows,opener


def oracle(p,v):
    # Upper triangle only; explicitly move equal combo mass between the two classes.
    x=np.array(v['all_regret'])-np.array(v['recent_regret'])
    y=np.array(v['recent_regret'])
    a,b=np.triu_indices(len(p),k=1)
    flow=np.zeros_like(p)
    edges=0
    width=p.shape[1]
    for i,j in combinations(range(width),2):
        # Rank the same conditional action as the candidate. At a near-pure
        # mix, two equal rounded fractions can have distinct complements.
        if width>2:
            i,j=j,i
        mass=(p[:,i]+p[:,j]) if width>2 else np.ones(len(p))
        r=p[:,j]/mass
        d=x[:,j]-x[:,i]
        e=y[:,j]-y[:,i]
        pair=((r[a]<r[b])&(d[a]>d[b])&(e[a]>e[b]))|((r[a]>r[b])&(d[a]<d[b])&(e[a]<e[b]))
        u,w=a[pair],b[pair]
        edges+=len(u)
        if not len(u):
            continue
        size=mass*COUNT
        degree=np.bincount(u,weights=size[w],minlength=len(p))+np.bincount(w,weights=size[u],minlength=len(p))
        transfer=(r[w]-r[u])*size[u]*size[w]/(2*(width-1)*max(degree))
        for col,sign in ((i,-1),(j,1)):
            np.add.at(flow[:,col],u,sign*transfer)
            np.add.at(flow[:,col],w,-sign*transfer)
    return p+flow/COUNT[:,None],edges


def audit(root,g,t):
    folder=root/g
    src=folder/'pf-all.json'
    trace=folder/'training.jsonl.zst'
    if checksum(trace)!=t['history'] or checksum(src)!=t['profiles']['all']:
        raise ValueError('inputs changed')
    signals={tuple(v['path']):v for v in rows(trace)}
    doc=load(src)
    old,reach,_=prepare(doc)
    meta={tuple(r['path']):r for r in t['nodes']}
    targets={}
    for k,v in signals.items():
        if len(v['actions'])<2 or any(signals[k[:i]]['actor']==v['actor'] for i in range(len(k))):
            continue
        q,count=oracle(old[k],v)
        if not np.array_equal(reach[k],COUNT) or meta[k]['edges']!=count or (meta[k]['role']=='rfi')!=opener(v):
            raise ValueError('wrong actions or role')
        targets[k]=q
    if targets.keys()!=meta.keys():
        raise ValueError('decision set changed')
    findings={}
    for name in PLANS[1:]:
        path=root/f'{g}-{name}.json'
        if checksum(path)!=t['profiles'][name]:
            raise ValueError('different transfer')
        updated=load(path)
        for a,b in zip(doc['nodes'],updated['nodes'],strict=True):
            if any(a[h]!=b[h] for h in ('actor','path','actions')):
                raise ValueError('tree changed')
        new,freq,_=prepare(updated)
        worst=mass=drift=0.
        for k,p in old.items():
            if k in targets and name in ('both',meta[k]['role']):
                worst=max(worst,float(abs(targets[k]-new[k]).max()))
                mass=max(mass,float(abs(COUNT@(p-new[k])).max()))
                if np.min(new[k]/p)<.5-1e-9:
                    raise ValueError('overdraw')
            elif not np.array_equal(p,new[k]):
                raise ValueError('unexpected change')
            else:
                drift=max(drift,float(abs((freq[k]-reach[k])@p).max()))
        if worst>1e-12 or mass>1e-10:
            raise ValueError('unmatched realization or oracle')
        findings[name]=dict(error=worst,mass=mass,later=drift)
    return findings


def gather(records,root,c):
    path=records/f'action-inversions-{c}.json'
    z=load(path)
    start,draw=SEEDS[c]
    validate(z,draw)
    if z['bank']['profiles']!=[t['profiles'][k] for t in z['training'] for k in PLANS] or z['case']!=c:
        raise ValueError('wrong grading order')
    checks=[]
    for i,(g,t) in enumerate(zip('ab',z['training'],strict=True)):
        if t['seed']!=start+10*i:
            raise ValueError('different training seeds')
        checks.append(audit(root/c,g,t))
    print('ACTION_CHECK',c,checks,flush=True)
    write(records/f'action-inversions-check-{c}.json',dict(source=checksum(path),checks=checks))
    return z


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>3択以上の初手の入れ替え</title>
<style>body{font:15px/1.6 system-ui;color:#20394b;max-width:1120px;margin:auto;padding:16px}a{color:#126295}h1{font-size:1.5rem}h2{font-size:1.2rem}label{display:inline-block;margin:2px 8px 2px 0}select{font:inherit;padding:2px}p{margin:8px 0}section{border-top:1px solid #a1bbc9;margin-top:1.2em}table{border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums;width:100%}th,td{text-align:right;border-bottom:1px solid #d8e5ea;padding:5px}th{position:sticky;top:0;background:#ecf4f6}td:first-child,th:first-child{text-align:left}div{overflow:auto;max-height:25em}summary{cursor:pointer;margin-top:10px}.good{color:#08644d}.bad{color:#ad411b}</style>
<a href="./">進捗とLarge</a>　<a href="study122.html">Openだけの試験</a><h1>最初の手番で、何を入れ替えるか</h1>
<p>各席で初めて迎える判断のうち、レイズが2回以下で、学習の先頭3/4と末尾1/4の両方で行動の利得順と頻度順が逆の手を交換。各行動の総コンボ量は保ちます。RFIは未参加時のFold対Open。SBがチェックできる場合は応答に分類。後続の別集計なし、新規の通常学習です。</p>
<label>学習 <select id="l"><option value="-1">平均</option><option value="0">1</option><option value="1">2</option></select></label><label>採点 <select id="d"><option value="-1">平均</option><option value="0">組1</option><option value="1">組2</option></select></label><label>固定手 <select id="f"><option value="own">同じ学習の通常</option><option value="other">他方の学習の通常</option></select></label><p>単位bb、NashConv・Heldは1人あたり。右側は各席の逸脱。符号以外は通常より低ければ緑、高ければ赤。固定手と偏りはRFI席で計算。集計から学習を選ぶと手番別の変更量も切り替わります。</p><main></main>
<script>const data=PAYLOAD,avg=v=>v.reduce((a,b)=>a+b,0)/v.length,get=k=>document.getElementById(k).value,labels={all:'通常',rfi:'RFI',response:'応答',both:'両方'},table=(header,body)=>`<div><table><thead><tr>${header.split('/').map(h=>`<th>${h}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></div>`;
function render(){const l=+get('l'),d=+get('d'),f=get('f')==='other';let out='';for(const [c,z] of Object.entries(data)){const seats=c==='A'?['BTN','SB','BB','CO']:['BTN','SB','BB'],first=z.bank.eval_seed,train=z.training.filter((t,i)=>l<0||i===l);let base,body='';out+=`<section><h2>${c==='A'?'4人150bb':'3人80bb'} Ante　<a href="action-inversions-${c}.html" target="_blank" rel="noopener">実レンジと差分</a></h2><p>学習 ${train.map(t=>t.seed).join('・')}、${train[0].steps}反復、変換 ${train.map(t=>(1000*t.seconds).toFixed(1)).join('・')} ms。継続先 ${z.bank.seed}、採点 ${first}・${first+1}、各${z.bank.eval_boards}ボード。</p>`;
for(const [k,name] of Object.entries(labels)){const rows=z.paired[k].filter(r=>(l<0||r.learner===l)&&(d<0||r.draw===first+d)),v=['conv','held','absolute','signed','bias'].map((h,j)=>avg(rows.map(r=>(f&&j>1?r.other:r)[h]))).concat(seats.map((s,i)=>avg(rows.map(r=>r.gains[i]))));if(!base)base=v;body+=`<tr><td>${name}</td>`+v.map((a,j)=>`<td class="${j===3?'':a<base[j]?'good':a>base[j]?'bad':''}">${a.toFixed(6)}</td>`).join('')+'</tr>'}
out+=table('対象/NashConv/Held/絶対差/符号/席別偏り/'+seats.join('/'),body);const nodes=train.flatMap(t=>t.nodes.map(r=>({...r,seed:t.seed}))).sort((a,b)=>b.combos-a.combos);body=nodes.map(t=>`<tr><td>${t.seed}</td><td>${seats[t.seat]}</td><td>${t.role==='rfi'?'RFI':'応答'}</td><td>${t.path.join(' → ')||'root'}</td><td>${t.width}</td><td>${t.edges}</td><td>${t.combos.toFixed(4)}</td><td>${(100*t.max_change).toFixed(3)}</td></tr>`).join('');out+='<details><summary>手番ごとの移動量（到達率による重み付けなし）</summary>'+table('学習/席/対象/手順/選択肢/ペア数/移動コンボ/最大変化pt',body)+'</details></section>'}document.querySelector('main').innerHTML=out}document.addEventListener('change',render);render()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('public',type=Path)
    p.add_argument('cases',nargs='+',choices=SEEDS)
    a=p.parse_args()
    data={c:gather(a.records,a.root,c) for c in a.cases}
    if data.keys()==SEEDS.keys():
        (a.public/'study123.html').write_text(HTML.replace('PAYLOAD',json.dumps(data,allow_nan=False,separators=(',',':'))),encoding='utf-8')
