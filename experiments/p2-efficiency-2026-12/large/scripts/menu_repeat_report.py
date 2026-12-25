"""Display two-draw fixed-hand contrasts and their limitations."""
from argparse import ArgumentParser
import json
from pathlib import Path

from menu_repeat import SEEDS,CONTRASTS,pairs,analyze,load


def data(records,c):
    d=load(records/f'menu-repeat-{c}.json')
    if d!=analyze(records,c):
        raise ValueError('stale repeat report')
    d.update(learners=[load(records/f'split-native-{c}-{k}.json')['seed'] for k in 'ab'],
             rows=list(pairs(records,c)),draw=SEEDS[c][1])
    return d


def render(records):
    obj={c:data(records,c) for c in SEEDS}
    return '''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>OpenとFoldの反転の再現性</title>
<style>body{margin:auto;max-width:1080px;font:15px/1.6 system-ui;color:#14374a;padding:15px}h1{font-size:1.5rem}h2{font-size:1.15rem}select,a{margin-right:1em;color:#126080}select{padding:.25em;font:inherit}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;white-space:nowrap}td,th{border-bottom:1px solid #d2dee6;padding:.35em .55em;text-align:right}td:first-child,th:first-child{text-align:left}th{background:#edf4f7;position:sticky;top:0}div{overflow:auto}#list{max-height:390px}b{color:#984822}</style>
<a href="./">進捗と公開解</a><a href="study179.html">継続先の分解</a><span id="links"></span>
<h1>別のボードでも同じ手でOpenとFoldが逆転するか</h1>
<label>条件 <select id="game"><option value="N3">3人60bb</option><option value="N4">4人120bb</option></select></label>
<select id="mode" aria-label="変更点"><option value="hu">通常PF：HUだけ交換</option><option value="all">通常PF：HUと3人表を交換</option><option value="first_hu">補正PF：HUだけ交換</option><option value="first_all">補正PF：HUと3人表を交換</option><option value="pf_single">単一サイズ：PFだけ補正</option><option value="pf_multi">複数サイズ：PFだけ補正</option></select><select id="learner" aria-label="学習"></select>
<p id="desc"></p>
<div><table><thead><tr><th>固定手</th><th>平均変化幅</th><th>増減が一致</th><th>1組で反転</th><th>両組で同方向に反転</th><th>反転の再現率</th></tr></thead><tbody id="flips"></tbody></table></div>
<p>増減はOpen−Foldが上がったか下がったか。反転はOpenとFoldの優劣自体が逆になること。再現率は、どちらか1組で見つけた反転がもう1組でも同方向で起きる割合。2組の役割を入れ替えて集計。手ごとに合算した重みで比較。</p>
<h2>変化幅のどれだけが配りによる振れか</h2>
<div><table><thead><tr><th>席</th><th>平均二乗差</th><th>2組の差の積</th><th>配りによる分散</th><th>別々に配る場合の推定分散</th><th>共通配りの分散比</th></tr></thead><tbody id="noise"></tbody></table></div>
<small>単位bb²。2組の価格変化をd₁・d₂として、平均二乗差＝d₁d₂＋(d₁−d₂)²/2。後者が分散の推定。別々に配る場合は変更前後の分散推定を合算。2組だけなので、積が負になることもあります。真の均衡との差ではありません。</small>
<h2>手別のOpen−Fold（bb）</h2>
<label>席 <select id="seat"></select></label><label>抽出 <select id="filter"><option value="all">全手</option><option value="any">少なくとも1組で反転</option><option value="both">両組で同方向に反転</option></select></label>
<div id="list"><table><thead><tr><th>席・手</th><th>学習</th><th>1組目・前</th><th>後</th><th>2組目・前</th><th>後</th><th>反転の再現</th></tr></thead><tbody id="hands"></tbody></table></div>
<script>const db=PAYLOAD,contrasts=CONTRASTS,$=id=>document.getElementById(id),fmt=x=>x.toFixed(6),pct=x=>x==null?'対象なし':(x*100).toFixed(2)+'%',seat={0:'BTN',1:'SB',3:'CO',all:'全席'};
function change(){const c=$('game').value,d=db[c];$('learner').replaceChildren(new Option('学習2本','0'),...d.learners.map((n,i)=>new Option(n,i+1)));$('seat').replaceChildren(...Object.keys(d.results.hu).sort((a,b)=>Number(b==='all')-Number(a==='all')).map(s=>new Option(seat[s],s)));$('links').innerHTML=d.learners.map((v,i)=>`<a href="study163-${c}-${'ab'[i]}.html">PF ${v}</a>`).join('');show()}
function show(){const d=db[$('game').value],key=$('mode').value,g=+$('learner').value,rs=d.results[key];$('desc').innerText=(key.startsWith('pf')?'同じ継続先で通常PFから二期間補正に変更。':key.endsWith('hu')?'複数サイズ側の3人表を固定し、HUだけ単一から複数サイズへ交換。':'単一から複数サイズへHUと3人表を同時に交換。')+` 評価seedは${d.draw}と${d.draw+1}。価格差はbb。`;
for(const [id,fields] of [['flips',['mean_abs','agree','flip','repeat','conditional']],['noise',['mse','cross','noise','independent','shared_fraction']]])$(id).innerHTML=[...$('seat').options].map(o=>`<tr><td>${o.text}</td>${fields.map((f,i)=>`<td>${(i>=(id==='noise'?4:1)?pct:fmt)(rs[o.value][g][f])}</td>`).join('')}</tr>`).join('');
const [j,k]=contrasts[key],filter=$('filter').value,s=$('seat').value;let lines=[];for(const r of d.rows){if((g&&r.learner!==g-1)||(s!=='all'&&s!==String(r.seat)))continue;const [p,q]=r.values,a=p[j],x=p[k],b=q[j],y=q[k],any=a*x<0||b*y<0,both=a*x<0&&b*y<0&&a*b>0;if((filter==='any'&&!any)||(filter==='both'&&!both))continue;lines.push([both?2:any?1:0,`<tr><td>${seat[r.seat]} ${r.hand}</td><td>${d.learners[r.learner]}</td>${[a,x,b,y].map(t=>`<td>${fmt(t)}</td>`).join('')}<td>${both?'<b>再現</b>':any?'不一致':'反転なし'}</td></tr>`])}
$('hands').innerHTML=lines.sort((a,b)=>b[0]-a[0]).map(x=>x[1]).join('')||'<tr><td colspan="7">該当なし</td></tr>';$('list').scrollTop=0}
$('game').onchange=change;for(const i of ['learner','mode','seat','filter'])$(i).onchange=show;change()</script></html>'''.replace('PAYLOAD',json.dumps(obj,allow_nan=False)).replace('CONTRASTS',json.dumps(CONTRASTS))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(render(a.records),encoding='utf8')
