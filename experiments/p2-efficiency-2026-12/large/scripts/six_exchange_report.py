"""Compare all three six-player exports under identical continuations and four fits."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from ordered_train import load
from screen import checksum
from six_exchange import ESTIMATORS,MODES,summarize


def checked(root):
    z=load(root/'six-exchange.json')
    ref=root/'six-control.json'
    old=load(ref)
    if (checksum(ref)!=z['reference'] or z['seeds']!=old['seeds'] or z['bank']['eval_boards']!=24 or
            [t['seed'] for t in z['training']]!=[1603,1613] or z['bank']['seed']!=1623):
        raise ValueError('different historical comparison')
    for t,g,prior in zip(z['training'],z['data'],old['data'],strict=True):
        if (any(g[k]!=v for k,v in prior.items()) or t['drift']>1e-10 or t['oracle']>1e-12 or t['nodes']!=97):
            raise ValueError('changed controls or mass')
        for m in MODES:
            if len(g[m])!=2:
                raise ValueError('missing board pair')
            for r in g[m]:
                for fit in ESTIMATORS:
                    v=r[fit]
                    if (len(v['gains'])!=6 or mean(v['gains'])!=v['conv'] or mean(v['held_gains'])!=v['held'] or
                            bool(v['outside'])!=(v['worst']>900)):
                        raise ValueError('inconsistent seat or extrapolation')
                    seats=v['seat'].values()
                    for k in ('absolute','bias','signed'):
                        value=sum(s['weight']*(abs(s['signed']) if k=='bias' else s[k]) for s in seats)/sum(s['weight'] for s in seats)
                        if abs(value-v[k])>1e-12:
                            raise ValueError('incorrect fixed-hand weighting')
    for fit in ESTIMATORS:
        if any(summarize(z['data'],fit,m)!=z['summary'][fit][m] for m in MODES):
            raise ValueError('different result')
        for mode in MODES[:2]:
            pairs=[(a[fit],b[fit]) for g in z['data'] for a,b in zip(g[mode],g['overlay'],strict=True)]
            print('SIX_WINS',fit,mode,[sum(b[k]<a[k] for a,b in pairs) for k in ('conv','held','absolute','bias','other_abs','other_bias')])
    return z


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>6人150bbで初手を交換</title>
<style>body{font:15px/1.55 system-ui;max-width:1080px;padding:16px;margin:auto;color:#233e50}a{color:#105d92}h1{font-size:1.5rem}h2{font-size:1.17rem}label{display:inline-block;margin:2px 10px 3px 0}select{font:inherit;padding:3px}p{margin:9px 0}table{width:100%;font-variant-numeric:tabular-nums;white-space:nowrap;border-collapse:collapse}th,td{padding:4px 7px;border-bottom:1px solid #d6e5ec;text-align:right}th{background:#edf5f8}td:first-child,th:first-child{text-align:left}div{overflow:auto}.good{color:#006b46}.bad{color:#a43a10}</style>
<a href="./">進捗とLarge</a>　<a target="_blank" rel="noopener" href="six-exchange-a.html">学習1603の実レンジ</a>　<a target="_blank" rel="noopener" href="six-exchange-b.html">学習1613の実レンジ</a>
<h1>6人150bbで、相殺・配分に初手交換を加える</h1>
<p>1/1/1、3bb Open、4,635判断。32反復の短期比較です。特に前の席のOpenが少なく、実戦用の解ではありません。継続先1623。学習1603は71400・71401、1613は71510・71511、各24ボード。</p>
<label>学習 <select id="l"><option value="-1">平均</option><option value="0">1603</option><option value="1">1613</option></select></label><label>採点 <select id="d"><option value="-1">平均</option><option value="0">組1</option><option value="1">組2</option></select></label><label>採点式 <select id="f"><option value="current">現行条件</option><option value="unit">傾き1</option><option value="anchor">既知平均1点</option><option value="lab">旧研究版</option></select></label><label>比較元 <select id="b"><option value="both">相殺・配分</option><option value="all">通常</option></select></label>
<p>単位bb。NashConv・Heldは1人あたり。緑は低下、赤は上昇。固定手は通常版で10〜90%混合したRFI。偏りは席別の符号平均の絶対値を重み付けした値。右2列は別の学習の通常戦略で固定した手です。</p>
<div id="top"></div><h2>交換追加 − 比較元：席別の変化</h2><div id="seat"></div><h2>交換追加 − 比較元：同じボードで回帰式を変えた場合</h2><div id="fit"></div><p>追加の独立標本ではありません。900bb超は絶対行動EVが卓上全チップを超えた件数。外挿の不安定性を示すもので、0件でも収束を意味しません。</p>
<script>const x=PAYLOAD,el=k=>document.getElementById(k),get=k=>el(k).value,avg=v=>v.reduce((s,y)=>s+y,0)/v.length,names={all:'通常',both:'相殺・配分',overlay:'交換追加'},seats=['BTN','SB','BB','UTG','HJ','CO'],cell=(a,b=a)=>`<td class="${a<b?'good':a>b?'bad':''}">${a.toFixed(7)}</td>`,table=(h,b)=>'<table><thead><tr>'+h.split('/').map(s=>`<th>${s}</th>`).join('')+'</tr></thead><tbody>'+b+'</tbody></table>';
function render(){const l=+get('l'),d=+get('d'),f=get('f'),base=get('b'),rows=(m,k=f)=>x.data.filter((t,i)=>l<0||l===i).flatMap(t=>t[m].filter((r,j)=>d<0||d===j).map(r=>r[k])),val=(m,key,k=f)=>avg(rows(m,k).map(t=>t[key]));let b='';for(const [m,name] of Object.entries(names))b+=`<tr><td>${name}</td>`+['conv','held','absolute','signed','bias','other_abs','other_bias'].map(k=>cell(val(m,k),k==='signed'?undefined:val(base,k))).join('')+'</tr>';el('top').innerHTML=table('方式/NashConv/Held/絶対差/符号/偏り/別の絶対差/別の偏り',b);
b='';for(const i of [3,4,5,0,1,2]){const gain=(m,key)=>avg(rows(m).map(v=>v[key][i])),fixed=m=>rows(m).map(v=>v.seat[i]).filter(Boolean),price=(m,key)=>avg(fixed(m).map(v=>v[key]));b+=`<tr><td>${seats[i]}</td>`+['gains','held_gains'].map(k=>cell(gain('overlay',k)-gain(base,k),0)).join('')+(fixed(base).length?['absolute','signed'].map(k=>cell(price(base,k))+cell(price('overlay',k),k==='signed'?undefined:price(base,k))).join(''):'<td colspan="4">対象なし</td>')+'</tr>'}el('seat').innerHTML=table('席/逸脱差/Held差/絶対差 元/交換追加/符号 元/交換追加',b);
b='';for(const opt of el('f').options){const k=opt.value,count=m=>rows(m,k).reduce((s,r)=>s+r.outside,0),peak=m=>Math.max(...rows(m,k).map(r=>r.worst)).toFixed(2);b+=`<tr><td>${opt.text}</td>`+['conv','held','absolute','bias'].map(h=>cell(val('overlay',h,k)-val(base,h,k),0)).join('')+`<td>${count(base)} → ${count('overlay')}</td><td>${peak(base)} → ${peak('overlay')}</td></tr>`}el('fit').innerHTML=table('採点式/逸脱差/Held差/絶対差の変化/偏りの変化/900bb超/最大の絶対行動EV',b)}document.addEventListener('change',render);render()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(HTML.replace('PAYLOAD',json.dumps(checked(a.records),allow_nan=False,separators=(',',':'))),encoding='utf-8')
