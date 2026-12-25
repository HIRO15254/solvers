"""Serve measured Large convergence and separate small-tree sampling experiments."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean
from id_roles_grade import load,checksum


def data(a):
    r=a.records
    curve=load(r/'id-large-curve.json')
    if curve['source']!=checksum(r/'id-persistence.json'):
        raise ValueError('wrong large solution')
    panels={}
    for c in ('N3','N4'):
        ref=r/f'id-grades-{c}.json'
        exp=load(r/f'id-bvb-{c}.json')
        if exp['source']!=checksum(ref):
            raise ValueError('different baseline')
        control=load(ref)['paired']
        native=control['native']
        part={'native':native,**exp['paired'],'split':control['split']}
        info=dict(same=part,profiles=exp['profiles'])
        live=r/f'id-duel-{c}.json'
        if live.exists():
            z=load(live)
            if z['source']!=checksum(ref):
                raise ValueError('different live inputs')
            part['duel']=z['paired']
            info['clock']={g:[v[k]['seconds'] for k in ('native','duel')] for g,v in z['training'].items()}
            alt=r/f'id-duel-alt-{c}.json'
            if alt.exists():
                b=load(alt);prior=r/f'paired-bank-{c}.json'
                if b['reference']!=checksum(live) or b['source']!=checksum(prior):
                    raise ValueError('different bank')
                info['alt']=dict(native=load(prior)['separated']['shared'],duel=b['paired'])
        for g in 'ab':
            if not (a.output.parent/f'range195-{c}-{g}.html').exists():
                raise ValueError('missing grid')
        panels[c]=info
    return dict(curve=curve,panels=panels)


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Largeの収束と混合手</title>
<style>body{font:15px/1.65 system-ui,sans-serif;max-width:1100px;margin:18px auto;padding:0 16px;color:#173849}h1{font-size:1.4rem}h2{font-size:1.08rem;margin:20px 0 6px}p{margin:6px 0}a{color:#016474}label{display:inline-block;margin:4px 12px 5px 0}select{font:inherit;color:inherit}small{display:block;color:#485e69;margin:.5em 0}section{overflow:auto}table{width:100%;white-space:nowrap;border-collapse:collapse;font-variant-numeric:tabular-nums}td,th{padding:5px 8px;text-align:right;border-bottom:1px solid #d9e3e7}th{background:#eaf2f7}td:first-child,th:first-child{text-align:left}tr:last-child td{background:#f1f8f6}#conclusion{background:#ecf7f5;border-left:4px solid #158476;padding:10px}summary{cursor:pointer}details{margin:9px 0}hr{border:0;border-top:2px solid #c4d6dd;margin:24px 0}</style>
<nav><a href="index.html">進捗</a>　<a href="solution-large.html">8人の公開レンジ</a>　<a href="study194.html">直近のSB・BBの防御と平均戦略の寄与</a></nav>
<h1>8人Largeはまだ収束の途中か</h1><p>同じ学習の最終pass。分類用の1,000回は別。保存された各時点の平均戦略同士でOpen − Foldを測定。プラスはOpen有利、単位はbb。</p>
<label>混合手の固定方法 <select id="sample"><option value="recent">1,000回累積と直近100回×2のすべて</option><option value="early">500回時点</option><option value="late">1,000回時点</option><option value="common">500回・1,000回の両方</option><option value="stable">累積6時点すべて</option></select></label>
<label>席 <select id="seat"></select></label><p id="conclusion"></p>
<section><table><thead><tr><th>最終pass</th><th>NC / 席</th><th>Held / 席</th><th>絶対差平均</th><th>符号付き平均</th><th>席別偏り</th><th>Open有利</th><th>±0.01以内</th></tr></thead><tbody id="main"></tbody></table></section>
<small>混合は10〜90%。500回で選んだ場合だけ500回、他は1,000回のコンボ数 × Open率 × Fold率で両端を加重。件数は非加重。NCはNashConv、Heldは応答の選択と採点の配りを分けた値。両方とも全8席の平均で、手の選択では変わりません。</small>
<details><summary>手別に見る：累積Open率（%）と保存されたEV差</summary><section><table><thead><tr><th>席・手</th><th>500</th><th>600</th><th>700</th><th>800</th><th>900</th><th>1,000</th><th>EV差 500</th><th>EV差 1,000</th><th>絶対差の変化</th></tr></thead><tbody id="cards"></tbody></table></section></details>
<h2>6席のOpen率の動き（全169手、上の選択とは独立）</h2>
<section><table><thead><tr><th>反復</th><th>混合組数</th><th>直近100回と累積の差</th><th>隣り合う100回同士の差</th></tr></thead><tbody id="history"></tbody></table></section>
<small>差は各手のOpen率の差の絶対値をコンボ数で加重し、6席で平均したポイント数。600〜900回に保存されているのはPFだけで、EVやNCは補間していません。各端点は1,024枚で採点し、その時点のHUと3人用の表も変わります。独立した再学習ではなく、同じ解が進んだ2時点です。</small>
<hr><h2>別実験：SBまで全員Foldした後だけ配りを変える</h2><p>上の8人には未適用。移植は2本の学習の一部だけを交換した診断、局面限定は1本の学習で配り方を変える実験です。</p>
<label>木 <select id="tree"><option value="N3">3人60bb</option><option value="N4">4人120bb</option></select></label><label>学習 <select id="learner"><option value="a">A</option><option value="b">B</option></select></label><label>採点用の別学習 <select id="bank"></select></label><a id="grid">戦略の差を見る</a>
<section><table><thead><tr><th>方式</th><th>NC / 席</th><th>Held / 席</th><th>SB逸脱</th><th>BB逸脱</th><th>非ブラインド絶対差</th><th>席別偏り</th><th>SB含む絶対差</th></tr></thead><tbody id="panel"></tbody></table></section><p id="time"></p>
<small>2組の独立配りの平均。4人はSBがチェック可能なので、最後の列もSBを含みません。SBを含む3人では、非ブラインドの価格を維持してもSBの混合誤差は増え得ます。</small>
<h2>通常から全席別へ：単独Openへの応答</h2><section><table><thead><tr><th>相手 → 応答側</th><th>通常Call</th><th>全席別Call</th><th>3betとの交換</th><th>Foldとの交換</th></tr></thead><tbody id="call"></tbody></table></section><small>各手のCall増減を、同じ手で逆方向に動いた行動と対応付け、1,326コンボで平均。頻度は%、差はポイント。局面に到達する頻度は掛けていません。</small>
<script>const {curve:C,panels:P}=DATA,$=k=>document.getElementById(k),sum=a=>a.reduce((x,y)=>x+y,0),f=x=>x.toFixed(5),row=(k,v)=>'<tr><td>'+k+'</td>'+v.map(x=>'<td>'+x+'</td>').join('')+'</tr>',pct=x=>(x*100).toFixed(3);
function main(){const s=C.subsets[$('sample').value],hs=s.hands.filter(h=>!$('seat').value||h.seat===$('seat').value),n=hs.length,w=sum(hs.map(h=>h.w));$('conclusion').innerText=`固定${n}組中、絶対差が縮小 ${hs.filter(h=>Math.abs(h.ev[1])<Math.abs(h.ev[0])).length}組。両時点でOpen有利 ${hs.filter(h=>h.ev.every(x=>x>0)).length}組。`;
 $('main').innerHTML=[500,1000].map((t,j)=>{const r=C.reports[t],signed=h=>h.w*h.ev[j],bias=sum([...new Set(hs.map(h=>h.seat))].map(p=>Math.abs(sum(hs.filter(h=>h.seat===p).map(signed)))))/w;return row(t,[...[r.conv,r.held,sum(hs.map(h=>Math.abs(signed(h))))/w,sum(hs.map(signed))/w,bias].map(f),hs.filter(h=>h.ev[j]>0).length,hs.filter(h=>Math.abs(h.ev[j])<=.01).length])}).join('');
 $('cards').innerHTML=hs.map(h=>row(h.seat+' '+h.hand,[...h.prob.map(pct),...h.ev.map(f),f(Math.abs(h.ev[1])-Math.abs(h.ev[0]))])).join('')}
function sample(){const v=$('seat').value,seats=[...new Set(C.subsets[$('sample').value].hands.map(h=>h.seat))];$('seat').replaceChildren(new Option('全席',''),...seats.map(s=>new Option(s,s)));if(seats.includes(v))$('seat').value=v;main()}
$('history').innerHTML=Object.entries(C.history).map(([k,r])=>row(k,[r.count,...[r.toAverage,r.successive].map(v=>v==null?'—':pct(v))])).join('');
const names={native:'通常',sb:'SB移植',bb:'BB移植',both:'両方移植',split:'全席別',duel:'局面限定'};
function grade(){const c=$('tree').value,t=P[c],g=$('learner').value,b=$('bank').value,i=g==='a'?0:1;$('grid').href=`range195-${c}-${g}.html`;
 $('panel').innerHTML=Object.entries(t[b]).map(([k,rs])=>{const v=rs.filter(r=>r.learner===i),mean=fn=>sum(v.map(fn))/v.length,group=(r,fn)=>{const p=Object.entries(r.seat).filter(([s])=>s!=='1'&&s!=='2').map(x=>x[1]);return sum(p.map(x=>x.weight*fn(x)))/sum(p.map(x=>x.weight))};return row(names[k],[mean(r=>r.conv),mean(r=>r.held),mean(r=>r.gains[1]),mean(r=>r.gains[2]),mean(r=>group(r,x=>x.absolute)),mean(r=>group(r,x=>Math.abs(x.signed))),mean(r=>r.absolute)].map(f))}).join('');
 $('time').innerText=t.clock?`第二passの学習秒：通常 ${t.clock[g][0].toFixed(3)} → 局面限定 ${t.clock[g][1].toFixed(3)}。同反復数で比較。`:'';
 const seats=c==='N3'?['BTN','SB']:['CO','BTN','SB'];$('call').innerHTML=t.profiles[g].responses.map(x=>row(seats[x.path.findIndex(k=>k.startsWith('raise-to:'))]+' → '+(x.actor===1?'SB':'BB'),[x.before[1],x.after[1],x.raise_call,x.fold_call].map(pct))).join('')}
function tree(){const t=P[$('tree').value];$('bank').replaceChildren(new Option('通常','same'));if(t.alt)$('bank').add(new Option('HU後更新側を別配り','alt'));grade()}
$('seat').onchange=main;$('sample').onchange=sample;$('tree').onchange=tree;$('bank').onchange=$('learner').onchange=grade;sample();tree();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args()
    a.output.write_text(HTML.replace('DATA',json.dumps(data(a),allow_nan=False,separators=(',',':'))),encoding='utf8')
