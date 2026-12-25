"""Validate paired movement and report low-support diagnostics and independent prices."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from ordered_train import load
from screen import checksum
from support_curve import DRAWS,MODES


FIELDS=('conv','held','absolute','signed','bias','other_abs','other_bias')


def collect(src):
    out={}
    for c,seed in DRAWS.items():
        x=load(src/f'support-curve-{c}.json')
        t=x['training']
        b=x['bank']
        if (len(t)!=2 or x['source']!=checksum(src/f'joint-export-{c}.json') or x['case']!=c or
                b['eval_seed']!=seed or b['profiles']!=t[0]['sha']+t[1]['sha'] or len(set(b['profiles']))!=8):
            raise ValueError('different evidence')
        for a in t:
            if max(a['error'],a['drift'])>1e-10:
                raise ValueError('not matched')
            for z in a['stats'].values():
                if not (0<=z['initial']<=z['small']<=z['entries'] and 0<=z['early']<=z['own'] and
                        0<=max(z['equal'],z['support'])<=z['moved']+1e-10):
                    raise ValueError('different support counts')
        for m in MODES:
            p=x['paired'][m]
            if [(q['learner'],q['draw']) for q in p]!=[(i,j) for i in (0,1) for j in (seed,seed+1)]:
                raise ValueError('incomplete scores')
            for row,old in zip(p,x['paired']['all'],strict=True):
                for r,s in ((row,old),(row['other'],old['other'])):
                    if r['seat'].keys()!=s['seat'].keys() or any(r['seat'][k][f]!=v[f] for k,v in s['seat'].items() for f in ('classes','weight')):
                        raise ValueError('different fixed hands')
                row['other_abs']=row['other']['absolute']
                row['other_bias']=row['other']['bias']
            if any(mean(q[k] for q in p)!=x['summary'][m][k] for k in FIELDS):
                raise ValueError('summary mismatch')
        for baseline in ('both','equal'):
            print(c,baseline,'vs support',[(f,sum(y[f]<z[f] for y,z in zip(x['paired']['support'],x['paired'][baseline],strict=True))) for f in FIELDS if f!='signed'])
        out[c]=x
    return out


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>学習量に応じた配分</title>
<style>body{margin:auto;max-width:1080px;padding:14px;font:15px/1.56 system-ui;color:#17364c}h1{font-size:1.45rem}h2{font-size:1.12rem}label{display:inline-block;margin:3px 10px 5px 0}a{color:#005884}select{font:inherit;padding:3px}p{margin:7px 0}div{overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{text-align:right;border-bottom:1px solid #d6e2e8;padding:4px 6px}td:first-child,th:first-child{text-align:left}th{background:#e9f4f8}.up{color:#953111}.down{color:#005e49}section{border-top:1px solid #abc;margin-top:15px}</style>
<a href="./">進捗とLarge</a>　<a href="study108.html">元の併用と追加反復</a>
<h1>少ない学習量から優先して動かす効果</h1>
<p>併用から、各行動の累積量を最終反復1回分で割った値 x を使い、x/(1+x) が大きい行動を強調（適応）。同量は従来どおり行動確率で強調。変更前の本人到達で重み付けした移動量を手番ごとにそろえています。</p>
<label>学習 <select id="l"><option value="-1">平均</option><option value="0">1</option><option value="1">2</option></select></label><label>採点 <select id="d"><option value="-1">平均</option><option value="0">組1</option><option value="1">組2</option></select></label><label>色の基準 <select id="b"><option value="both">併用</option><option value="equal">同量</option><option value="all">通常</option><option value="support">適応</option></select></label>
<p>単位bb、逸脱とHeldは1人あたり。低下は緑、上昇は赤（符号を除く）。通常の混合手と重みで固定し、右端2列は他方の学習で固定。Heldは別組で選んだ応答の利得で、負になる場合があります。</p>
<main></main><script>const x=DATA,names={B:'3人100bb・3bb Open',I:'3人80bb・Ante',A:'4人150bb・Ante',F:'3人100bb・2.5bb Open'},labels={all:'通常',both:'併用',equal:'同量',support:'適応'},v=k=>document.getElementById(k).value,avg=a=>a.reduce((s,t)=>s+t,0)/a.length,cell=(a,b=a)=>`<td class="${a<b?'down':a>b?'up':''}">${a.toFixed(7)}</td>`,table=(h,b)=>'<div><table><thead><tr>'+h.split('/').map(t=>`<th>${t}</th>`).join('')+'</tr></thead><tbody>'+b+'</tbody></table></div>',pct=t=>`<td>${(100*t).toFixed(3)}%</td>`;
function show(){let html='';for(const [c,z] of Object.entries(x)){const select=i=>v('l')==='-1'||+v('l')===i,rows=m=>z.paired[m].filter(t=>select(t.learner)&&(v('d')==='-1'||t.draw-z.bank.eval_seed===+v('d'))),val=(m,k)=>avg(rows(m).map(t=>t[k]));html+=`<section><h2>${names[c]}　<a href="support-${c}.html" target="_blank" rel="noopener">実レンジと差分</a></h2><p>学習 ${z.training.map(a=>a.seed).join('／')}、${z.training[0].steps}反復。継続先 ${z.bank.seed}、採点 ${z.bank.eval_seed}／${z.bank.eval_seed+1}、各${z.bank.eval_boards}ボード。</p>`;let body='';for(const [m,label] of Object.entries(labels))body+=`<tr><td>${label}</td>`+['conv','held','absolute','signed','bias','other_abs','other_bias'].map(k=>cell(val(m,k),k==='signed'?undefined:val(v('b'),k))).join('')+'</tr>';html+=table('方式/NashConv/Held/絶対差/符号/偏り/別の絶対差/別の偏り',body);body='';for(const [i,t] of z.training.entries())if(select(i))for(const [k,a] of Object.entries(t.stats))body+=`<tr><td>${t.seed}</td><td>${k==='first'?'本人の初回':'再行動'}</td><td>${a.nodes}</td>`+pct(a.initial/a.entries)+pct(a.small/a.entries)+pct(a.early/a.own)+pct(a.equal/a.moved)+pct(a.support/a.moved)+'</tr>';html+='<details><summary>初回一様が残る割合と実際に動かした量</summary>'+table('学習/手番/判断数/初回のみ/1回以下/重み込み/同量から削減/適応から削減',body)+'<p>強制行動を除いた全手番・手・行動のセル数で計算。「重み込み」は1回以下の行動の本人到達込みの量。右端は全移動量に占める1回以下からの削減分です。対戦相手の到達は含みません。</p></details></section>'}document.querySelector('main').innerHTML=html}document.addEventListener('change',show);show()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    args.out.write_text(HTML.replace('DATA',json.dumps(collect(args.root),allow_nan=False,separators=(',',':'))),encoding='utf-8')
