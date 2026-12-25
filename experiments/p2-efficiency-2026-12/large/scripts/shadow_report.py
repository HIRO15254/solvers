"""Show previously unseen response plans and costs, keeping training variants separate."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from ordered_train import load
from screen import checksum
from shadow_reply import DRAWS,MODES,POLICIES


def collect(root):
    data={}
    for c in DRAWS:
        src=root/f'shadow-reply-{c}.json'
        z=load(src)
        prices=load(root/f'shadow-local-{c}.json')
        if prices['source']!=checksum(src) or len(prices['learners'])!=4:
            raise ValueError('wrong hand file')
        z['local']=prices['learners']
        for j,m in enumerate(MODES):
            rows=z['local'][2*j:2*j+2]
            if any(row['seed']!=t[m]['seed'] or row['mode']!=m for row,t in zip(rows,z['training'],strict=True)):
                raise ValueError('wrong hand panel')
            for k in POLICIES:
                for x in rows:
                    d=x['data'][k]
                    if abs(sum(h['w']*mean(map(abs,h['gap'])) for h in d['hands'])-d['mix']['absolute'])>1e-12:
                        raise ValueError('price mismatch')
                print('SHADOW_SUMMARY',c,m,k,[round(mean(v['data'][k]['full']['held'] for v in rows),8),round(mean(v['data'][k]['negative'] for v in rows),8)])
        data[c]=z
    return data


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>未到達の再行動を蓄積</title>
<style>body{font:15px/1.6 system-ui;color:#213949;max-width:1100px;margin:auto;padding:16px}a{color:#1561a0}h1{font-size:1.5rem}h2{font-size:1.25rem}p{margin:.65em 0}label{display:inline-block;margin:3px 10px 3px 0}select{font:inherit;padding:3px}section{border-top:1px solid #acbdc4;margin-top:15px}div{overflow:auto;max-height:27em}table{border-collapse:collapse;width:100%;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{padding:5px 7px;text-align:right;border-bottom:1px solid #d3e0e4}th:first-child,td:first-child{text-align:left}th{background:#eef5f7;position:sticky;top:0}summary{cursor:pointer}details{margin:.6em 0 1em}.bad{color:#ae401e}.good{color:#086955}</style>
<a href="./">進捗とLarge</a>　<a href="study120.html">初手の価格の悪化を分解</a>
<h1>選ばなかった行動の後でも、その先の戦略を蓄積する</h1>
<p>本人の最初の選択だけを等確率とした場合の後続戦略を、学習中に別に集計。元の初回一様を引き、仮の計画を1回目の重みか80回目の重みで足します。初手は変えません。終点分は80回目の戦略でなく、蓄積した平均を使います。</p>
<label>学習法 <select id="m"><option value="leverage">HU外挿抑制</option><option value="all">通常</option></select></label><label>学習 <select id="l"><option value="-1">平均</option><option value="0">1</option><option value="1">2</option></select></label><label>ボード <select id="d"><option value="-1">平均</option><option value="0">組1</option><option value="1">組2</option></select></label><label>固定手 <select id="f"><option value="same">同じ学習の通常</option><option value="other">別学習の通常</option></select></label>
<p>単位bb、逸脱とHeldは1人あたり。緑は低下、赤は上昇（符号を除く）。全手の欄は常にBTNの全169手をコンボ加重・両組で集計。初手Heldは一方で選んだOpenかFoldの別組での利得。負の実行分は不利なOpenの損失にその手のOpen頻度を掛けた値です。</p>
<main></main><script>const x=DATA,el=k=>document.getElementById(k).value,avg=a=>a.reduce((s,t)=>s+t,0)/a.length,labels={all:'元',corrected:'初回分',latest:'終点分'},cell=(a,b=a)=>`<td class="${a<b?'good':a>b?'bad':''}">${a.toFixed(8)}</td>`,table=(h,b)=>'<div><table><thead><tr>'+h.split('/').map(t=>`<th>${t}</th>`).join('')+'</tr></thead><tbody>'+b+'</tbody></table></div>';
function render(){let html='';const m=el('m'),l=+el('l'),d=+el('d'),other=el('f')==='other';for(const [c,z] of Object.entries(x)){const match=i=>l<0||l===i,learners=z.training.filter((q,i)=>match(i)).map(t=>t[m]),local=z.local.filter(t=>t.mode===m).filter((q,i)=>match(i)),pair=f=>learners.map(f).join(' / ');html+=`<section><h2>3人${c==='D'?'40bb・1/1/1':'100bb・通常ブラインド'}　<a href="shadow-${c}-${m}.html" target="_blank" rel="noopener">実レンジと差分</a></h2><p>学習 ${pair(t=>t.seed)}、継続先 ${z.bank.seed}、採点 ${z.bank.eval_seed}／${z.bank.eval_seed+1}、各24ボード。</p>`;let body='',base;for(const [k,name] of Object.entries(labels)){const rows=z.paired[m+'_'+k].filter(r=>match(r.learner)&&(d<0||r.draw===z.bank.eval_seed+d)),scores=['conv','held','absolute','signed','bias'].map((f,j)=>avg(rows.map(r=>(other&&j>=2?r.other:r)[f])));scores.push(avg(local.map(t=>t.data[k].full.held)),avg(local.map(t=>t.data[k].negative)));if(!base)base=scores;body+=`<tr><td>${name}</td>`+scores.map((v,j)=>cell(v,j===3?v:base[j])).join('')+'</tr>'}html+=table('方式/NashConv/Held/絶対差/符号/席別偏り/初手Held/負の実行分',body);
html+=`<p>初回のみの再行動 ${pair(t=>t.empty)} 行、うち変更 ${pair(t=>t.changed)} 行（手×判断）。追加集計 ${pair(t=>(t.extra*1000).toFixed(2))}ms、初回分の適用 ${pair(t=>(t.apply*1000).toFixed(2))}ms、累積値の追加配列 ${(learners[0].bytes/1024).toFixed(1)} KiB。</p>`;
const hands=local.flatMap(t=>t.data.all.hands.map((a,j)=>{const y=Object.keys(labels).map(k=>t.data[k].hands[j]),v=y.map(h=>d<0?avg(h.gap):h.gap[d]);return {seed:t.seed,hand:a.hand,p:a.p,score:v,delta:a.w*(Math.abs(v[1])-Math.abs(v[0]))}})).sort((a,b)=>Math.abs(b.delta)-Math.abs(a.delta));body=hands.map(h=>`<tr><td>${h.seed}</td><td>${h.hand}</td><td>${(100*h.p).toFixed(6)}%</td>`+h.score.map(v=>cell(v)).join('')+cell(h.delta,0)+'</tr>').join('');html+='<details><summary>同じ学習の通常版で固定したBTNの各手：Open−Fold</summary><p>選択した組の符号付き平均を表示。加重差は初回分と元の符号付き平均の絶対値の差に各学習のBTN内の手の重みを掛けています。</p>'+table('学習/手/Open/元/初回分/終点分/加重差',body)+'</details></section>'}document.querySelector('main').innerHTML=html}document.addEventListener('change',render);render()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(HTML.replace('DATA',json.dumps(collect(a.root),separators=(',',':'),allow_nan=False)),encoding='utf-8')
