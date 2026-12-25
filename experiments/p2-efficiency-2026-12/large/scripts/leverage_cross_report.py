"""Render the full crossover, keeping action-value changes separate from unilateral gains."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from leverage_cross import DRAWS,KEYS,parts
from ordered_train import load
from screen import checksum


def collect(root):
    data={}
    for c,seed in DRAWS.items():
        x=load(root/f'leverage-cross-{c}.json')
        src=root/f'train-leverage-{c}.json'
        old=load(src)
        if (x['source']!=checksum(src) or x['case']!=c or seed!=x['bank']['eval_seed'] or len(x['paired'])!=8 or
                x['bank']['sha256']!=old['bank']['sha256'] or x['bank']['binary']!=old['bank']['binary']):
            raise ValueError('inconsistent continuation')
        for i,t in enumerate(x['training']):
            if t['seed']!=old['training'][i]['seed'] or len(t['mask'])!=8:
                raise ValueError('different learner')
            for k in KEYS:
                if parts([m[k] for m in t['mask']])!=t['values'][k]:
                    raise ValueError('different allocation')
            for j,m in enumerate(t['mask']):
                p=x['paired'][str(j)][2*i:2*i+2]
                if [v['draw'] for v in p]!=[seed,seed+1] or any(mean(v[f] for v in p)!=m[f] for f in KEYS[:5]):
                    raise ValueError('different board draw')
                if j in (0,7) and x['bank']['profiles'][8*i+j]!=old['bank']['profiles'][4*i+1+2*(j==7)]:
                    raise ValueError('different endpoint')
            for idx in range(5):
                for key,field in (('gap','root_abs'),('signed','root_signed')):
                    if abs(sum(v['weight']*v[key][idx] for v in t['hands'])-t['values'][field][idx])>1e-12:
                        raise ValueError('different hand weights')
        data[c]=dict(training=x['training'],seed=seed,continuation=old['bank']['seed'])
        for k in KEYS:
            print(c,k,[round(mean(t['values'][k][i] for t in x['training']),7) for i in range(5)])
    return data


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>BTN初手の悪化を切り分ける</title>
<style>body{font:15px/1.6 system-ui;color:#213949;max-width:1080px;margin:auto;padding:16px}a{color:#1561a0}h1{font-size:1.5rem}h2{font-size:1.25rem}p{margin:.65em 0}label{display:inline-block;margin:3px 10px 3px 0}select{font:inherit;padding:3px}section{border-top:1px solid #acbdc4;margin-top:15px}div{overflow:auto;max-height:30em}table{border-collapse:collapse;width:100%;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{padding:5px 7px;text-align:right;border-bottom:1px solid #d3e0e4}th:first-child,td:first-child{text-align:left}th{background:#eef5f7;position:sticky;top:0}summary{cursor:pointer}details{margin:.6em 0 1em}.bad{color:#ae401e}.good{color:#086955}</style>
<a href="./">進捗とLarge</a>　<a href="study119.html">元の学習と時間比較</a>
<h1>初手の価格を動かしたのは誰の戦略か</h1>
<p>80反復の通常と外挿抑制を、BTN初手・BTNの後続応答・他席に分け、全8通りを別ボードで採点。3要素を入れ替える順番6通りで変化量を平均し、相互作用も各要素に配っています。中3列の合計が通常から抑制への差です。</p>
<label>学習 <select id="l"><option value="-1">平均</option><option value="0">1</option><option value="1">2</option></select></label><label>手別の内訳 <select id="k"><option value="gap">絶対差</option><option value="signed">符号付き</option></select></label>
<p>単位bb。逸脱とHeldは1人あたり。初手は通常の混合手で固定し、和集合はどちらかで混合した手を大きい方の重みで固定。初手Heldは一方の組で選択し他方で採点、全手は実コンボ比。緑は低下、赤は上昇（符号付き以外）。</p><main></main>
<script>const x=DATA,labels={conv:'NashConv',held:'Held',absolute:'全初手 絶対差',signed:'全初手 符号',bias:'席別偏り',root_abs:'BTN 絶対差',root_signed:'BTN 符号',root_held:'BTN 初手Held',full_held:'BTN 全手Held',either_abs:'BTN 和集合 絶対差'},cell=(v,color=false)=>`<td class="${!color||Math.abs(v)<5e-8?'':v<0?'good':'bad'}">${v.toFixed(7)}</td>`,table=(h,b)=>'<div><table><thead><tr>'+h.split('/').map(t=>`<th>${t}</th>`).join('')+'</tr></thead><tbody>'+b+'</tbody></table></div>',avg=a=>a.reduce((x,y)=>x+y,0)/a.length,columns='通常/BTN初手/BTN後続/他席/抑制';
function render(){let html='';const l=+document.getElementById('l').value,k=document.getElementById('k').value;for(const [c,z]of Object.entries(x)){const a=z.training.filter((t,i)=>l===-1||i===l);html+=`<section><h2>3人${c==='D'?'40bb・1/1/1':'100bb・通常ブラインド'}　<a href="leverage-${c}-end.html" target="_blank" rel="noopener">実レンジと差分</a></h2><p>学習 ${a.map(t=>t.seed).join('／')}、継続先 ${z.continuation}、採点 ${z.seed}／${z.seed+1}、各24ボード。</p>`;let body='';for(const [f,name]of Object.entries(labels))body+=`<tr><td>${name}</td>`+[0,1,2,3,4].map(i=>cell(avg(a.map(t=>t.values[f][i])),i>0&&i<4&&!f.includes('signed'))).join('')+'</tr>';html+=table('指標/'+columns,body);body='';for(let i=0;i<8;i++)body+=`<tr><td>${[1,2,4].map(bit=>bit&i?'抑制':'通常').join(' ｜ ')}</td>`+['conv','held','root_abs','root_signed','root_held','full_held'].map(f=>cell(avg(a.map(t=>t.mask[i][f])))).join('')+'</tr>';html+='<details><summary>全8通りを比較</summary>'+table('初手 ｜ 後続 ｜ 他席/NashConv/Held/BTN絶対差/BTN符号/初手Held/全手Held',body)+'</details>';
const hands=a.flatMap(t=>t.hands.map(h=>({...h,seed:t.seed,impact:(h[k][4]-h[k][0])*h.weight}))).sort((u,v)=>Math.abs(v.impact)-Math.abs(u.impact)),percent=p=>(100*p).toFixed(p<.001?6:2);body=hands.map(h=>`<tr><td>${h.seed}</td><td>${h.hand}</td><td>${percent(h.p)}→${percent(h.q)}%</td><td>${h.uniform} / ${h.decisions}</td>`+h[k].map((z,i)=>cell(z,i>0&&i<4&&k==='gap')).join('')+cell(h.impact,k==='gap')+'</tr>').join('');html+='<details><summary>BTNの固定手別・各学習で重みを掛けた変化の大きい順</summary><p>「後続一様」は抑制版で全行動が等確率になったBTNの再行動数。強制行動を除きます。</p>'+table('学習/手/Open/後続一様/'+columns+'/加重差',body)+'</details></section>'}document.querySelector('main').innerHTML=html}document.addEventListener('change',render);render()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(PAGE.replace('DATA',json.dumps(collect(a.root),separators=(',',':'),allow_nan=False)),encoding='utf-8')
