"""Inspect BB seat changes at the root separately from local action prices."""
from argparse import ArgumentParser
import json
from pathlib import Path


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>BBの終点と平均</title><style>
body{max-width:1120px;margin:auto;padding:18px;font:15px/1.62 system-ui;color:#17384b}h1{font-size:1.55em}h2{font-size:1.2em;padding-top:12px;border-top:1px solid #cee0e5}a{color:#016671;margin-right:16px}select{font:inherit;padding:4px;margin:4px;max-width:100%}div{overflow:auto;margin:10px 0}table{border-collapse:collapse;font-size:14px;font-variant-numeric:tabular-nums;text-align:right;width:100%;white-space:nowrap}td,th{padding:5px 8px;border-bottom:1px solid #d6e5e7}td:first-child,th:first-child{position:sticky;left:0;text-align:left}th,td:first-child{background:#ebf4f6}tr:hover td{background:#fff3dc}strong{color:#005c55}</style>
<a href="./">進捗</a><a href="closing-live.html">通常・追加1回との比較</a><a href="solution-large.html">8人の公開レンジ</a>
<h1>BBのCallとFoldを交換する方向は、学習の終点で決めるべきか</h1>
<p><strong>240回では同じ量を動かしても、終点の方が4学習すべてでNCは高く、Heldは低くなりました。</strong> どちらも小さいほど良い指標です。終点を優先する根拠は得られませんでした。</p>
<p>「既存」は先取り・後続補正・配分を組み合わせた戦略。「終点」は学習の最後の方策で、「平均」は既存の平均ベースの戦略で、CallとFoldのうち選ばれる確率が高い方へ動かします。「平均同量」は平均の向きのまま、交換コンボ数を判断ごとに終点に合わせた対照です。</p>
<label>比較<select id="pair"></select></label><label>固定手<select id="pick"><option value="old">独立240回</option><option value="own">各時点本人</option></select></label><label>配り<select id="draw"><option value="both">2組平均</option><option value="0">1組目</option><option value="1">2組目</option></select></label>
<h2>全席の逸脱とRFI固定手の差</h2><div id="summary"></div><div id="panel"></div>
<p>3人の2条件、学習各2本。2時点で同じ独立240回の継続先、24枚×2組の共通ボード。10〜90%混合手でOpen−Foldを測定。偏りは席ごとの符号平均の絶対値を加重平均。単位bb。負なら低下、符号平均は負ならFold寄りへの変化。</p>
<h2>BBの逸脱が変わる仕組み</h2><div id="seat"></div><p>BB逸脱 ＝ BB最適応答値 − BB戦略値。どちらも配札時点の値です。相手のPFが同じでもBBのレンジに応じて採点価格は変わり、BBの戦略値が改善しても最適応答値がそれ以上に上がれば逸脱は増えます。</p>
<h2>個別の判断：既存からの変化</h2><label>学習<select id="trial"></select></label> <a id="link">4戦略の実レンジ</a><div id="node"></div>
<p>ここだけは選択中の学習と配りに対し、常に「既存」を引きます。BBが単独Openに直面したときの値で、配札時点の寄与ではありません。コンボ数×採点のreachで正規化。元の価格と重みで方策を交換し、次に行動価格、最後に重みを更新。各段階の差を表示します。</p>
<div id="amount"></div><p>移動量は各判断でCallを増やしたコンボ数。方向一致は終点の移動量のうち平均でも同じ方向に動く割合。時間は平均ベースの配列計算と検算のみで、読出し・保存・再採点は含みません。</p>
<script>
const data=DATA,get=k=>document.getElementById(k),fmt=x=>x.toFixed(7),mean=a=>a.reduce((x,y)=>x+y,0)/a.length,keys=['conv','held','bb','absolute','bias','signed','loss'],labels=['NC/人','Held/人','BB','固定絶対差','偏り','符号平均','選択損'],names={full:'既存',joint:'終点',average:'平均',matched:'平均同量'},pairs=[['joint','matched'],['joint','full'],['average','full'],['matched','full'],['joint','average']],name=r=>`${r.code==='I'?'80bb Ante':'100bb 通常'}・${r.seed}・${r.t}回`,op=p=>p[0]==='fold'?'SB':'BTN';
function table(id,h,b){get(id).innerHTML='<table><thead><tr>'+h.map(x=>`<th>${x}</th>`).join('')+'</tr></thead><tbody>'+b.map(r=>'<tr>'+r.map(y=>`<td>${y}</td>`).join('')+'</tr>').join('')+'</tbody></table>'}
get('pair').replaceChildren(...pairs.map(([k,v],i)=>new Option(names[k]+' − '+names[v],i)));get('trial').replaceChildren(...data.map((r,i)=>new Option(name(r),i)));get('trial').value='7';
function show(){const h=get('pick').value,sel=get('draw').value,[a,b]=pairs[+get('pair').value],draws=r=>r.draws.filter((x,i)=>sel==='both'||i===+sel),value=(r,k,f)=>mean(draws(r).map(({arms:x})=>x[k][f]??x[k][h][f])),diff=(r,f)=>value(r,a,f)-value(r,b,f);
 table('summary',['時点',...labels],[80,240].map(t=>[t+'回',...keys.map(f=>fmt(mean(data.filter(r=>r.t===t).map(r=>diff(r,f)))))]));
 table('panel',['学習',...labels],data.map(r=>[name(r),...keys.map(f=>fmt(diff(r,f)))]));
 table('seat',['学習','BB戦略値 Δ','BB最適応答値 Δ','BB逸脱 Δ','他席逸脱合計 Δ'],data.map(r=>[name(r),...['value','best','bb'].map(f=>fmt(diff(r,f))),fmt(3*diff(r,'conv')-diff(r,'bb'))]));
 const r=data[+get('trial').value];get('link').href=`mean208-${r.seed}-${r.t}.html`;
 table('node',['Open席','戦略','方策交換','価格変更','重み変更','合計'],r.stats.flatMap(s=>['joint','average','matched'].map(k=>[op(s.path),names[k],...['direct','price','weight','net'].map(f=>fmt(mean(draws(r).map(d=>d.arms[k].bbNodes.find(v=>op(v.path)===op(s.path))[f]))))])));
 table('amount',['Open席','終点と平均同量','平均','方向一致','平均の計算 ms'],r.stats.map(s=>[op(s.path),s.budget.toFixed(4),s.amount.toFixed(4),(s.agreement*100).toFixed(2)+'%',(s.elapsed*1000).toFixed(3)]));}
document.addEventListener('change',show);show();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path)
    p.add_argument('public',type=Path)
    a=p.parse_args()
    data=json.loads(a.source.read_bytes())
    if len(data)!=8 or any(not (a.public/f"mean208-{r['seed']}-{r['t']}.html").is_file() for r in data):
        raise ValueError('missing range')
    (a.public/'closing-mean.html').write_text(PAGE.replace('DATA',json.dumps(data,separators=(',',':'),allow_nan=False)),encoding='utf8')
