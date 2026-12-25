"""Interactive comparison of held-out BB exports and actual additional iterations."""
from argparse import ArgumentParser
from pathlib import Path
import json


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>BB構成補正の追試</title><style>
body{max-width:1120px;margin:auto;padding:18px;font:15px/1.65 system-ui;color:#17384b}h1{font-size:1.55em}h2{font-size:1.2em;padding-top:14px;border-top:1px solid #cee0e5}a{color:#016671;margin-right:16px}select{font:inherit;padding:4px;margin:4px;max-width:100%}div{overflow:auto;margin:12px 0}table{border-collapse:collapse;font-size:14px;font-variant-numeric:tabular-nums;text-align:right;width:100%;white-space:nowrap}td,th{padding:5px 8px;border-bottom:1px solid #d6e5e7}td:first-child,th:first-child{position:sticky;left:0;text-align:left}th,td:first-child{background:#ebf4f6}tr:hover td{background:#fff3dc}strong{color:#005c55}</style>
<a href="./">進捗</a><a href="closing-signal.html">元の6学習</a><a href="solution-large.html">8人公開レンジ</a>
<h1>BBのCall構成だけを直す効果は、別の木にも残るか</h1>
<p><strong>継続先①・固定手①の2組平均では、既存＋構成が追加1回より6学習すべてでNC・Held・固定絶対差を改善。</strong> 偏りは2学習で悪化しました。BBの構成変更単独では追加1回よりNCが低いのは1学習だけです。8人には適用していません。</p>
<p>3人60bbはレーキなし、100bbはレーキあり。いずれも通常ブラインド・2.5倍Open。4人120bbはAnteあり・3倍Openです。補正は最終の割引後悔だけに従い、BBの初回のFold・Callを交換。各判断のコンボ総数と各手の3bet率は同じです。</p>
<label>継続戦略<select id="bank"><option value="old">①</option><option value="new">②</option></select></label>
<label>固定手の選定<select id="hands"><option value="old">①</option><option value="new">②</option></select></label>
<label>採点ボード<select id="sample"><option value="-1">2組平均</option><option value="0">1組目</option><option value="1">2組目</option></select></label>
<p>①と②は別に学習したHU戦略・3人表・分類と、その学習のRFIで10〜90%混合する手です。採点するPFの学習とは別です。②を使うと①しかない100bbを除外します。配りは共通で、延べ件数は独立な試行数ではありません。</p>
<h2>対照より改善した学習数</h2><div id="wins"></div>
<p>NCとHeldは1人あたり、BBはBB自身の逸脱。「既存」は次の平均の先取りに、後続の応答補正と行動配分を加えた150の案です。既存に上乗せした効果は、必ず既存単独とも比較します。</p>
<label>差を取る組<select id="pair"></select></label><div id="deltas"></div>
<p>単位bb。負は低下。絶対差は各手の |Open−Fold|、偏りは席ごとの符号平均の絶対値を集約。符号平均自体は正ならOpen寄り、負ならFold寄りで、低いほど良いとは限りません。3人はSBも含みます。</p>
<h2>同じ時間に収まるか</h2><div id="cost"></div><p>単位ms。構成補正の「処理全体」はPythonでの保存戦略と学習記録の読出しから検算・保存まで。「配列のみ」はその一部。既存＋構成は保存済みの既存補正時間と今回の処理全体を合算。追加1反復は同じ学習経路を使った以前の実測で、今回の同時測定ではありません。</p>
<h2>実レンジと指標</h2><label>学習<select id="case"></select></label><a id="link">5戦略の実レンジ</a><p id="desc"></p><div id="detail"></div>
<script>
const data=DATA,names={N3:'3人60bb',F:'3人100bb',N4:'4人120bb'},arms={base:'通常',mix:'構成のみ',extra:'追加1回',full:'既存',joint:'既存＋構成'},pairs=[['mix','base'],['mix','extra'],['joint','full'],['joint','extra'],['extra','base'],['full','base']],caption=([a,b])=>arms[a]+' − '+arms[b],fields=['conv','held','bb','absolute','bias','signed'],labels=['NC/人','Held/人','BB','固定絶対差','偏り','符号平均'],get=k=>document.getElementById(k),avg=a=>a.reduce((s,x)=>s+x,0)/a.length,fmt=x=>x.toFixed(6);
function table(id,h,b){get(id).innerHTML='<table><thead><tr>'+h.map(x=>`<th>${x}</th>`).join('')+'</tr></thead><tbody>'+b.map(r=>'<tr>'+r.map(y=>`<td>${y}</td>`).join('')+'</tr>').join('')+'</tbody></table>'}
get('pair').replaceChildren(...pairs.map((p,i)=>new Option(caption(p),i)));
function show(){const bk=get('bank').value,h=get('hands').value,s=+get('sample').value;
 const rows=data.filter(d=>d.cohorts[h]&&d.cohorts[bk]).flatMap(d=>d.training.map(t=>({d,t,label:`${names[d.code]}・${t.seed}`,samples:d.results.filter(r=>r.source===bk&&r.learner===t.seed).filter((v,i)=>s<0||i===s)})));
 const val=(r,k,f)=>avg(r.samples.map(({modes:z})=>z[k][f]??z[k][h][f])),diff=(r,[a,b],f)=>val(r,a,f)-val(r,b,f);
 table('wins',['比較',...labels.slice(0,-1)],pairs.map(p=>[caption(p),...fields.slice(0,-1).map(f=>rows.filter(r=>diff(r,p,f)<0).length+' / '+rows.length)]));
 table('deltas',['学習',...labels],rows.map(r=>[r.label,...fields.map(f=>fmt(diff(r,pairs[+get('pair').value],f)))]));
 table('cost',['学習','反復数','通常最終パス','配列のみ','処理全体','既存＋構成','追加1反復'],rows.map(({label,t})=>[label,t.steps,...[t.training,t.mix.kernel,t.mix.elapsed,t.fullCost+t.joint.elapsed,t.step].map(x=>(1000*x).toFixed(3))]));
 const old=get('case').value;get('case').replaceChildren(...rows.map(r=>new Option(r.label,r.t.seed)));if(rows.some(r=>r.t.seed===+old))get('case').value=old;
 const r=rows.find(x=>x.t.seed===+get('case').value),n=r.d.cohorts[h].reduce((z,v)=>z+v.classes.length,0);get('link').href=`transfer204-${r.t.seed}.html`;get('desc').textContent=`固定 ${n}手、継続先 ${r.samples[0].bank}、各${r.d.boards}枚。配り ${r.samples.map(t=>t.draw).join(' / ')}。`;
 table('detail',['戦略',...labels,'Open優位'],Object.entries(arms).map(([k,l])=>[l,...fields.map(f=>fmt(val(r,k,f))),r.samples.map(v=>`${v.modes[k][h].plus}/${n}`).join(' ・ ')]))}
document.addEventListener('change',show);show();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('file',type=Path)
    p.add_argument('public',type=Path)
    a=p.parse_args()
    data=json.loads(a.file.read_bytes())
    if [len(r['results']) for r in data]!=[8,4,8]:
        raise ValueError('unmatched banks or draws')
    for r in data:
        for t in r['training']:
            if not (a.public/f"transfer204-{t['seed']}.html").is_file():
                raise ValueError('missing range')
    (a.public/'closing-transfer.html').write_text(PAGE.replace('DATA',json.dumps(data,separators=(',',':'),allow_nan=False)),encoding='utf8')
