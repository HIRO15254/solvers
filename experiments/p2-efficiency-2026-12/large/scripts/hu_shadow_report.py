"""Publish observed role differences separately from one-update counterfactuals."""
from argparse import ArgumentParser
import json
from pathlib import Path

from hu_roles import SEATS,DRAWS,checksum,load


def bundle(records,c):
    source=records/f'hu-roles-{c}.json'
    data=load(source)
    grade=load(records/f'rank-end-{c}.json')
    if data['source']!=checksum(records/f'rank-end-{c}.json'):
        raise ValueError('different independent profiles')
    result=dict(roles=data['results'],draw=grade['draw'])
    instrument=records/f'hu-shadow-price-{c}.json'
    if instrument.is_file():
        shadow=load(instrument)
        if shadow['source']!=checksum(source):
            raise ValueError('different training prices')
        for i,r in enumerate(shadow['cases']):
            original=data['results'][2*i]
            if r['seed']!=original['seed'] or any(x['path']!=y['path'] for x,y in zip(r['paths'],original['paths'],strict=True)):
                raise ValueError('mismatched decisions')
        result.update(shadow=shadow['cases'])
    return result


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>HUの更新順とCall価格</title>
<style>body{margin:auto;max-width:1140px;padding:15px;font:15px/1.55 system-ui;color:#183949}h1{font-size:1.45rem}h2{font-size:1.14rem;margin-bottom:.4em}a{margin-right:1em;color:#116088}select{font:inherit;color:inherit;padding:.25em;margin:3px .8em 3px 0}div{overflow:auto}table{width:100%;border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{padding:5px 7px;text-align:right;border-bottom:1px solid #d2dfe8}th{background:#ebf3f7}th:first-child,td:first-child{text-align:left}tr.mark{background:#fff6df}small{color:#4c6172}aside{border-left:4px solid #287a79;padding:7px 12px;background:#eef8f8;margin:1em 0}label{white-space:nowrap}.muted{color:#6b7e88}</style>
<a href="./">進捗と公開解</a><a href="study184.html">同時間・同反復の精度</a><span id="links"></span>
<h1>HUを先に更新した相手と、同じボードで学習すると？</h1>
<p>途中にCallがなく、ここでCallすると2人でフロップに進む全経路。表の手番はCallを選べる側です。IP・OOPはフロップの順番、更新は学習中に2席のどちらを先に処理したかです。</p>
<label>木 <select id="game"><option value="N3">3人60bb・33回</option><option value="N4">4人120bb・24回</option></select></label>
<label>学習 <select id="learner"></select></label><label>集計 <select id="period"><option value="all">最終pass全体</option><option value="recent">直近のみ</option></select></label>
<label>独立評価 <select id="draw"></select></label>
<h2>学習から終了時までの価格差（Call − Fold、bb）</h2>
<div><table><thead><tr><th>手番 ← 相手</th><th>位置</th><th>更新</th><th>学習</th><th>終了・自前</th><th>終了・独立</th><th>独立 − 学習</th></tr></thead><tbody id="observed"></tbody></table></div>
<small>各手の価格を元の1,326コンボで平均。SB Open→BBを黄色で表示。自前は8枚2組平均で継続戦略と配りが独立評価とは異なります。異なる経路の差には相手レンジ・ポット・スタック差などが含まれます。</small>
<aside id="explanation"></aside>
<section id="study" hidden><h2>その反復の相手のHU更新だけを外す検算（bb）</h2>
<div><table><thead><tr><th>手番 ← 相手</th><th>更新前</th><th>更新後</th><th>変化① 同じ配り</th><th>変化② 別の配り</th><th>① − ②</th><th>独立 − 更新前</th></tr></thead><tbody id="effects"></tbody></table></div>
<small>各反復でPF・到達量・本人のHU・回帰履歴を固定。変化＝更新後−更新前。別の配りはどちらのHUの更新にも使いません。先に学習する席にはまだ相手の更新がなく、変化がゼロになるのが検算です。最終列は更新を外しても残る差。各回の測定なので、更新順を変更して解き直した成績ではありません。</small></section>
<p>直近は3人8回、4人6回。固定混合手のRFI評価とは別の診断です。上のレンジは同一反復数での終了戦略で、8人Largeの推奨値ではありません。</p>
<script>const db=PAYLOAD,seats=SEATS,$=k=>document.getElementById(k),mean=a=>(a[0]+a[1])/2,fmt=x=>x.toFixed(5),which=(x,i)=>i?x[i-1]:mean(x);
function init(){const c=$('game').value,d=db[c];$('learner').replaceChildren(...d.roles.map((r,i)=>new Option(`${r.seed} ${i%2?'平均':'現在'}順位`)));$('draw').replaceChildren(new Option('2組平均'),new Option(d.draw),new Option(d.draw+1));$('links').innerHTML=[0,2].map(i=>`<a href="study185-${c}-${i?'b':'a'}.html">${d.roles[i].seed}：終了レンジ</a>`).join('');show()}
function show(){const d=db[$('game').value],i=$('learner').selectedIndex,m=$('period').value,j=$('draw').selectedIndex,selected=d.roles[i],probe=!i||i===2?d.shadow?.[i/2]:null;
 let obs='',extra='';for(const [k,r] of selected.paths.entries()){
  const name=`${seats[r.actor]} ← ${seats[r.other]} ${r.raises===1?'Open':'3bet'}${r.path.includes('check')?'（SBチェック後）':''}`;
  const start=`<tr class="${r.actor===2&&r.other===1&&r.raises===1?'mark':''}"><td>${name}</td>`,cells=a=>a.map(x=>`<td>${fmt(x)}</td>`).join('')+'</tr>',value=which(r.bank,j);
  obs+=start+`<td>${r.ip?'IP':'OOP'}</td><td>${r.later?'後':'先'}</td>`+cells([r[m],mean(r.native),value,value-r[m]]);
  if(probe){const x=probe.paths[k][m];extra+=start+cells([x.before,x.after,x.effect,x.transfer,x.extra,value-x.before])}
 }
 $('observed').innerHTML=obs;$('effects').innerHTML=extra;$('study').hidden=!probe;
 $('explanation').textContent=probe?'下表では同じ局面を再計算し、相手の直前のHU更新が価格をどれだけ動かしたかを測ります。':i%2?'更新を外す検算は現在順位の学習だけが対象です。':'この木の更新前後の比較は未集計です。'
}
$('game').onchange=init;for(const id of ['learner','period','draw'])$(id).onchange=show;init()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    data={c:bundle(a.records,c) for c in DRAWS}
    a.out.write_text(HTML.replace('SEATS',json.dumps(SEATS)).replace('PAYLOAD',json.dumps(data,allow_nan=False)),encoding='utf8')
