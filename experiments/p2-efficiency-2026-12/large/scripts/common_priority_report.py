"""Evaluate common-movement priority at the full allocation volume using archived paired controls."""
from argparse import ArgumentParser
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from statistics import mean

from common_transfer import CASES,FIELDS,checksum,load
from common_transfer_report import KEYS,checked


def collect(root,c):
    with redirect_stdout(StringIO()):
        ref=checked(root,c)
    prior=root/f'common-grade-{c}.json'
    bank=load(prior)['prices']
    exports=root/f'priority-parts-{c}.json'
    parts=load(exports)
    x=load(root/f'priority-grade-{c}.json')
    if (x['source']!=checksum(prior) or x['exports']!=checksum(exports) or
            any(x['prices'][k]!=bank[k] for k in KEYS) or x['prices']['profiles']!=[t['result'] for t in parts]):
        raise ValueError('new cohort or policy')
    for t,old in zip(parts,ref['runs'],strict=True):
        if (t['seed']!=old['seed'] or max(t[k] for k in ('drift','matched','oracle'))>1e-10 or t['min_ratio']<=0 or
                t['source']!=checksum(root/f'common-parts-{c}.json')):
            raise ValueError('different training or failed transfer')
    for v,b in zip(x['rows'],ref['panel']['control'],strict=True):
        if (v['learner']!=b['learner'] or v['draw']!=b['draw'] or set(v['seat'])!=set(b['seat']) or
                any(w[k]!=b['seat'][i][k] for i,w in v['seat'].items() for k in ('weight','classes'))):
            raise ValueError('price mismatch')
        w=v['seat'].values()
        for k in ('absolute','signed','bias'):
            recomputed=sum(r['weight']*(abs(r['signed']) if k=='bias' else r[k]) for r in w)/sum(r['weight'] for r in w)
            if abs(v[k]-recomputed)>1e-12:
                raise ValueError('mixed aggregate mismatch')
    for m in ('allocate','control','first','agree'):
        pair=list(zip(x['rows'],ref['panel'][m],strict=True))
        print('PRIORITY_PAIRS',c,m,[(round(mean(v[k]-b[k] for v,b in pair),7),sum(v[k]<b[k] for v,b in pair)) for k in FIELDS[:-1]])
    ref['panel']['priority']=x['rows']
    ref['training']=parts
    return ref


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>移動量を保った優先配分</title>
<style>body{font:15px/1.55 system-ui;max-width:1080px;margin:auto;padding:15px;color:#163a51}a{color:#0b5988}h1{font-size:1.5rem}h2{font-size:1.14rem;margin-bottom:5px}p{margin:8px 0}label{display:inline-block;margin:4px 12px 4px 0}select{font:inherit;padding:4px}div{overflow:auto}table{width:100%;white-space:nowrap;border-collapse:collapse;font-variant-numeric:tabular-nums}th,td{padding:4px 7px;text-align:right;border-bottom:1px solid #d5e4ec}th{background:#edf5fa}td:first-child,th:first-child{text-align:left}.good{color:#00663d}.bad{color:#a13714}</style>
<a href="./">進捗とLarge</a>　<a href="study167.html">共通分だけに縮小した場合</a>
<h1>配分型の移動量を維持し、2方式の共通部分を優先</h1>
<p>各手番で、二期間補正と配分型が一致する量を配分型から比例して引き、同じ量を一致した手に振り替えます。行動総量・確率の移動量は通常戦略の本人到達で測定。採点から倍率は選んでいません。</p>
<label>比較元 <select id="base"><option value="allocate">同量の配分型</option><option value="control">通常</option><option value="first">二期間補正</option><option value="agree">共通分のみ</option></select></label><label>学習 <select id="g"><option value="-1">2学習平均</option><option value="0">1つ目</option><option value="1">2つ目</option></select></label><label>ボード <select id="d"><option value="-1">2組平均</option><option value="0">組1</option><option value="1">組2</option></select></label>
<h2>優先配分 − 比較元（bb）</h2><div id="out"></div>
<p>括弧は低下した組の数。緑は低下、赤は上昇。NashConvとHeldは1席あたり。Heldは別標本での推定で、負になる場合もあります。固定手は独立継続先で10〜90%のRFI。偏りは席別の符号平均の絶対値を重み付けした値。</p>
<label>詳細 <select id="tree"><option value="B">3人100bb・241回</option><option value="I">3人80bb Ante・241回</option><option value="N3">3人60bb・81回</option><option value="N4">4人120bb Ante・57回</option></select></label><p id="draws"></p><div id="raw"></div>
<h2>比較レンジと追加費用</h2><div id="timing"></div><p>転用量は配分型と優先配分の差の絶対値和を半分にした延べコンボ。最小確率比は優先配分÷通常。計算はPythonでの配分型・共通分・振替の算出。入出力込みは保存済みの通常・二期間の読込から出力までで、二期間補正の作成費は別です。</p>
<script>const data=DATA,el=k=>document.getElementById(k),get=k=>el(k).value,mean=a=>a.reduce((s,v)=>s+v,0)/a.length,ks=['conv','held','absolute','bias'],names={control:'通常',allocate:'配分型',first:'二期間補正',agree:'共通分のみ',priority:'優先配分'},cell=(x,b=x,t='')=>`<td class="${x<b?'good':x>b?'bad':''}">${x.toFixed(7)}${t}</td>`,table=(id,h,b)=>el(id).innerHTML='<table><thead><tr>'+h.split('/').map(k=>`<th>${k}</th>`).join('')+'</tr></thead><tbody>'+b+'</tbody></table>';
function paint(){const base=get('base'),g=+get('g'),d=+get('d'),tree=get('tree'),sel=(c,m)=>data[c].panel[m].filter((r,i)=>(g<0||g===r.learner)&&(d<0||d===i%2)),v=(m,k)=>mean(sel(tree,m).map(s=>s[k])),x=data[tree];table('out','木/NashConv/Held/固定絶対差/偏り',[...el('tree').options].map(o=>{const a=sel(o.value,'priority'),b=sel(o.value,base);return `<tr><td>${o.text}</td>`+ks.map(k=>{const delta=a.map((u,i)=>u[k]-b[i][k]);return cell(mean(delta),0,` (${delta.filter(s=>s<0).length}/${delta.length})`)}).join('')+'</tr>'}).join(''));
el('draws').textContent=`採点 ${[...new Set(sel(tree,'control').map(r=>r.draw))].join('・')} 各${x.boards}ボード。符号はOpen−Fold。`;table('raw','方式/NashConv/Held/固定絶対差/偏り/符号',Object.entries(names).map(([m,n])=>`<tr><td>${n}</td>`+[...ks,'signed'].map(k=>cell(v(m,k),k==='signed'?undefined:v(base,k))).join('')+'</tr>').join(''));
table('timing','学習/移動量/転用量/最小確率比/計算 ms/入出力込み ms',x.training.map((t,i)=>g<0||g===i?`<tr><td><a href="study168-${tree}-${'ab'[i]}.html" target="_blank" rel="noopener">${t.seed} 実レンジ</a></td>`+[x.runs[i].volume[1],t.reassigned,t.min_ratio,1000*t.seconds,1000*t.wall].map(u=>`<td>${u.toFixed(4)}</td>`).join('')+'</tr>':'').join(''))}
document.addEventListener('change',paint);paint()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    data={c:collect(a.records,c) for c in CASES}
    a.output.write_text(PAGE.replace('DATA',json.dumps(data,allow_nan=False,separators=(',',':'))),encoding='utf-8')
