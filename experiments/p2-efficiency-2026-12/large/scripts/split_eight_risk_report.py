"""Interactive 8-player sensitivity screen. The only measured all-seat score is the source."""
from argparse import ArgumentParser
from pathlib import Path
import json


PAGE = '''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>8人 Large｜二期間補正で全員が変わる場合の感度</title>
<style>
body{font:15px/1.62 system-ui;max-width:990px;margin:auto;padding:18px;color:#162f40;background:#fcfcfa}a{color:#115b94}h1{font-size:23px;margin:8px 0}h2{font-size:18px;margin:14px 0 3px}aside{padding:8px 14px;border-left:4px solid #a26708;background:#fff3de}p{margin:7px 0}section{overflow:auto}table{width:100%;white-space:nowrap;font-variant-numeric:tabular-nums;border-collapse:collapse}td,th{padding:4px 9px;text-align:right;border-bottom:1px solid #d2dce1}th:first-child,td:first-child{text-align:left}thead,.on{background:#e2eef4}select{font-size:15px;padding:4px}label{margin-right:12px;display:inline-block}small{display:block;color:#475c68}.bad{color:#ae371b}.good{color:#086254}details{margin:12px 0}summary{cursor:pointer}#classes p{font-family:monospace;overflow-wrap:anywhere}
</style><main><a href="/">進捗</a>　<a href="study171.html">相手を固定した検算</a>　<a id="range" target="_blank" rel="noopener">元の戦略と補正案のレンジ</a>
<h1>8人 Large｜全員が変わると初手の偏りはどうなるか</h1>
<aside><b>元の解のみ保存時の実測。</b> 本人のみの変更は保存済み価格での検算。全員変更の4行は、Postflopを再評価せず価格の一部を到達量で調整した<b>試算</b>。同じデータに基づき、4回の独立評価ではない。</aside>
<p><label>対象の解 <select id="source"><option value="public">公開解</option><option value="standard">当初設定</option></select></label><label>固定する混合手 <select id="selector"><option value="public">公開解</option><option value="standard">当初設定</option></select></label><label>内訳 <select id="model"><option value="bounded">倍率上限2</option><option value="all">全到達比</option><option value="split">150bb分割</option><option value="predicted">継続到達比</option><option value="fixed">本人のみ</option></select></label></p>
<section><table id="totals"><thead><tr><th>対象</th><th>逸脱/席</th><th>減少席</th><th>絶対差</th><th>席別偏り</th><th>符号付き</th><th>EV差が正</th></tr></thead><tbody></tbody></table></section>
<small>単位はbb。RFIのEV差はOpen − Fold。符号付きは全体の平均、席別偏りは席ごとの平均を絶対値にしてから集計。正の割合も固定した重みで集計。緑は元の解からの減少、赤は増加。</small>
<p id="interpretation"></p><h2>席別の変化</h2><section><table id="seats"><thead><tr><th>席</th><th>逸脱の増減</th><th>固定手数</th><th>元の絶対差</th><th>変更後</th><th>元の符号付き</th><th>変更後</th></tr></thead><tbody></tbody></table></section>
<details><summary id="handtitle"></summary><div id="classes"></div></details>
<details><summary>4通りの試算・対象外のケース</summary><p>最終1,000回中、先頭350回と残りの平方根平均。初手の総コンボ量は元のまま。各プレイヤーが次に判断するまでの経路をまとめ、元の保存EVと簡略精算の差を校正。手札の除去・相手の到達を再計算し、校正差額の倍率を変える。</p><ul><li>継続到達比：Postflopへ進む経路の到達比。ごく小さい分母では不安定。</li><li>倍率上限2：同じ比を最大2倍に制限。</li><li>全到達比：すぐ終了する経路も含む比。</li><li>150bb分割：元の継続到達量×150bbまで継続到達比、残りに全到達比。</li></ul><p>3人以上で本人参加時の精算は校正差額に含める。SBとBBはCheckがあるためOpen − Foldの対象外。Heldと独立ボードでの補正後の値は未測定。</p></details></main>
<script>
const D=__DATA__, $=k=>document.getElementById(k), num=v=>v.toFixed(6), signed=v=>(v>0?'+':'')+num(v),sty=v=>v>0?'bad':v<0?'good':'', names={base:'元の解',fixed:'本人のみ',bounded:'全員・倍率上限2',split:'全員・150bb分割',all:'全員・全到達比',predicted:'全員・継続到達比'};
function draw(){const s=$('source').value,t=$('selector').value,m=$('model').value,profile=D.profiles[s],a=profile.modes,b=a.base,c=b.cohorts[t],z=a[m],q=z.cohorts[t],fixed=D.hands[t];$('range').href=`study171-${s}.html`;
$('totals').tBodies[0].innerHTML=Object.entries(names).map(([k,label])=>{const v=a[k],r=v.cohorts[t];return `<tr class="${k===m?'on':''}"><td>${label}</td><td class="${sty(v.delta)}">${num(v.conv)}</td><td>${k==='base'?'—':v.lower+'/8'}</td>`+['absolute','bias','signed'].map(key=>`<td class="${key==='signed'?'':sty(r[key]-c[key])}">${key==='signed'?signed(r[key]):num(r[key])}</td>`).join('')+`<td>${(100*r.positive).toFixed(2)}%</td></tr>`}).join('');
const order=[3,4,5,6,7,0,1,2],count=order.reduce((su,i)=>su+Object.keys(fixed[i]||{}).length,0);
$('interpretation').innerText=`${names[m]}：元の解に対して、逸脱/席 ${signed(z.delta)}、混合手の絶対差 ${signed(q.absolute-c.absolute)}、席別偏り ${signed(q.bias-c.bias)} bb。`;
$('seats').tBodies[0].innerHTML=order.map(i=>{const before=c.seat[i],after=q.seat[i],d=z.changed[i];return `<tr><td>${profile.seats[i]}</td><td class="${sty(d)}">${signed(d)}</td>`+(before?`<td>${Object.keys(fixed[i]).length}</td><td>${num(before.absolute)}</td><td class="${sty(after.absolute-before.absolute)}">${num(after.absolute)}</td><td>${signed(before.signed)}</td><td>${signed(after.signed)}</td>`:'<td colspan="5">Open − Foldの対象外</td>')+'</tr>'}).join('');
$('handtitle').innerText=`固定した${count}組（席 × 手）を表示：元のOpen頻度10〜90%、コンボ数 × p × (1−p)で加重`;
$('classes').innerHTML=order.slice(0,6).map(i=>`<p>${profile.seats[i]}：${Object.keys(fixed[i]).join(' ')}</p>`).join('');}
for(const select of document.querySelectorAll('select'))select.onchange=draw;draw();
</script></html>'''


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    args = p.parse_args()
    data = json.loads((args.records/'split-eight-risk.json').read_bytes())
    args.out.write_text(PAGE.replace('__DATA__',json.dumps(data,allow_nan=False)),encoding='utf8')
