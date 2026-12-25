"""Interactive report of matched final-pass deadlines and local BB opportunity."""
from argparse import ArgumentParser
import json
from pathlib import Path

from rank_grade import load,checksum,MODES,DRAWS


def bundle(records,c):
    src=records/f'rank-grade-{c}.json'
    grade=load(src)
    bb=load(records/f'rank-response-{c}.json')
    if checksum(src)!=bb['source']:
        raise ValueError('wrong BB prices')
    files=[records/f'rank-train-{c}-{g}-{m}.json' for g in 'ab' for m in MODES]
    if [checksum(f) for f in files]!=grade['training']:
        raise ValueError('different timed training')
    result=dict(training=list(map(load,files)),quality=grade['paired'],bb=bb['paired'],draw=grade['draw'])
    if (records/f'rank-signal-{c}.json').is_file():
        endpoint=records/f'rank-end-{c}.json'
        signal=load(records/f'rank-signal-{c}.json')
        end=load(endpoint)
        if signal['source']!=checksum(endpoint) or end['training']!=grade['training'] or end['draw']!=grade['draw']:
            raise ValueError('different endpoint study')
        result.update(endpoint=end['paired'],own=end['native'],signal=signal['data'])
    return result


def render(records,cases):
    obj={c:bundle(records,c) for c in cases}
    return '''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>HUの順位を数えるレンジ</title>
<style>body{margin:auto;max-width:1100px;padding:14px;font:15px/1.55 system-ui;color:#183949}h1{font-size:1.42rem}h2{font-size:1.13rem}a{margin-right:1em;color:#116088}select{font:inherit;color:inherit;padding:.25em;margin-right:.8em}div{overflow:auto}table{width:100%;border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{padding:5px 8px;text-align:right;border-bottom:1px solid #d2dfe8}th{background:#ebf3f7}th:first-child,td:first-child{text-align:left}.pos{color:#a04219}.neg{color:#086546}small{color:#4c6172}</style>
<a href="./">進捗と公開解</a><a href="study181.html">HUサイズの比較</a><span id="links"></span>
<h1>HUの順位を数えるレンジを現在から平均にすると？</h1>
<p>PFとHUのサイズは変えず、学習時に手の強さを分類するためのレンジだけ変更。独立した同一の継続戦略で、指定秒数に間に合った最後のPFを比較します。</p>
<label>木 <select id="game"></select></label><label>混合手 <select id="cohort"><option>別の学習で固定</option><option>他方の通常学習で固定</option></select></label><label>配り <select id="draw"></select></label><label>表示 <select id="format"><option>平均 − 現在</option><option>各方式の値</option></select></label>
<h2>独立評価（bb）</h2>
<div><table><thead><tr><th>学習・順位</th><th>NC/席</th><th>Held/席</th><th>固定絶対差</th><th>席別偏り</th><th>符号付き</th><th>BB逸脱</th></tr></thead><tbody id="metrics"></tbody></table></div>
<small>差は負が改善。符号付きだけは正がOpen有利、負がFold有利。席別偏りは各席の符号付き平均を絶対値にしてから合算。NCはNashConv、Heldは配りの半分で応答を選び反対側で採点した逸脱。</small>
<h2 id="title"></h2><div><table><thead><tr><th>学習・順位</th><th>第一pass 秒</th><th>採用反復</th><th>採用秒</th><th>次回の秒</th><th>第一pass Call</th><th>採用時 Call</th></tr></thead><tbody id="time"></tbody></table></div>
<small>第一passの秒数は別枠。最終passを時間枠の後も続けて境界を検算。Call率はSB単独Openに対するBB、カード除去前の1,326コンボで集計。</small>
<h2>SBのOpenを受けたBBが初回だけ選び直せたら（局所価格・bb）</h2>
<div><table><thead><tr><th>学習・順位</th><th>選び直すCall率</th><th>Foldの手</th><th>Callの手</th><th>3betの手</th><th>計</th></tr></thead><tbody id="local"></tbody></table></div>
<small>もう一組の配りで最高EVを選び、表示中の配りで採点。列は選択先ごとの元の混合に対する利得。1,326コンボで平均し、手番への到達率は掛けません。後続の判断と手の分類を固定した診断で、実際に変更したときの利益や推奨Call率ではありません。</small>
<section id="extra" hidden>
<h2 id="endpointTitle"></h2>
<div><table><thead><tr><th>学習・順位</th><th>最終pass 秒</th><th>表更新数 枠内→終了</th><th>独立 NC/席</th><th>独立 Held/席</th><th>独立 絶対差</th><th>独立 偏り</th><th>自前 NC/席</th><th>自前 Held/席</th></tr></thead><tbody id="endquality"></tbody></table></div>
<small>ここからは時間枠を越えて同じ反復数まで学習した実測値。両組平均、混合手の選択のみ連動。自前は各自が学習した継続先で8枚ずつ。独立評価とは配りも異なるため継続先だけの差ではありません。</small>
<h2>SB OpenへのBBのCall − Fold（bb）</h2>
<div><table><thead><tr><th>学習・順位</th><th>学習全体</th><th id="recent"></th><th>終了時・自前</th><th>終了時・独立</th><th>実際のCall率</th></tr></thead><tbody id="signal"></tbody></table></div>
<small>1,326コンボ平均。各セルの括弧はCallがFold・3betをともに上回るコンボの割合。学習時はその時々の相手と継続戦略、終了時は各手の2組の平均価格を使用。Call − Foldの正負だけでは3betとの優劣は決まりません。</small>
</section>
<h2>参考：以前の同一反復でのBBのCall率</h2>
<div><table><thead><tr><th>学習・HUサイズ</th><th>第一pass</th><th id="cut"></th><th id="end"></th></tr></thead><tbody id="history"></tbody></table></div>
<small>ここだけが以前の長い学習の値。いずれも現在レンジで分類。第一passと最終passは別の学習で、途中の値をそのまま引き継ぐものではありません。</small>
<script>const db=PAYLOAD,$=k=>document.getElementById(k),pct=x=>(x*100).toFixed(2)+'%',cell=x=>`<td>${x}</td>`,tr=a=>`<tr>${a.map(cell).join('')}</tr>`,fmt=x=>x.toFixed(6),name=t=>`${t.seed} ${t.mode==='average'?'平均':'現在'}`;
for(const c in db)$('game').add(new Option(c==='N3'?'3人60bb':'4人120bb Ante',c));
function init(){const c=$('game').value,d=db[c],t=d.training;$('links').innerHTML=[0,2].map(j=>`<a href="study184-${c}-${j?'b':'a'}.html">${t[j].seed}：実レンジ</a>`).join('');$('draw').replaceChildren(new Option('2組平均'),new Option(d.draw),new Option(d.draw+1));$('title').innerText=`最終pass ${t[0].limit}秒の境界とBB応答`;$('time').innerHTML=t.map(v=>tr([name(v),v.prefix.toFixed(3),v.step,v.seconds.toFixed(3),v.over.toFixed(3),pct(v.bb[0][1]),pct(v.bb[1][1])])).join('');$('cut').innerText=(c==='N3'?27:19)+'回';$('end').innerText=(c==='N3'?81:57)+'回';$('history').innerHTML=t.filter(v=>v.mode==='current').map(v=>['single','multi'].map(k=>tr([v.seed+(k==='single'?' 単一':' 複数'),...v.history[k].map(p=>pct(p[1]))])).join('')).join('');show()}
function endpoint(d,other){
 $('extra').hidden=!d.endpoint;
 if(!d.endpoint)return;
 $('endpointTitle').innerText=`同じ${d.training[0].steps}反復で比較（各方式の値・bb）`;
 $('recent').innerText=`直近${d.signal[0].window}反復`;
 $('endquality').innerHTML=d.training.map((t,i)=>{
  const p=d.endpoint[t.mode],j=i-i%2,o=d.own[i],avg=fn=>fmt((fn(p[j])+fn(p[j+1]))/2);
  return tr([name(t),t.training.toFixed(3),`${o.timed.length} → ${o.end.length}`,avg(r=>r.conv),avg(r=>r.held),...['absolute','bias'].map(k=>avg(r=>(other?r.cross:r)[k])),...['conv','held'].map(k=>fmt((o.rows[0][k]+o.rows[1][k])/2))])
 }).join('');
 $('signal').innerHTML=d.training.map((t,i)=>{
  const x=d.signal[i];
  return tr([name(t),...[x.all,x.recent,x.native.pooled,x.bank.pooled].map(r=>`${r.call_fold.toFixed(3)} (${pct(r.preferred)})`),pct(t.bb[2][1])])
 }).join('')
}
function show(){
 const d=db[$('game').value],raw=$('format').selectedIndex,other=$('cohort').selectedIndex,draw=$('draw').selectedIndex;
 let local='',metrics='';
 for(const [i,v] of d.training.entries()){
  const j=i-i%2,avg=(a,fn)=>draw?fn(a[j+draw-1]):(fn(a[j])+fn(a[j+1]))/2,q=(m,fn)=>avg(d.quality[m],fn),b=fn=>avg(d.bb[v.mode],fn);
  local+=tr([name(v),pct(b(r=>r.target[1])),...[0,1,2].map(k=>fmt(b(r=>r.gains[k]))),fmt(b(r=>r.total))]);
  if(!raw&&i%2===0)continue;
  const val=fn=>q(v.mode,fn)-(raw?0:q('current',fn));
  const a=[val(r=>r.conv),val(r=>r.held),...['absolute','bias','signed'].map(k=>val(r=>(other?r.cross:r)[k])),val(r=>r.gains[2])];
  metrics+='<tr>'+cell(raw?name(v):v.seed+' 差')+a.map((x,k)=>`<td class="${raw||k===4||!x?'':x>0?'pos':'neg'}">${fmt(x)}</td>`).join('')+'</tr>'
 }
 $('metrics').innerHTML=metrics;$('local').innerHTML=local;endpoint(d,other)
}
$('game').onchange=init;for(const k of ['draw','format','cohort'])$(k).onchange=show;init()</script></html>'''.replace('PAYLOAD',json.dumps(obj,allow_nan=False))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=DRAWS)
    a=p.parse_args()
    a.out.write_text(render(a.records,a.cases),encoding='utf8')
