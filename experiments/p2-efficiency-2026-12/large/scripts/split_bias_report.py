"""Publish observed baseline shifts and a symmetric accounting of signed-price responses."""
from argparse import ArgumentParser
import json
from pathlib import Path

from ordered_train import load
from screen import checksum


def checked(root):
    doc=load(root/'split-bias.json')
    for c,t in doc.items():
        if len(t['rows'])!=4 or any(checksum(root/k)!=h for k,h in t['sources'].items()):
            raise ValueError('evidence mismatch')
        for r in t['rows']:
            if abs(sum(v['weight'] for v in r['seats'].values())-1)>1e-12:
                raise ValueError('weights do not sum to one')
            for a in [r,*r['seats'].values()]:
                if abs(a['new']-a['old']-a['bank']-a['boards']-a['response'])>1e-12:
                    raise ValueError('not additive')
            for key in ('old','new','bank','boards','response'):
                if abs(r[key]-sum(s['weight']*s[key] for s in r['seats'].values()))>1e-12:
                    raise ValueError('contribution does not reconcile')
        for g in range(2):
            if t['rows'][2*g]['seed']!=t['rows'][2*g+1]['seed']:
                raise ValueError('mixed training pair')
    return doc


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>偏りが反転した理由</title>
<style>body{font:15px/1.56 system-ui;max-width:1040px;padding:18px;margin:auto;color:#17384d}h1{font-size:1.5rem}h2{font-size:1.15rem;margin-bottom:5px}p{margin:9px 0}a{color:#08578a}select{font:inherit;padding:4px;margin-right:12px}div{overflow:auto}table{width:100%;white-space:nowrap;font-variant-numeric:tabular-nums;border-collapse:collapse}th,td{text-align:right;padding:5px 8px;border-bottom:1px solid #dce7ee}th{background:#eef5fa}th:first-child,td:first-child{text-align:left}.good{color:#00633d}.bad{color:#a63716}</style>
<a href="./">進捗とLarge</a>　<a href="study164.html">継続先を替えた追試</a>　<a href="study163.html">実際の追加1回との比較</a>
<h1>偏りの反転は、通常戦略のOpen価格で説明できるか</h1>
<p>通常と二期間補正で同じ混合手を採点。価格はOpen−Fold、正ならOpen優位。すべてbb。固定手の絶対差ではなく、各席で符号を平均してから絶対値を取る「偏り」を調べます。</p>
<label>学習 <select id="trial"><option value="N4a">4人120bb Ante・13143</option><option value="N4b">4人120bb Ante・13153</option><option value="N3a">3人60bb・13103</option><option value="N3b">3人60bb・13113</option></select></label><label>採点 <select id="draw"><option value="-1">2組平均</option><option value="0">組1</option><option value="1">組2</option></select></label><a id="range" target="_blank" rel="noopener">実レンジの比較</a><p id="seeds"></p>
<h2>通常の価格と補正による価格差</h2><div id="signed"></div><p>「元」から「継続先だけ変更」は同じボード。「両方変更」は新しい継続先のままボードを変更。右2列は補正−通常の価格差。途中の条件では補正自体は採点していません。</p>
<h2>各席が偏りの変化に寄与した額</h2><div id="bias"></div><p>元・両方変更の値は各条件での偏りの差（補正−通常）。負なら改善。席別の値は重み込み。差の変化は通常価格の変化と補正の効き方の変化に分けました。各組で計算してから平均します。</p>
<details open><summary>計算時の仮定</summary><p>通常の符号平均が x、補正による価格差が d なら、偏りの差は |x+d|−|x|。x と d のどちらを先に替えるかで寄与が変わるため、両順序の平均を使用。x の変化は「継続先→ボード」の順で分解。逆順の価格は未計測で、右3列は計算上の内訳です。独立した因果効果や追加の試行ではありません。</p></details>
<script>const z=DATA,el=id=>document.getElementById(id),pos=['BTN','SB','BB','CO'],td=(a,c=false,n=6)=>`<td class="${c?(a<0?'good':a>0?'bad':''):''}">${a.toFixed(n)}</td>`,table=(id,h,body)=>el(id).innerHTML='<table><thead><tr>'+h.split('/').map(a=>`<th>${a}</th>`).join('')+'</tr></thead><tbody>'+body+'</tbody></table>';
function paint(){const t=el('trial').value,c=t.slice(0,2),g=t.slice(2),d=+el('draw').value,x=z[c],r=x.rows.filter((_,i)=>Math.floor(i/2)===(g==='a'?0:1)&&(d<0||i%2===d)),seats=Object.keys(r[0].seats),mean=f=>r.reduce((a,b)=>a+f(b),0)/r.length;el('range').href=`study163-${c}-${g}.html`;el('seeds').textContent=`各${x.boards}ボード：`+r.map(v=>`${v.before} → ${v.after}`).join('、');
table('signed','席/手数/重み %/元/継続先だけ変更/両方変更/補正差 元/補正差 両方変更',seats.map(i=>`<tr><td>${pos[i]}</td>`+td(r[0].seats[i].hands,false,0)+td(100*r[0].seats[i].weight,false,2)+['x','m','y','a','b'].map(k=>td(mean(v=>v.seats[i][k]))).join('')+'</tr>').join(''));
table('bias','席/元/両方変更/差の変化/通常：継続先/通常：ボード/補正の効き方',[...seats,'all'].map(i=>{const val=k=>mean(v=>i==='all'?v[k]:v.seats[i].weight*v.seats[i][k]);return `<tr><td>${pos[i]||'合計'}</td>`+[val('old'),val('new'),val('new')-val('old'),val('bank'),val('boards'),val('response')].map(v=>td(v,true)).join('')+'</tr>'}).join(''))}document.addEventListener('change',paint);paint()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    a.output.write_text(PAGE.replace('DATA',json.dumps(checked(a.records),allow_nan=False,separators=(',',':'))),encoding='utf-8')
