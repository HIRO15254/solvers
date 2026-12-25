"""Compare earlier and later PF exports on the same continuation and boards."""
from argparse import ArgumentParser
import json
from pathlib import Path


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>BB構成補正｜80回と240回</title><style>
body{max-width:1120px;margin:auto;padding:18px;font:15px/1.62 system-ui;color:#17384b}h1{font-size:1.55em}h2{font-size:1.2em;padding-top:12px;border-top:1px solid #cee0e5}a{color:#016671;margin-right:16px}select{font:inherit;padding:4px;margin:4px;max-width:100%}div{overflow:auto;margin:10px 0}table{border-collapse:collapse;font-size:14px;font-variant-numeric:tabular-nums;text-align:right;width:100%;white-space:nowrap}td,th{padding:5px 8px;border-bottom:1px solid #d6e5e7}td:first-child,th:first-child{position:sticky;left:0;text-align:left}th,td:first-child{background:#ebf4f6}tr:hover td{background:#fff3dc}strong{color:#005c55}</style>
<a href="./">進捗</a><a href="closing-shape.html">同量対照</a><a href="closing-support.html">混合帯の選び方</a><a href="solution-large.html">8人の公開レンジ</a>
<h1>BB構成補正は学習が進んでも効くか</h1>
<p><strong>既存補正への上乗せは、80回でNCが4学習すべて改善。240回では通常ブラインドでわずかに改善、Anteありで2学習とも悪化。</strong> 8人1,000回への適用は見送りました。</p>
<p>3人100bb通常と3人80bb Ante。80・240回の両時点を、別に240回学習した継続先と同じ24枚×2組で採点しました。2時点は同じ学習の途中と終点であり独立ではありません。追加1回はそれぞれ81・241回の実際のPFです。</p>
<label>比較<select id="pair"></select></label><label>固定手<select id="pick"><option value="old">独立240回・両時点共通</option><option value="own">本人の各時点の通常戦略</option></select></label><label>配り<select id="draw"><option value="both">2組平均</option><option value="0">1組目</option><option value="1">2組目</option></select></label>
<h2>差の4学習平均と内訳</h2><div id="avg"></div><div id="panel"></div>
<p>単位bb。負なら低下。符号平均そのものは正がOpen寄りで、負が良いとは限りません。10〜90%混合する手を固定し、コンボ数×Open率×Fold率で加重。「偏り」は席別の符号平均の絶対値を集約、「選択損」はOpenかFoldの最善手を選ぶことで回復できる額。</p>
<h2>戦略ごとの実測値</h2><label>学習<select id="trial"></select></label> <a id="link">5戦略の実レンジ</a><p id="info"></p><div id="detail"></div>
<p>既存は平均の先取り＋後続応答補正＋配分。BBの構成変更はFoldとCallの総量を保ち、3betは各手で不変。最終時点の平均前のCall率とFold率が同じ手は動かしません。</p>
<h2>補正量と時間</h2><div id="cost"></div><p>移動はCallを増やしたコンボ数の判断間合計。BB配列計算は既存への上乗せのみ、ファイル読出し・検算・保存・採点を含みません。既存補正と通常追加1回の時間は過去の実測。合算して同時間の速度を主張するものではありません。</p>
<script>
const rows=DATA,get=k=>document.getElementById(k),fmt=x=>x.toFixed(7),mean=a=>a.reduce((x,y)=>x+y,0)/a.length,keys=['conv','held','bb','absolute','bias','signed','loss'],labels=['NC/人','Held/人','BB','固定絶対差','偏り','符号平均','選択損'],names={all:'通常',following:'追加1回',mix:'BBのみ',full:'既存',joint:'既存＋BB'},pairs=[['joint','full'],['mix','all'],['joint','following'],['joint','all'],['full','following'],['following','all']],name=r=>`${r.code==='I'?'80bb Ante':'100bb 通常'}・${r.seed}・${r.t}回`;
function table(id,h,b){get(id).innerHTML='<table><thead><tr>'+h.map(x=>`<th>${x}</th>`).join('')+'</tr></thead><tbody>'+b.map(r=>'<tr>'+r.map(y=>`<td>${y}</td>`).join('')+'</tr>').join('')+'</tbody></table>'}
get('pair').replaceChildren(...pairs.map(([k,v],i)=>new Option(names[k]+' − '+names[v],i)));get('trial').replaceChildren(...rows.map((r,i)=>new Option(name(r),i)));get('trial').value='6';
function show(){const h=get('pick').value,sel=get('draw').value,[a,b]=pairs[+get('pair').value],draws=r=>r.draws.filter((x,i)=>sel==='both'||i===+sel),value=(r,k,f)=>mean(draws(r).map(({arms:x})=>x[k][f]??x[k][h][f])),diff=(r,f)=>value(r,a,f)-value(r,b,f);
 table('avg',['時点',...labels],[80,240].map(t=>[t+'回',...keys.map(f=>fmt(mean(rows.filter(r=>r.t===t).map(r=>diff(r,f)))))]));
 table('panel',['学習','手数',...labels],rows.map(r=>[name(r),r.counts[h],...keys.map(f=>fmt(diff(r,f)))]));
 const r=rows[+get('trial').value];get('link').href=`live207-${r.seed}-${r.t}.html`;get('info').textContent=`継続先 ${r.bank}、固定 ${r.counts[h]}手、配り ${draws(r).map(x=>x.draw).join(' / ')}。`;
 table('detail',['戦略',...labels],Object.entries(names).map(([k,l])=>[l,...keys.map(f=>fmt(value(r,k,f)))]));
 table('cost',['学習','同率の手数','移動コンボ','BB配列計算 ms','既存 ms','通常追加1回 ms'],rows.map(v=>{const t=v.training,sum=f=>t.joint.reduce((n,x)=>n+x[f],0);return [name(v),sum('ties'),sum('transfer').toFixed(4),...[sum('elapsed'),t.cost,t.regular].map(x=>(x*1000).toFixed(3))]}));}
document.addEventListener('change',show);show();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path)
    p.add_argument('public',type=Path)
    a=p.parse_args()
    data=json.loads(a.source.read_bytes())['records']
    if len(data)!=8 or any(not (a.public/f"live207-{r['seed']}-{r['t']}.html").is_file() for r in data):
        raise ValueError('missing range')
    (a.public/'closing-live.html').write_text(PAGE.replace('DATA',json.dumps(data,separators=(',',':'),allow_nan=False)),encoding='utf8')
