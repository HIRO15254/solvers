"""Interactive attribution of root Open EV movement on the same pair of draws."""
from argparse import ArgumentParser
import json
from pathlib import Path

import numpy as np

from root_drift import CASES,CLASSES,checksum,compare,load,raw


def label(c,actions,nodes):
    bb=2 if c=='B' else 1
    parts=[]
    for j,a in enumerate(actions):
        node=nodes[actions[:j]]
        if a not in node['actions']:
            raise ValueError('terminal path not in preflop menu')
        seat=('BTN','SB','BB','CO')[node['actor']]
        what=a.split(':')[0]
        name={'fold':'Fold','call':'Call','raise-to':'Raise','check':'Check','all-in':'All-in'}.get(what,what)
        if what=='raise-to':
            name+=f' {int(a.split(":")[1])/bb:g}bb'
        parts.append(f'{seat} {name}')
    return ' → '.join(parts)


def gather(root,records,key):
    c,g=key
    trial=load(records/f'root-drift-{key}.json')
    p=records/f'sign-roles-{c}.json'
    src=load(p)
    i='ab'.index(g)
    s=0 if c=='B' else 3
    folder=root/key
    fixed=src['paired']['both'][2*i]['seat'][str(s)]['classes']
    if trial['source']!=checksum(p) or trial['seed']!=src['training'][i]['seed']:
        raise ValueError('wrong learner')
    profile=root.parent/f'study129/{c}/{g}-open.json'
    if checksum(profile)!=trial['profiles'][1]:
        raise ValueError('different preflop tree')
    nodes={tuple(n['path']):n for n in load(profile)['nodes']}
    sets=[]
    for d,t in enumerate(trial['draws']):
        seed=t['draw']
        if seed!=src['bank']['eval_seed']+d:
            raise ValueError('different draw')
        a,b,f=[raw(folder/m/f'root-{j*2+d}.jsonl.zst',folder/m/f'control{j}-all-{seed}.jsonl.zst',s)
               for m,j in (('native',0),('native',1),('locked',0))]
        z=compare(a,b,f,src['local'][2*i+d]['both'],fixed)
        if any(v!=t[k] for k,v in z.items() if k!='branches'):
            raise ValueError('different summary')
        paths=[label(c,a['labels'][k],nodes) for k in a['hu']]
        v=b['contribution'][b['hu']]-a['contribution'][a['hu']]
        u=b['raw']-a['raw']
        shifts=b['original']-a['original']
        if not np.allclose(shifts,v.sum(axis=0),rtol=0,atol=2*z['rounding']+1e-11):
            raise ValueError('inconsistent drift')
        sets.append(dict(draw=seed,paths=paths,total=v.tolist(),play=u.tolist(),peak=t['worst'],old=a['original'].tolist(),
                         new=b['original'].tolist(),locked=f['original'].tolist(),p=a['opening'].tolist(),q=b['opening'].tolist()))
    if len(sets)!=2 or sets[0]['paths']!=sets[1]['paths']:
        raise ValueError('different terminals')
    for d,t in enumerate(trial['draws']):
        other=sets[1-d]
        h=CLASSES.index(t['worst'])
        if other['new'][h]-other['old'][h]!=t['other_shift']:
            raise ValueError('cross-draw movement changed')
    shifts=np.array([np.array(x['new'])-x['old'] for x in sets])
    f=shifts[:,fixed]
    print('ROOT_PANEL',key,len(fixed),'same sign',int((f.prod(axis=0)>0).sum()),'max',np.max(abs(f)),
          'all changed',np.count_nonzero(shifts),'fixed changed',np.count_nonzero(f),'unchanged p moved',sum(t['unchanged_moved'] for t in trial['draws']),flush=True)
    return dict(code=c,seed=trial['seed'],n=trial['draws'][0]['terminals'],boards=trial['boards'],fixed=fixed,pair=sets)


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Open EVの変化を終端から追う</title>
<style>body{font:15px/1.58 system-ui;color:#21384b;max-width:1120px;padding:16px;margin:auto}a{color:#105d92}h1{font-size:1.46rem}h2{font-size:1.17rem}label{display:inline-block;margin:3px 14px 4px 0}select,button{font:inherit;padding:3px 6px}button{cursor:pointer;margin:3px}p{margin:9px 0}table{width:100%;font-variant-numeric:tabular-nums;white-space:nowrap;border-collapse:collapse}th,td{padding:5px 7px;border-bottom:1px solid #d4e4ec;text-align:right}th{background:#edf5f8;position:sticky;top:0}td:first-child,th:first-child{text-align:left}div{overflow:auto}#branches{max-height:420px}.focus{background:#e8f6f3}.up{color:#106157}.down{color:#a54116}</style>
<style>#branches td:first-child{white-space:normal;min-width:16em}#branches th:first-child{width:65%}</style>
<a href="./">進捗とLarge</a>　<a href="study129.html">先行のみと応答のみ</a><h1>応答が同じでも先頭席のOpen EVが変わる理由</h1>
<p>先行席の手の配分を変えると、フロップに来るレンジも変わります。同じHU方策表でも、レンジ内での相対的な強さから参照する行が変わります。「分類固定」では、変更後のPFを使いながらHUでの先頭席の分類用分布だけを元に戻しました。</p>
<label>学習 <select id="c"><option value="Ab">4人150bb CO・181</option><option value="Aa">4人150bb CO・153</option><option value="Ba">3人100bb BTN・1103</option><option value="Bb">3人100bb BTN・1113</option></select></label>
<label>手 <select id="h"></select></label><label>経路を表示する組 <select id="d"><option value="0">組1</option><option value="1">組2</option></select></label><button id="peak">この組の最大変動手</button>　<a target="_blank" rel="noopener" id="range">PF実レンジ</a>
<p id="meta"></p><div id="quotes"></div><p>単位bb。差は変更後−元。元のPFは相殺・配分後、変更後はそこから先行席だけを交換した場合です。「分類固定」は原因を切り分ける対照で、改善した戦略の採点ではありません。</p>
<h2 id="title"></h2><p>各HU経路がOpen EV差に占める分を、回帰をかける前の変化と回帰による追加の変化に分けました。各行は選択中の手の合計差の絶対値が大きい順。プラスとマイナスは増減であって良否ではありません。</p><div id="branches"></div>
<script>const data=PAYLOAD,hands=HANDS,el=id=>document.getElementById(id),num=v=>`<td class="${v>0?'up':v<0?'down':''}">${v.toFixed(8)}</td>`,table=(h,b)=>'<table><thead><tr>'+h.split('/').map(s=>`<th>${s}</th>`).join('')+'</tr></thead><tbody>'+b+'</tbody></table>',current=()=>data[el('c').value],draw=()=>+el('d').value;
function show(){const t=current(),i=+el('h').value,d=draw(),p=t.pair[d];el('range').href=`sign-roles-${t.code}.html`;el('meta').innerText=`${hands[i]}：${t.fixed.includes(i)?'通常学習の固定混合手':'固定混合手の対象外'}。Open頻度 ${(100*p.p[i]).toFixed(7)}% → ${(100*p.q[i]).toFixed(7)}%。Open後の全${t.n}終端を再集計。各${t.boards}ボード。`;el('quotes').innerHTML=table('採点/元のEV/変更後のEV/差/分類固定EV/分類固定−元',t.pair.map((r,j)=>`<tr class="${j===d?'focus':''}"><td>${r.draw}</td><td>${r.old[i].toFixed(8)}</td><td>${r.new[i].toFixed(8)}</td>${num(r.new[i]-r.old[i])}<td>${r.locked[i].toFixed(8)}</td>${num(r.locked[i]-r.old[i])}</tr>`).join(''));
const z=p.paths.map((s,j)=>({s,v:p.total[j][i],u:p.play[j][i]})).sort((a,b)=>Math.abs(b.v)-Math.abs(a.v)),row=(s,u,v)=>`<tr><td>${s}</td>${num(u)}${num(v-u)}${num(v)}</tr>`;el('title').innerText=`${hands[i]}・${p.draw}のHU ${z.length}経路`;el('branches').innerHTML=table('PF経路/回帰前/回帰分/合計',row('全経路（丸め前）',z.reduce((s,r)=>s+r.u,0),z.reduce((s,r)=>s+r.v,0))+z.map(r=>row(r.s,r.u,r.v)).join(''));el('branches').scrollTop=0}
function peak(){el('h').value=hands.indexOf(current().pair[draw()].peak);show()}el('h').innerHTML=hands.map((h,i)=>`<option value="${i}">${h}</option>`).join('');el('c').onchange=peak;el('h').onchange=show;el('d').onchange=show;el('peak').onclick=peak;peak()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    data={c:gather(a.root,a.records,c) for c in CASES}
    a.out.write_text(HTML.replace('PAYLOAD',json.dumps(data,allow_nan=False,separators=(',',':'))).replace('HANDS',json.dumps(CLASSES)),encoding='utf-8')
