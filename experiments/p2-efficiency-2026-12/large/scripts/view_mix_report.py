"""Which hands move from raises to calls? Show both directions and all-seat consequences."""
from argparse import ArgumentParser
import json
from pathlib import Path
from view_mix import load,checksum,DRAWS


def panel(records,public,c):
    source=records/f'view-mix-{c}.json'
    mix=load(source)
    grade=load(records/f'view-reprice-{c}.json')
    baseline=records/f'held-end-{c}.json'
    if (grade['source']!=checksum(source) or mix['source']!=checksum(baseline) or
            any(not (public/f'study191-{c}-{g}.html').is_file() for g in 'ab')):
        raise ValueError('different response profiles')
    return dict(cases=mix['cases'],after=grade['paired'],before=load(baseline)['paired'],draw=grade['bank']['eval_seed'])


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>BBのCallと3bet</title>
<style>body{margin:auto;max-width:1120px;padding:15px;font:15px/1.55 system-ui;color:#143446}h1{font-size:1.45rem}h2{font-size:1.15rem;margin-bottom:.4em}a{margin-right:1em;color:#116088}select{font:inherit;color:inherit;padding:.25em;margin:3px .8em 3px 0}div{overflow:auto}table{width:100%;border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{padding:5px 7px;text-align:right;border-bottom:1px solid #d2dfe8}th{background:#ebf3f7}th:first-child,td:first-child{text-align:left}small{color:#4c6172}label{white-space:nowrap}.pos{color:#aa441e}.neg{color:#087356}</style>
<a href="./">進捗と公開解</a><a href="study189.html">通常と全共有</a><a id="links"></a>
<h1>BBのCallは、Foldと3betのどちらから増えたか</h1>
<p>単独Openに全員がFoldしてBBに回った場面。通常からHU戦略の全共有に替えた際に、同じ手の中で増えたCallと減った3betを対応させます。逆方向の変化も差し引きます。</p>
<label>木 <select id="game"></select></label><label>学習 <select id="learner"></select></label><label>配り <select id="draw"></select></label><label>固定手 <select id="cohort"><option>第三の学習</option><option>他方の通常学習</option></select></label>
<h2>両方の学習の比較（通常 → 全共有）</h2>
<div><table><thead><tr><th>Openした席</th><th>Call率</th><th>3bet率</th><th>Fold率</th><th>Call増減</th><th>うち3betから</th><th>うちFoldから</th></tr></thead><tbody id="flows"></tbody></table></div>
<small>各率は1,326コンボで平均。増減はパーセントポイント。全体の3bet率の増減には、3betとFoldの間で移った分も含まれます。</small>
<h2>各手のFoldを維持して、Callと3betだけを交換</h2>
<p>通常側では対応した分だけ全共有に近づけ、全共有側ではその逆。その他の判断は元のままです。評価では交換後の到達からHUの手の分類を再計算します。</p>
<div><table><thead><tr><th>元の戦略 / Open席</th><th>BB Call率の変化</th><th>元の価格での利得</th><th>再採点での利得</th><th>分母の最大変化</th></tr></thead><tbody id="local"></tbody></table></div>
<small>正はBBに有利。各場面での方策の価値差（bb）を1,326コンボで平均したもので、場面間で足せません。分母は後続の行動で変わる終端の重みを含みます。</small>
<h2>再採点による全体の変化（bb）</h2>
<div><table><thead><tr><th>元の戦略</th><th>NC/席</th><th>Held/席</th><th>固定絶対差</th><th>席別偏り</th><th>符号付き</th></tr></thead><tbody id="metrics"></tbody></table></div>
<h2>席ごとの逸脱の変化（bb）</h2><div><table><thead id="heads"></thead><tbody id="seats"></tbody></table></div>
<small>いずれも交換後から交換前を引いた差。符号付き以外は負で改善。2つの学習結果を使った原因の検査であり、同じ予算での改善案ではありません。</small>
<script>const db=PAYLOAD,$=k=>document.getElementById(k),names={normal:'通常',together:'全共有'},td=x=>`<td>${x}</td>`,fmt=(x,color=false)=>`<td class="${color&&x?(x<0?'neg':'pos'):''}">${x.toFixed(6)}</td>`,pp=x=>(x*100).toFixed(3)+'pt',pct=x=>(x*100).toFixed(2)+'%';
for(const c in db)$('game').add(new Option(c==='N3'?'3人60bb':'4人120bb Ante',c));
function init(){const t=db[$('game').value];$('learner').replaceChildren(...t.cases.map(v=>new Option(v.seed)));$('draw').replaceChildren(new Option('2組平均'),new Option(t.draw),new Option(t.draw+1));show()}
function show(){const c=$('game').value,i=$('learner').selectedIndex,j=$('draw').selectedIndex,k=$('cohort').selectedIndex,d=db[c],t=d.cases[i],namesAt=['BTN','SB','BB','CO'].slice(0,c==='N3'?3:4),order=c==='N3'?['BTN','SB']:['CO','BTN','SB'],opener=x=>order[x.path.findIndex(y=>y.startsWith('raise-to:'))],avg=f=>j?f(j-1):(f(0)+f(1))/2;
 $('links').href=`study191-${c}-${'ab'[i]}.html`;$('links').innerText=`${t.seed}：交換前後のレンジ`;
 $('flows').innerHTML=t.paths.map(v=>'<tr>'+td(opener(v))+[1,2,0].map(h=>td(pct(v.before[h])+' → '+pct(v.after[h]))).join('')+td(pp(v.after[1]-v.before[1]))+td(pp(v.raise_in-v.raise_out))+td(pp(v.fold_in-v.fold_out))+'</tr>').join('');
 $('heads').innerHTML='<tr><th>元の戦略</th>'+namesAt.map(s=>`<th>${s}</th>`).join('')+'</tr>';
 let rows='',scores='',loc='';
 for(const [idx,m] of Object.keys(names).entries()){
  const a=d.after[m],b=d.before[m],start='<tr>'+td(names[m]),delta=(fn,sign=false)=>fmt(avg(h=>fn(a[2*i+h])-fn(b[2*i+h])),!sign);
  for(const [n,v] of t.paths.entries())loc+='<tr>'+td(names[m]+' / '+opener(v))+td(pp((idx?-1:1)*(v.raise_in-v.raise_out)))+fmt(avg(h=>v.direct[idx][h]))+fmt(avg(h=>a[2*i+h].local[n]))+td((100*Math.max(...(j?[a[2*i+j-1]]:a.slice(2*i,2*i+2)).map(z=>z.mass_change[n]))).toFixed(4)+'%')+'</tr>';
  scores+=start+delta(x=>x.conv)+delta(x=>x.held)+['absolute','bias','signed'].map(name=>delta(x=>(k?x.cross:x)[name],name==='signed')).join('')+'</tr>';
  rows+=start+namesAt.map((_,s)=>delta(x=>x.gains[s])).join('')+'</tr>'
 }
 $('local').innerHTML=loc;$('metrics').innerHTML=scores;$('seats').innerHTML=rows
}
$('game').onchange=init;for(const k of ['learner','draw','cohort'])$(k).onchange=show;init()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=DRAWS)
    a=p.parse_args()
    data={c:panel(a.records,a.out.parent,c) for c in a.cases}
    a.out.write_text(PAGE.replace('PAYLOAD',json.dumps(data,allow_nan=False)),encoding='utf8')
