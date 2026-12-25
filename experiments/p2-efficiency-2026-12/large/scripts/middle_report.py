"""Report middle-call intervention, equal-action control, and full repricing."""
from argparse import ArgumentParser
from pathlib import Path
import json

from middle_call import DRAWS,load,checksum


def bundle(records,c,tag):
    base=records/f'menu-grade-{c}.json'
    ref=load(records/f'{tag}-grade-{c}.json')
    files=[records/f'{tag}-call-{c}-{g}.json' for g in 'ab']
    if ref['source']!=checksum(base) or ref['profiles']!=[checksum(f) for f in files]:
        raise ValueError('mismatched inputs')
    return dict(variants=list(map(load,files)),control=load(base)['paired']['all'],draw=DRAWS[c],**ref['paired'])


def render(records,exchange):
    tag='exchange' if exchange else 'middle'
    obj={c:bundle(records,c,tag) for c in DRAWS}
    if exchange:
        title='BBのCall総量を変えずに手だけを交換'
        intro='単独OpenへのBBの初回応答で、Foldと3betに割れた手に、ほかの手からCallを移します。Callを減らした手をFoldと3betに戻す比率だけ、各手の元の比率と全手共通の比率で比較。両方式で各手のCall率と移動量は同一です。'
    else:
        title='BBのCallを増やすと誰の逸脱が変わるか'
        intro='Openに他の参加者がいないBBの最初の判断だけを変更。同じ手の戦略から2回選んでFoldと3betに割れる分をCallに移します。対照は手の選び方だけ変え、同じコンボ数をそれぞれの行動から一律の割合で移します。'
    return '''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>HEADING</title>
<style>body{margin:auto;max-width:1100px;padding:14px;font:15px/1.6 system-ui;color:#183949}h1{font-size:1.45rem}h2{font-size:1.16rem}a{margin-right:1em;color:#116088}select{font:inherit;color:inherit;padding:.25em;margin-right:.8em}div{overflow:auto}table{width:100%;border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{padding:5px 8px;text-align:right;border-bottom:1px solid #d2dfe8}th{background:#ebf3f7}th:first-child,td:first-child{text-align:left}.pos{color:#a04219}.neg{color:#086546}small{color:#4c6172}</style>
<a href="./">進捗と公開解</a><a href="study181.html">元の比較・BB寄与の再採点</a><span id="links"></span>
<h1>HEADING</h1>
<p>INTRO</p>
<label>木 <select id="game"><option value="N3">3人60bb</option><option value="N4">4人120bb Ante</option></select></label>
<label>混合手 <select id="cohort"><option value="fixed">第三の学習で固定</option><option value="cross">もう一方の学習で固定</option></select></label>
<label>配り <select id="draw"></select></label><label>表示 <select id="format"><option value="delta">通常との差</option><option value="raw">実測値</option></select></label>
<h2>逸脱と固定混合手のOpen−Fold（bb）</h2>
<div><table><thead><tr><th>学習・変更</th><th>NC/席</th><th>Held/席</th><th>固定絶対差</th><th>席別偏り</th><th>符号付き</th></tr></thead><tbody id="metrics"></tbody></table></div>
<small>差は負が改善。符号付きはOpenが有利な側を正とし、大小だけで良否を決めません。NCはNashConv、Heldは配りの半分で選んだ応答を残りで評価した逸脱です。</small>
<h2>本人と他席の逸脱（bb）</h2>
<div><table><thead id="head"></thead><tbody id="gains"></tbody></table></div>
<h2>BBのCall率（両方式共通）</h2>
<div><table><thead><tr><th>学習・Open席</th><th>元のCall</th><th>変更後</th><th>FLOWコンボ</th></tr></thead><tbody id="calls"></tbody></table></div>
<small>全1,326コンボでの比率。相手のカード除去による重みは含みません。リンク先の戦略画面では、該当席がOpenし、BBの手前までFoldした局面で差が見られます。</small>
<h2>BB本人の逸脱の変化を分解（常に通常との差、bb）</h2>
<div><table><thead><tr><th>学習・変更</th><th>元の価格での利得</th><th>価格の再計算分</th><th>本人価値の差</th><th>最適応答価値の差</th><th>逸脱の差</th></tr></thead><tbody id="bb"></tbody></table></div>
<p>逸脱の差＝最適応答価値の差−本人価値の差。HUの戦略表を固定しても、レンジに応じて参照する行が変わり得ます。3人の本人価値だけを元の価格と再計算分に分解。4人は分解せず再採点の結果のみです。</p>
<script>const db=PAYLOAD,$=id=>document.getElementById(id),seat=['BTN','SB','BB','CO'],names={control:'通常',middle:'同じ手で分割',flat:'一律移動'},avg=a=>a.reduce((x,y)=>x+y,0)/a.length,fmt=x=>x.toFixed(6),cells=(a,n=0)=>a.map((x,i)=>`<td class="${i>=n||x===0?'':x>0?'pos':'neg'}">${x==null?'未分解':fmt(x)}</td>`).join('');
const exchange=EXCHANGE;
if(exchange)Object.assign(names,{middle:'各手の比率',flat:'共通比率'});
function init(){const c=$('game').value,d=db[c];$('draw').replaceChildren(new Option('2組平均','0'),new Option(d.draw,d.draw),new Option(d.draw+1,d.draw+1));$('links').innerHTML=d.variants.map((v,i)=>`<a href="study${exchange?183:182}-${c}-${'ab'[i]}.html">${v.seed}：比較レンジ</a>`).join('');$('calls').innerHTML=d.variants.map(v=>v.paths.map(p=>{const order=c==='N3'?['BTN','SB']:['CO','BTN','SB'],op=order[p.path.findIndex(a=>a!=='fold')];return `<tr><td>${v.seed} ${op}</td><td>${(p.before[1]/13.26).toFixed(2)}%</td><td>${(p.after[1]/13.26).toFixed(2)}%</td><td>${(exchange?p.replaced:p.after[1]-p.before[1]).toFixed(3)}</td></tr>`}).join('')).join('');show()}
function show(){const d=db[$('game').value],draw=+$('draw').value,raw=$('format').value==='raw',keys=Object.keys(d.control[0].gains),selected=r=>$('cohort').value==='fixed'?r:r.cross;let main='',gains='',bb='';$('head').innerHTML='<tr><th>学習・変更</th>'+keys.map(k=>`<th>${seat[k]}</th>`).join('')+'</tr>';
for(const [i,v] of d.variants.entries()){const value=(m,fn)=>avg(d[m].filter(r=>r.learner===i&&(!draw||draw===r.draw)).map(fn));for(const m of Object.keys(names)){if(!raw&&m==='control')continue;const val=fn=>value(m,fn)-(raw?0:value('control',fn)),label=`<tr><td>${v.seed} ${names[m]}</td>`;
main+=label+cells(['conv','held','absolute','bias','signed'].map((k,j)=>val(r=>(j<2?r:selected(r))[k])),raw?0:4)+'</tr>';gains+=label+cells(keys.map(k=>val(r=>r.gains[k])),raw?0:keys.length)+'</tr>';
if(m!=='control'){const f=k=>value(m,r=>r[k]),detail=$('game').value==='N3'?[f('fixed'),f('reprice')]:[null,null];bb+=label+cells([...detail,f('value_change'),f('best_change'),f('best_change')-f('value_change')])+'</tr>'}}}
$('metrics').innerHTML=main;$('gains').innerHTML=gains;$('bb').innerHTML=bb}
$('game').onchange=init;for(const k of ['draw','format','cohort'])$(k).onchange=show;init()</script></html>'''.replace('HEADING',title).replace('INTRO',intro).replace('FLOW','交換' if exchange else '増加').replace('EXCHANGE',json.dumps(exchange)).replace('PAYLOAD',json.dumps(obj,allow_nan=False))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('--exchange',action='store_true')
    a=p.parse_args()
    a.out.write_text(render(a.records,a.exchange),encoding='utf8')
