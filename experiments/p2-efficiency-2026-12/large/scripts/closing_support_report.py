"""Inspect the paired sign, absolute price and decision-loss movements in 205."""
from argparse import ArgumentParser
import json
from pathlib import Path
from screen import checksum


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RFI｜偏りの内訳</title>
<style>body{max-width:1120px;margin:auto;padding:18px;font:15px/1.62 system-ui;color:#17384b}h1{font-size:1.55em}h2{font-size:1.2em;padding-top:12px;border-top:1px solid #cee0e5}a{color:#016671;margin-right:16px}select{font:inherit;padding:4px;margin:4px;max-width:100%}div{overflow:auto;margin:10px 0}table{border-collapse:collapse;font-size:14px;font-variant-numeric:tabular-nums;text-align:right;width:100%;white-space:nowrap}td,th{padding:5px 8px;border-bottom:1px solid #d6e5e7}td:first-child,th:first-child{position:sticky;left:0;text-align:left}th,td:first-child{background:#ebf4f6}tr:hover td{background:#fff3dc}strong{color:#005c55}tr.off td{background:#fff3dc}</style>
<nav><a href="./">進捗</a><a href="closing-transfer.html">逸脱と費用</a><a href="solution-large.html">8人の公開レンジ</a></nav>
<h1>絶対差が縮んでも符号の偏りが残る理由</h1>
<p><strong>4人・13153は固定する手で結論が逆転。</strong> 継続先①・固定手①のCOでは、62oなどほぼ確実にFoldする手の大きなマイナスが縮まり、プラスとの相殺が減りました。採点する本人が通常T回で混合していた手では、偏りも低下します。</p>
<p><strong>3人・1503は本人の混合手でも悪化。</strong> BBのCall構成を変えると、SBのOpenがさらに不利になりました。1513でもSBのOpenの価値は下がりましたが、元がプラスのため偏りは縮まりました。8人を再評価した結果ではありません。</p>
<label>継続先<select id="bank"><option value="old">①</option><option value="new">②</option></select></label>
<label>固定手<select id="pick"><option value="old">別学習①</option><option value="new">別学習②</option><option value="own">本人の通常T回</option></select></label>
<label>配り<select id="sample"><option value="both">2組平均</option><option value="0">1組目</option><option value="1">2組目</option></select></label>
<h2>既存＋BB構成補正 − 追加1回</h2><div id="all"></div>
<p>単位bb。10〜90%混合する手とコンボ数×Open率×Fold率の重みを比較の前に固定。「本人でも混合」はその重みのうち、本人もT回で10〜90%混合した割合。②は3人100bbにはありません。偏りは席別に符号平均の絶対値を取り、重みで集約。2組平均は配りごとの集計の後で取ります。</p>
<label>学習<select id="trial"></select></label> <a id="link">5戦略の実レンジ</a><p id="info"></p><div id="scores"></div>
<p>各手の差 g はOpen − Fold。絶対差は |g|、選択損は max(g, 0) − Open率 × g。どちらも固定手の加重平均。選択損はこの判断だけを最善に変える余地で、NashConvではありません。</p>
<h2>どの席が偏りを動かしたか</h2><div id="seats"></div><p>前半3列は席内の符号平均、後半は全席の偏りへの寄与変化。既存分は既存 − 追加1回、BB分は既存＋構成 − 既存。分解順は固定。</p>
<label>席<select id="seat"></select></label> <label>表示<select id="filter"><option value="all">全固定手</option><option value="own">本人も混合</option><option value="off">本人は混合帯外</option></select></label>
<p>席内の符号平均の変化に対する寄与の絶対値順。薄橙は本人がT回で混合帯外。構成補正はOpen率を変更しません。「両端」は追加1回と既存＋構成の比較です。</p><div id="hands"></div>
<script>
const data=DATA,labels={N4:'4人120bb',F:'3人100bb',N3:'3人60bb'},names=['追加1回','既存','既存＋構成'],get=k=>document.getElementById(k),fmt=n=>n.toFixed(6),pct=n=>(n*100).toFixed(4)+'%',sum=xs=>xs.reduce((a,b)=>a+b,0),avg=xs=>sum(xs)/xs.length,delta=xs=>xs[2]-xs[0],title=r=>labels[r.code]+'・'+r.seed;
function table(id,h,b){get(id).innerHTML='<table><thead><tr>'+h.map(x=>`<th>${x}</th>`).join('')+'</tr></thead><tbody>'+b.map(r=>`<tr class="${r.off?'off':''}">`+r.map(y=>`<td>${y}</td>`).join('')+'</tr>').join('')+'</tbody></table>'}
function options(id,items){const el=get(id),old=el.value;el.replaceChildren(...items.map(([k,l])=>new Option(l,k)));if(items.some(([k])=>String(k)===old))el.value=old}
function show(){const key=get('pick').value,d=get('sample').value==='both'?[0,3]:[+get('sample').value*3],rows=data.filter(r=>r.src===get('bank').value&&r.reports[key]),parts=r=>r.reports[key].parts,series=(s,f)=>names.map((_,i)=>avg(d.map(j=>s.rows[i+j][f]))),total=(r,k)=>names.map((_,i)=>sum(parts(r).map(s=>series(s,k)[i]))),fields=['absolute','bias','signed','loss'];
 table('all',['学習','本人でも混合','絶対差 Δ','偏り Δ','符号平均 Δ','選択損 Δ'],rows.map(r=>[title(r),pct(sum(parts(r).map(s=>s.actual))),...fields.map(k=>fmt(delta(total(r,k))))]));
 options('trial',rows.map(r=>[r.seed,title(r)]));const r=rows.find(t=>t.seed===+get('trial').value);get('link').href=`transfer204-${r.seed}.html`;get('info').textContent='配り '+d.map(j=>r.draws[j/3]).join(' / ');
 table('scores',['戦略','絶対差','偏り','符号平均','選択損'],names.map((n,i)=>[n,...fields.map(f=>fmt(total(r,f)[i]))]));
 table('seats',['席','手数',...names,'既存分','BB分','計'],parts(r).map(s=>{const b=series(s,'bias');return [s.seat,s.n,...series(s,'signed').map(x=>fmt(x/s.mass)),...[b[1]-b[0],b[2]-b[1],delta(b)].map(fmt)]}));
 options('seat',parts(r).map(s=>[s.seat,s.seat]));const group=r.seats.find(s=>s.seat===get('seat').value).hands.filter(h=>h.w[key]),mass=sum(group.map(h=>h.w[key])),filter=get('filter').value;
 const cells=group.filter(h=>filter==='all'||Boolean(h.w.own)===(filter==='own')).map(h=>{const g=names.map((_,i)=>avg(d.map(j=>h.g[j+i]))),v=delta(g)*h.w[key]/mass,b=[h.hand,pct(h.p[0]),pct(h.p[1]),pct(h.p[2]),...g.map(fmt),fmt(v)];b.off=!h.w.own;b.order=Math.abs(v);return b}).sort((x,y)=>y.order-x.order);
 table('hands',['手','通常T Open','追加1回 Open','既存 Open',...names,'両端の寄与'],cells);if(!cells.length)get('hands').textContent='該当なし';}
document.addEventListener('change',show);show();get('trial').value='13153';get('seat').value='';show();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path)
    p.add_argument('public',type=Path)
    a=p.parse_args()
    doc=json.loads(a.source.read_bytes())
    if doc['source']!=checksum(a.source.with_name('closing-transfer.json')) or len(doc['rows'])!=10:
        raise ValueError('different reference')
    for row in doc['rows']:
        if not (a.public/f"transfer204-{row['seed']}.html").is_file():
            raise ValueError('missing range')
    (a.public/'closing-support.html').write_text(PAGE.replace('DATA',json.dumps(doc['rows'],allow_nan=False,separators=(',',':'))),encoding='utf-8')
