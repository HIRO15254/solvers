"""Cross-check archived baselines and single-pass exports, then render paired scores and seat effects."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from ordered_train import load
from pure_horizon import ORDER
from screen import checksum
from support_report import FIELDS


def collect(root):
    data={}
    for c in ORDER:
        x=load(root/f'single-strength-{c}.json')
        ref=root/f'pure-horizon-{c}.json'
        old=load(ref)
        if (x['source']!=checksum(ref) or x['bank']['profiles']!=[t['sha'] for t in x['training']] or
                any(x['paired'][m]!=old['paired'][m] for m in ('both','all')) or
                any(t['error']>1e-12 or t['drift']>1e-10 or t['moved']<=0 for t in x['training'])):
            raise ValueError('different source')
        base=x['paired']['all']
        if len(base)!=4:
            raise ValueError('incomplete panel')
        for m,p in x['paired'].items():
            for z,r in zip(p,base,strict=True):
                if z['learner']!=r['learner'] or z['draw']!=r['draw'] or z['gains'].keys()!=r['gains'].keys():
                    raise ValueError('different prices')
                for y,b in ((z,r),(z['other'],r['other'])):
                    if y['seat'].keys()!=b['seat'].keys() or any(y['seat'][s][f]!=v[f] for s,v in b['seat'].items() for f in ('classes','weight')):
                        raise ValueError('different hands')
                z.update(other_abs=z['other']['absolute'],other_bias=z['other']['bias'])
            if any(mean(r[f] for r in p)!=x['summary'][m][f] for f in FIELDS):
                raise ValueError('inconsistent summary')
        data[c]=x
    for m in ('all','both'):
        print(m,[(f,sum(q[f]<p[f] for x in data.values() for p,q in zip(x['paired'][m],x['paired']['double'],strict=True))) for f in FIELDS if f!='signed'])
    return data


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>1回の配分を強める</title>
<style>body{margin:auto;max-width:1080px;padding:14px;font:15px/1.55 system-ui;color:#17364c}h1{font-size:1.45rem}h2{font-size:1.12rem}label{display:inline-block;margin:3px 10px 5px 0}a{color:#005884}select{font:inherit;padding:3px}p{margin:7px 0}div{overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{text-align:right;border-bottom:1px solid #d6e2e8;padding:4px 6px}td:first-child,th:first-child{text-align:left}th{background:#e9f4f8}.up{color:#953111}.down{color:#005e49}section{border-top:1px solid #abc;margin-top:15px}</style>
<a href="./">進捗とLarge</a>　<a href="study107.html">元の長期学習</a>　<a href="study117.html">変更量をそろえた比較</a>
<h1>配分の係数だけを2倍にするとどうなるか</h1>
<p>通常は補正なし。他の2方式は同じ相殺を行い、そこからの配分係数だけを変更しています。学習、採点ボード、継続先を共通にし、係数½だけを新たに採点しました。</p>
<label>学習 <select id="l"><option value="-1">平均</option><option value="0">1</option><option value="1">2</option></select></label><label>採点 <select id="d"><option value="-1">平均</option><option value="0">組1</option><option value="1">組2</option></select></label><label>色の基準 <select id="b"><option value="both">係数¼</option><option value="all">通常</option><option value="double">係数½</option></select></label>
<p>単位bb。逸脱・Heldは1人あたり。低下は緑、上昇は赤（符号を除く）。通常の混合手と重みで固定し、右端2列は他方の学習で固定。Heldは別組で選んだ応答の利得で、負になる場合があります。</p><main></main>
<script>const x=DATA,names={B:'3人100bb・3bb Open',U:'3人150bb・Ante',A:'4人150bb・Ante',V:'4人150bb・別学習',F:'3人100bb・2.5bb Open'},labels={all:'通常',both:'係数¼',double:'係数½'},v=k=>document.getElementById(k).value,avg=a=>a.reduce((s,t)=>s+t,0)/a.length,cell=(a,b=a)=>`<td class="${a<b?'down':a>b?'up':''}">${a.toFixed(7)}</td>`,table=(h,b)=>'<div><table><thead><tr>'+h.split('/').map(t=>`<th>${t}</th>`).join('')+'</tr></thead><tbody>'+b+'</tbody></table></div>';
function show(){let html='';for(const [c,z] of Object.entries(x)){const rows=m=>z.paired[m].filter(t=>(+v('l')<0||+v('l')===t.learner)&&(+v('d')<0||t.draw-z.bank.eval_seed===+v('d'))),val=(m,k)=>avg(rows(m).map(t=>t[k]));html+=`<section><h2>${names[c]}　<a href="strength-${c}.html" target="_blank" rel="noopener">実レンジと差分</a></h2><p>学習 ${z.training.map(a=>a.seed).join('／')}、${z.training[0].steps}反復。継続先 ${z.bank.seed}、採点 ${z.bank.eval_seed}／${z.bank.eval_seed+1}、各${z.bank.eval_boards}ボード。</p>`;let body='';for(const [m,label] of Object.entries(labels))body+=`<tr><td>${label}</td>`+['conv','held','absolute','signed','bias','other_abs','other_bias'].map(k=>cell(val(m,k),k==='signed'?undefined:val(v('b'),k))).join('')+'</tr>';html+=table('方式/NashConv/Held/絶対差/符号/偏り/別の絶対差/別の偏り',body);body='';for(const s of Object.keys(rows('all')[0].gains)){const gain=m=>avg(rows(m).map(t=>t.gains[s]));body+=`<tr><td>${['BTN','SB','BB','CO'][s]}</td>`+Object.keys(labels).map(m=>cell(gain(m),gain(v('b')))).join('')+cell(gain('double')-gain('both'),0)+'</tr>'}html+='<details><summary>席別の逸脱</summary>'+table('席/通常/係数¼/係数½/½と¼の差',body)+'</details></section>'}document.querySelector('main').innerHTML=html}document.addEventListener('change',show);show()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    args.out.write_text(HTML.replace('DATA',json.dumps(collect(args.root),allow_nan=False,separators=(',',':'))),encoding='utf-8')
