"""Where fixed PF prices change when replacing one continuation at a time."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from menu_components import SEEDS,FIELDS,MODES,load,checksum


def data(records,c):
    receipt=load(records/f'menu-components-{c}.json')
    src=records/f'menu-hands-{c}.json'
    refs=[records/f'{k}-{c}.json' for k in ('split-rebank','menu-transfer')]
    if receipt['source']!=checksum(src) or load(src)['sources']!=list(map(checksum,refs)):
        raise ValueError('mismatched price sources')
    single,multi=map(load,refs)
    names=[load(records/f'split-native-{c}-{g}.json')['seed'] for g in 'ab']
    result={}
    for m in MODES:
        samples=[s for s in receipt['samples'] if s['mode']==m]
        groups=[single['paired'][m],receipt['panel'][m],multi['paired'][m]]
        for rows in groups:
            if any((r['learner'],r['draw'])!=(s['learner'],s['draw']) for r,s in zip(rows,samples,strict=True)):
                raise ValueError('draw mismatch')
        result[m]=dict(samples=samples,averages=[[mean(r[f] for r in rows) for f in FIELDS] for rows in groups],
                       btn=[mean(r['seat']['0']['signed'] for r in rows[:2]) for rows in groups],
                       bias=[mean(r['bias'] for r in rows[:2]) for rows in groups])
    result.update(learners=names,checks=receipt['checks'])
    return result


def render(records):
    payload={c:data(records,c) for c in SEEDS}
    return '''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>HUと3人表の影響を分離</title>
<style>body{font:15px/1.55 system-ui;color:#173649;padding:16px;margin:auto;max-width:1070px}a{color:#15668a;margin-right:1em}h1{font-size:1.5rem}h2{font-size:1.16rem}div{overflow:auto}table{border-collapse:collapse;white-space:nowrap;width:100%;font-variant-numeric:tabular-nums}td,th{text-align:right;padding:5px 8px;border-bottom:1px solid #d4dfea}td:first-child,th:first-child{text-align:left}th{background:#ebf3f7}select{padding:4px;font:inherit;margin-right:1em}#box{max-height:385px}#box th{position:sticky;top:0}.change{color:#9b431a;font-weight:bold}small{color:#496474}</style>
<a href="./">進捗と公開解</a><a href="study178.html">元の比較</a><span id="links"></span>
<h1>混合手のEVはどの継続先で動いたか</h1>
<label>条件 <select id="game"><option value="N4">4人120bb</option><option value="N3">3人60bb</option></select></label>
<label>戦略 <select id="pf"><option value="control">通常</option><option value="first">二期間補正</option></select></label>
<p>同じPFを3通りで採点。①単一ベット側 → ②3人用の継続価値だけ複数サイズ側に交換 → ③HU戦略と分類も交換。HUは2人でFlopに進む局面です。金額はbb。</p>
<div><table><thead><tr><th>固定混合手</th><th>手数</th><th>3人表の変化幅</th><th>HUの変化幅</th><th>全体の変化幅</th><th>反転：3人表</th><th>反転：HU</th></tr></thead><tbody id="explain"></tbody></table></div>
<small>各手のOpen−Foldで絶対変化を加重平均。相殺があるため幅は加算不可。①と③で符号が異なる手を、この交換順で反転した段階別に全固定手の重み比で表示。</small>
<h2>同じ補正が偏りを強める場合と弱める場合</h2>
<p id="picked"></p>
<div><table><thead><tr><th>採点側</th><th>BTNの通常</th><th>BTNの補正後</th><th>BTNの価格変化</th><th>全席の偏り変化</th></tr></thead><tbody id="focus"></tbody></table></div>
<h2>各継続先の評価（2学習×2配り）</h2>
<div><table><thead><tr><th>採点側</th><th>NC/席</th><th>Held/席</th><th>固定絶対差</th><th>席別偏り</th><th>Open−Fold</th></tr></thead><tbody id="averages"></tbody></table></div>
<h2>手ごとのOpen−Fold</h2>
<label>学習・配り <select id="sample"></select></label><label>席 <select id="seat"></select></label><label>順序 <select id="sort"><option value="table">3人表の影響</option><option value="hu">HUの影響</option><option value="flip">優劣の反転</option></select></label>
<div id="box"><table><thead><tr><th>席・手</th><th>① 単一</th><th>② 表だけ交換</th><th>③ 複数</th><th>②−① 3人表</th><th>③−② HU</th><th>逆順の中間値</th></tr></thead><tbody id="hand"></tbody></table></div>
<p id="checks"></p><small>逆順は通常の学習1本でHUだけ先に交換した実測。ほかは未計測。NCはNashConv、Heldは標本を分けた逸脱推定。固定手と重みは前の比較と同一。単一と複数の違いには継続先の学習状況も含まれます。8人の精度や各サイズ固有の効果は測っていません。</small>
<script>const data=PAYLOAD,$=id=>document.getElementById(id),labels=['① 単一','② 3人表のみ交換','③ HUも交換'],seats=['BTN','SB','BB','CO'];
const fmt=x=>x==null?'未計測':x.toFixed(6),cells=xs=>xs.map(x=>`<td>${fmt(x)}</td>`).join(''),pct=x=>(100*x).toFixed(2)+'%',avg=xs=>xs.reduce((a,b)=>a+b,0)/xs.length;
function init(){const c=$('game').value,d=data[c],m=d[$('pf').value],ss=m.samples,ids=Object.keys(ss[0].seats);
$('links').innerHTML=d.learners.map((x,j)=>`<a href="study163-${c}-${'ab'[j]}.html">PF ${x}</a>`).join('');
$('explain').innerHTML=['all',...ids].map(k=>{const rows=ss.map(s=>k==='all'?s.overall:s.seats[k]),f=t=>avg(rows.map(r=>r[t]));return `<tr><td>${k==='all'?'全席':seats[k]}</td><td>${f('count')}</td>${cells(['table','hu','total'].map(f))}<td>${pct(f('table_flip'))}</td><td>${pct(f('hu_flip'))}</td></tr>`}).join('');
$('picked').innerText=`学習 ${d.learners[0]}、2配り平均。BTNの符号付き価格と、全対象席をまとめた偏り（席別平均の絶対値を加重）の差を表示。`;
$('focus').innerHTML=labels.map((x,j)=>{const p=d.control.btn[j],q=d.first.btn[j];return `<tr><td>${x}</td>${cells([p,q,q-p,d.first.bias[j]-d.control.bias[j]])}</tr>`}).join('');
$('averages').innerHTML=labels.map((x,j)=>`<tr><td>${x}</td>${cells(m.averages[j])}</tr>`).join('');
$('sample').replaceChildren(...ss.map((s,j)=>new Option(`${d.learners[s.learner]} / ${s.draw}`,j)));
$('seat').replaceChildren(new Option('全席','all'),...ids.map(k=>new Option(seats[k],k)));
$('checks').innerText=`逆順でも3人表の影響を${d.checks.matched}件照合。最大差${d.checks.reverse.toExponential(2)}bbで保存時の丸め範囲内。`;show()}
function show(){const ss=data[$('game').value][$('pf').value].samples,rows=ss[$('sample').value].hands.filter(r=>$('seat').value==='all'||r.seat===+$('seat').value),sort=$('sort').value;
const key=({values:[a,x,b]})=>sort==='table'?Math.abs(x-a):sort==='hu'?Math.abs(b-x):Number(a*b<0);
rows.sort((x,y)=>key(y)-key(x));$('hand').innerHTML=rows.map(r=>{const [a,x,b]=r.values;return `<tr><td class="${a*b<0?'change':''}">${seats[r.seat]} ${r.hand}${a*b<0?' 反転':''}</td>${cells([a,x,b,x-a,b-x,r.reverse])}</tr>`}).join('');$('box').scrollTop=0}
for(const i of ['game','pf'])$(i).onchange=init;for(const i of ['seat','sample','sort'])$(i).onchange=show;init()</script></html>'''.replace('PAYLOAD',json.dumps(payload,allow_nan=False,ensure_ascii=False))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(render(a.records),encoding='utf8')
