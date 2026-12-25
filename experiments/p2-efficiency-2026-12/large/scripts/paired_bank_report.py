"""Show matched PF endpoints priced by two common continuations and their native model."""
from argparse import ArgumentParser
import json
from pathlib import Path
from paired_train import LIMITS,load,checksum


def result(records,public,c):
    ref=records/f'paired-end-{c}.json'
    bank=load(records/f'paired-bank-{c}.json')
    own=load(records/f'paired-native-{c}.json')
    files=[records/f'paired-train-{c}-{g}.json' for g in 'ab']
    if (bank['reference']!=checksum(ref) or load(ref)['training']!=own['training'] or
            own['training']!=[checksum(p) for p in files] or
            any(not (public/f'study186-{c}-{g}-end.html').is_file() for g in 'ab')):
        raise ValueError('unmatched PFs')
    decision=load(records/f'paired-decision-{c}.json')
    if decision['reference']!=checksum(records/f'paired-bank-{c}.json'):
        raise ValueError('different action prices')
    return dict(learners=[load(f)['seed'] for f in files],steps=load(files[0])['steps'],seed=bank['seed'],length=bank['steps'],
                boards=bank['eval_boards'],draw=bank['draw'],native_boards=own['eval_boards'],own_draws=own['draws'],
                decisions=decision['panels'],prices=dict(regular=bank['regular'],separated=bank['separated'],native=own['paired']))


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>別の継続戦略で再評価</title>
<style>body{margin:auto;max-width:1120px;padding:15px;font:15px/1.55 system-ui;color:#143446}h1{font-size:1.45rem}h2{font-size:1.15rem;margin-bottom:.4em}a{margin-right:1em;color:#116088}select{font:inherit;color:inherit;padding:.25em;margin:3px .8em 3px 0}div{overflow:auto}table{width:100%;border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{padding:5px 7px;text-align:right;border-bottom:1px solid #d2dfe8}th{background:#ebf3f7}th:first-child,td:first-child{text-align:left}small{color:#4c6172}label{white-space:nowrap}.pos{color:#aa441e}.neg{color:#087356}.cut{border-top:2px solid #86a5b8}</style>
<a href="./">進捗と公開解</a><a href="study186.html">同時間・同反復</a><span id="links"></span>
<h1>評価側のPostflop戦略を変えても改善するか</h1>
<p>学習が終わった6つのPFを固定。別の学習で作る共通の継続戦略を、同じ配りから全て別の配りに切り替えます。学習中のボードを分ける処理と、評価時の抽選は別です。</p>
<label>木 <select id="game"></select></label><label>PF学習 <select id="learner"></select></label><label>混合手 <select id="cohort"><option value="fixed">第三の学習</option><option value="cross">他方の通常学習</option><option value="regular">共通・同じ配り</option><option value="separated">共通・別配り</option></select></label><label>評価 <select id="draw"><option>2組平均</option><option>組1</option><option>組2</option></select></label><label>表示 <select id="display"><option>通常との差</option><option>実測値</option></select></label>
<p id="protocol"></p>
<h2>PF逸脱と固定混合手のEV差（bb）</h2>
<div><table><thead><tr><th>評価側 / PF側の別配り</th><th>NC/席</th><th>Held/席</th><th>絶対差</th><th>席別偏り</th><th>符号付き</th><th>BB逸脱</th></tr></thead><tbody id="quality"></tbody></table></div>
<small>差は同じ評価側で通常PFを引いた値。符号付き以外は負で改善。固定手を選び直しても逸脱は変わりません。共通の継続戦略から選んだ手はその学習の価格に依存するため感度分析用です。</small>
<h2>Open − Fold（bb）</h2><div><table><thead id="labels"></thead><tbody id="opening"></tbody></table></div>
<small>各席で元のOpen率10〜90%を固定、コンボ数 × Open率 × Fold率で重み付け。正の符号はOpen有利です。</small>
<section id="diagnosis">
<h2>固定手でOpenとFoldを選ぶ損失（両配りを入れ替えて平均）</h2>
<label>集計 <select id="support"></select></label><span id="scope"></span>
<div><table><thead><tr><th>共通評価 / PF側の別配り</th><th>元の重み</th><th>絶対差の増減</th><th>局所損の増減</th><th>初手の寄与</th><th>価格の寄与</th><th>選び直し</th></tr></thead><tbody id="choice"></tbody></table></div>
<small>元の固定集合は変えず、通常と候補でOpen率10〜90%に入るかで分類。一方でOpenかFoldを選び、もう一方で混合との利得差を測ります。表示は常に通常からの差。右の3列の和が局所損の増減です。全戦略の最適応答ではありません。</small>
</section>
<h2>SB Openに対するBB（価格は常に実測値）</h2><div><table><thead><tr><th>評価側 / PF側の別配り</th><th>Call − Fold</th><th>Call − 3bet</th><th>Callが最善の割合</th></tr></thead><tbody id="blind"></tbody></table></div>
<small>各配りで1,326コンボを平均。同率最善を除きます。本人の継続戦略での評価はPFだけの効果ではなく、配りの枚数も異なります。</small>
<script>const db=PAYLOAD,$=k=>document.getElementById(k),groups={regular:'共通・同じ',separated:'共通・別',native:'各戦略自身'},names={shared:'なし',half:'半分',separate:'全部'},td=(x,c=false)=>`<td class="${!c||x===0?'':x>0?'pos':'neg'}">${x.toFixed(6)}</td>`;
for(const c in db)$('game').add(new Option(c==='N3'?'3人60bb':'4人120bb Ante',c));
function init(){const t=db[$('game').value];$('learner').replaceChildren(...t.learners.map(s=>new Option(s)));show()}
function show(){const c=$('game').value,d=db[c],i=$('learner').selectedIndex,k=$('cohort').value,j=$('draw').selectedIndex,diff=!$('display').selectedIndex;
 $('links').innerHTML=`<a href="study186-${c}-${'ab'[i]}-end.html">${d.learners[i]}：終了レンジ</a>`;
 $('protocol').textContent=`PFは${d.steps}回。共通の継続戦略はどちらもseed ${d.seed}・${d.length}回、評価は${d.draw}と${d.draw+1}（各${d.boards}枚）。各戦略自身の評価は${d.own_draws[i]}と${d.own_draws[i]+1}（各${d.native_boards}枚）。`;
 const seatNames=['BTN','SB','BB','CO'],seats=Object.keys(d.prices.regular.shared[2*i].seat);
 $('labels').innerHTML='<tr><th>評価側 / PF側の別配り</th>'+seats.map(s=>`<th>${seatNames[s]} 絶対差</th><th>${seatNames[s]} 符号付き</th>`).join('')+'</tr>';
 const support=$('support'),prev=support.value;
 support.replaceChildren(...Object.entries({all:'固定手全体',retained:'両方で混合',left:'通常だけ混合',entered:'候補だけ混合',outside:'どちらでも混合でない'}).map(([v,n])=>new Option(n,v)),...seats.map(s=>new Option(seatNames[s],s)));
 if([...support.options].some(o=>o.value===prev))support.value=prev;
 $('diagnosis').hidden=!['fixed','cross'].includes(k);
 if(!$('diagnosis').hidden){
  const rows=d.decisions.filter(z=>z.learner==='ab'[i]);
  $('scope').innerText='常に2組平均、通常との差（bb）';
  $('choice').innerHTML=rows.map(z=>{const v=z[k][support.value];return `<tr><td>${groups[z.bank]} / ${names[z.mode]}</td>`+(v?`<td>${(v.mass*100).toFixed(2)}%</td>`+['gap','loss','policy','price','switch'].map(f=>td(v[f],true)).join(''):'<td colspan="6">対象なし</td>')+'</tr>'}).join('')
 }
 let quality='',opening='',blind='';
 for(const [key,label] of Object.entries(groups)){
  if(key==='native'&&!['fixed','cross'].includes(k))continue;
  const p=d.prices[key],at=(m,f)=>j?f(p[m][2*i+j-1]):(f(p[m][2*i])+f(p[m][2*i+1]))/2,fixed=r=>k==='fixed'?r:r[k];
  for(const m in names){const start=`<tr class="${m===(diff?'half':'shared')?'cut':''}"><td>${label} / ${names[m]}</td>`,value=(f,sign=false)=>td(at(m,f)-(diff?at('shared',f):0),diff&&!sign);
   blind+=start+td(at(m,r=>r.bb.call_fold))+td(at(m,r=>r.bb.call_raise))+`<td>${(100*at(m,r=>r.bb.preferred)).toFixed(2)}%</td></tr>`;
   if(diff&&m==='shared')continue;
   quality+=start+value(r=>r.conv)+value(r=>r.held)+value(r=>fixed(r).absolute)+value(r=>fixed(r).bias)+value(r=>fixed(r).signed,true)+value(r=>r.gains[2])+'</tr>';
   opening+=start+seats.map(s=>value(r=>fixed(r).seat[s].absolute)+value(r=>fixed(r).seat[s].signed,true)).join('')+'</tr>';
  }
 }
 $('quality').innerHTML=quality;$('opening').innerHTML=opening;$('blind').innerHTML=blind;
}
$('game').onchange=init;for(const k of ['learner','draw','display','cohort','support'])$(k).onchange=show;init()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=LIMITS)
    a=p.parse_args()
    data={c:result(a.records,a.out.parent,c) for c in a.cases}
    a.out.write_text(PAGE.replace('PAYLOAD',json.dumps(data,allow_nan=False)),encoding='utf8')
