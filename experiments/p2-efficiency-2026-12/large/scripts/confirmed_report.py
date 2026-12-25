"""Display early-support reversal comparisons without selecting on evaluation results."""
from argparse import ArgumentParser
import json
from pathlib import Path

from confirmed_scores import aggregate


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>初手の反転</title>
<style>body{max-width:1100px;margin:auto;padding:14px;color:#14384b;font:15px/1.5 system-ui}a{color:#005984}h1{font-size:1.48rem}h2{font-size:1.14rem}label{display:inline-block;margin:4px 12px 5px 0}select{font:inherit;padding:3px}p{margin:6px 0}table{border-collapse:collapse;width:100%;white-space:nowrap;font-variant-numeric:tabular-nums}td,th{text-align:right;border-bottom:1px solid #d3e2e8;padding:4px 6px}td:first-child,th:first-child{text-align:left}th{background:#e9f4f9}div{overflow:auto}section{border-top:1px solid #b0c7d2;margin-top:14px}summary{cursor:pointer}.up{color:#953111}.down{color:#065342}.hands{max-height:330px}thead{position:sticky;top:0}</style>
<a href="./">進捗とLarge</a>　<a href="study114.html">6人の初手の学習履歴</a>
<h1>最終戦略と直近の利得差が逆向きなら初手を戻す</h1>
<p>比較元は相殺＋配分の併用。最後の割引後の後悔で正が1つの初手だけが対象です。末尾1/4の後悔差が反対側で、第一passも併用よりその行動が多いとき、4回相当の重みで第一pass側に寄せました。Open方向もFold方向も同じです。独立評価の値は使いません。</p>
<label>学習 <select id="l"><option value="-1">平均</option><option value="0">1</option><option value="1">2</option></select></label>
<label>採点 <select id="d"><option value="-1">平均</option><option value="0">組1</option><option value="1">組2</option></select></label>
<label>6人の採点式 <select id="m"><option value="current">現行条件</option><option value="anchor">既知平均1点</option><option value="unit">傾き1</option><option value="lab">旧研究版</option></select></label>
<p>6人学習1は仮説を立てた条件です。学習2には未使用の2組を使用。単位bb。低下は緑、上昇は赤（符号を除く）。NashConvとHeldは1人あたり。初手の固定手・重みは通常の平均を使用。右2列はもう一方の学習で固定。</p><main></main>
<script>const list=DATA,v=k=>document.getElementById(k).value,avg=a=>a.reduce((y,z)=>y+z,0)/a.length,seat=['BTN','SB','BB','UTG','HJ','CO'],titles={G:'6人150bb',B:'3人100bb',I:'3人80bb Ante',D:'3人40bb',A:'4人150bb'},cell=(v,b=v)=>`<td class="${v<b?'down':v>b?'up':''}">${v.toFixed(6)}</td>`,pct=x=>(x*100).toFixed(3)+'%',table=(h,b)=>'<table><thead><tr>'+h.split('/').map(t=>`<th>${t}</th>`).join('')+'</tr></thead><tbody>'+b+'</tbody></table>';
function show(){const ls=[0,1].filter(j=>+v('l')<0||j===+v('l')),ds=[0,1].filter(j=>+v('d')<0||j===+v('d'));let html='';for(const x of list){const z=x.sets[x.case==='G'?v('m'):'main'],rows=m=>ls.flatMap(i=>ds.map(j=>z[m][2*i+j])),value=(m,f)=>avg(rows(m).map(t=>t[f])),labels=ls.map(i=>`${x.training[i].seed}（${ds.map(j=>(i&&x.case==='G'?71510:x.seed)+j).join('/')}）`).join('、');html+=`<section><h2>${titles[x.case]}　<a target="_blank" rel="noopener" href="confirmed-${x.case}.html">実レンジと差分</a></h2><p>学習（採点）${labels}。継続先${x.bank}、各${x.boards}ボード。</p><div>`;let body='';for(const [m,title]of Object.entries({both:'併用',confirmed:'反転'}))body+=`<tr><td>${title}</td>`+['conv','held','absolute','signed','bias','other_abs','other_bias'].map(k=>cell(value(m,k),k==='signed'?undefined:value('both',k))).join('')+'</tr>';html+=table('方式/NashConv/Held/絶対差/符号/偏り/別の絶対差/別の偏り',body)+'</div>';
let by='',hands=[];for(let i=0;i<z.both[0].gains.length;i++){const a=m=>avg(rows(m).map(t=>t.gains[i])),pick=ls.map(j=>x.training[j].seats[i]);by+=`<tr><td>${seat[i]}</td>`+cell(a('both'))+cell(a('confirmed'),a('both'))+cell(a('confirmed')-a('both'),0)+`<td>${pick.map(t=>t?t.changes.length:'―').join(' / ')}</td><td>${pick.map(t=>t?(t.up-t.down).toFixed(3):'―').join(' / ')}</td></tr>`;ls.forEach(j=>{const t=x.training[j];for(const h of t.seats[i]?.changes||[])hands.push({shift:Math.abs(h.new-h.old),html:`<tr><td>${t.seed}</td><td>${seat[i]}</td><td>${h.hand}</td><td>${pct(h.initial)}</td><td>${pct(h.old)}</td><td>${pct(h.new)}</td><td>${h.late>0?'Open':'Fold'}</td></tr>`})})}
html+='<details><summary>席別の逸脱・Open量の差・手ごとの変更</summary><div>'+table('席/併用/反転/差/変更クラス/増減コンボ',by)+'</div><div class="hands">'+table('学習/席/手/第一pass/併用/反転/直近',hands.sort((a,b)=>b.shift-a.shift).map(q=>q.html).join(''))+'</div></details></section>'}document.querySelector('main').innerHTML=html}document.addEventListener('change',show);show()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    args.out.write_text(HTML.replace('DATA',json.dumps(aggregate(args.records),separators=(',',':'),allow_nan=False)),encoding='utf-8')
