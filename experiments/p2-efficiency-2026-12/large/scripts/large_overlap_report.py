"""Show native prices and one-decision losses; do not mix these with independent replay prices."""
from argparse import ArgumentParser
import json
from pathlib import Path

from large_overlap import load, SEATS


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>8人Largeの同じハンドを標準・公開解で比較</title>
<style>body{font:15px/1.62 system-ui,sans-serif;color:#17344a;max-width:1080px;margin:18px auto;padding:0 14px}nav a,label,button{margin-right:12px}summary,a{color:#066a74;cursor:pointer}h1{font-size:1.38em}h2{font-size:1.15em;margin:1.35em 0 .5em}p{margin:.65em 0}small{color:#405c70;display:block;margin:8px 0}select,button{color:inherit;font:inherit;padding:2px 5px;max-width:100%}.scroll{overflow:auto}table{width:100%;white-space:nowrap;font-variant-numeric:tabular-nums;text-align:right;border-collapse:collapse}th,td{padding:6px 9px;border-bottom:1px solid #cfdee4}th{background:#e9f1f5}tr>*:first-child{text-align:left}tbody tr:nth-child(3){border-top:2px solid #7e9ca9}.box{padding:10px;border-left:4px solid #138570;background:#edf6f4}.new{font-weight:600;color:#086753}.muted{color:#637783}#handRows tr:nth-child(3){border:0}</style>
<nav><a href="index.html">進捗</a><a href="solution-large.html">公開レンジ</a><a href="study196.html">100回ごとの推移</a><a href="study199.html">速度改善</a></nav>
<h1>8人Large：標準と公開解で同じ手がゼロに近づくか</h1>
<p>同じ入力・同じ第一passの後、標準の学習と公開解の学習を別々に進めた記録です。各時点の保存解で、非ブラインドの最初の判断の <b>Open EV − Fold EV</b> を比較します。単位はbb。プラスはOpen有利です。</p>
<label>混合手を固定する条件 <select id="group"><option value="common">全4解で混合</option><option value="firsts">両方の500回で混合</option><option value="finals">両方の1,000回で混合</option><option value="recent">公開1,000回＋最後の100回ずつ2区間</option><option value="standard500">標準500回</option><option value="standard1000">標準1,000回</option><option value="public500">公開500回</option><option value="public1000">公開1,000回</option></select></label>
<p id="facts" class="box"></p>
<div class="scroll"><table><thead><tr><th>最終pass</th><th>混合中</th><th>絶対差</th><th>符号付き</th><th>席別偏り</th><th>Open有利</th><th>初手の損失</th></tr></thead><tbody id="panel"></tbody></table></div>
<small>混合はOpen 10〜90%。席×手を1組とし、コンボ数×Open率×Fold率を選定時点間で平均し全行を同じ重みで集計。直近2区間条件の重みは公開1,000回。席別偏りは席ごとの符号付き平均の絶対値を加重。混合から外れた手の価格はゼロが目標とは限りません。</small>
<h2>初手を変える余地は残るか</h2>
<div class="scroll"><table><thead><tr><th>最終pass</th><th>NC / 席</th><th>Held / 席</th><th>全手の初手損失</th><th>累積報告時間</th></tr></thead><tbody id="all"></tbody></table></div>
<small>初手の損失 = max(差, 0) − Open率×差。後続は変えず表示価格上で初手だけ選び直せる額。同じ価格で選択・計算しており、独立した利得評価ではありません。「全手の初手損失」は各席169手をコンボ数だけで重み付けし、6席で平均。前の席が降りる確率は掛けません。NC・Heldは全8席で、上の選択とは独立です。</small>
<small>評価はそれぞれ1,024ボード。各時点でHUと3人表も変化するので、PFだけを交換した比較ではありません。時間は各run.jsonのwallSecsで、別実行の報告値を足していません。同時刻・同じ実機での速度測定ではありません。</small>
<h2>固定手を確認する</h2><label>席 <select id="seat"><option value="all">全席</option></select></label><label>値 <select id="metric"><option value="gap">Open − Fold（bb）</option><option value="p">Open率（%）</option><option value="loss">初手の損失（bb）</option></select></label>
<p id="count"></p><div class="scroll"><table><thead><tr><th>席・手</th><th>標準500</th><th>標準1,000</th><th>公開500</th><th>公開1,000</th></tr></thead><tbody id="handRows"></tbody></table></div>
<script>
const data=PAYLOAD, q=id=>document.getElementById(id), names=['標準 500','標準 1,000','公開 500','公開 1,000'], f=(x,d=5)=>x.toFixed(d), tr=vs=>'<tr>'+vs.map(x=>`<td>${x}</td>`).join('')+'</tr>';
for(const s of data.seats)q('seat').add(new Option(s,s));
q('all').innerHTML=data.order.map((s,i)=>{const a=data.inputs[s];return tr([names[i],f(a.conv),f(a.held),f(data.loss[i].mean,6),f(a.wall/3600,2)+'時間'])}).join('');
function hands(){const group=data.groups[q('group').value],seat=q('seat').value,metric=q('metric').value;const selected=group.keys.map(j=>data.hands[j]).filter(h=>seat==='all'||h.seat===seat);q('count').innerText=selected.length?`${selected.length}組。太字はその時点で混合。`:'この条件で混合する手はありません。';q('handRows').innerHTML=selected.map(h=>tr([`${h.seat} ${h.hand}`,...h.ev.map((v,i)=>{const p=h.p[i],x=metric==='p'?f(p*100,2):f(metric==='gap'?v:Math.max(v,0)-p*v);return `<span class="${p>=.1&&p<=.9?'new':'muted'}">${x}</span>`})])).join('')}
function panel(){const r=data.groups[q('group').value];q('facts').innerText=`固定${r.keys.length}組。500→1,000回で絶対差が縮んだのは、標準 ${r.closer[0]}組、公開解 ${r.closer[1]}組。`;q('panel').innerHTML=r.metrics.map((v,i)=>tr([names[i],v.count,f(v.absolute),f(v.signed),f(v.bias),v.pos,f(v.loss)])).join('');hands()}
q('group').onchange=panel;q('metric').onchange=q('seat').onchange=hands;panel();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('page',type=Path)
    a=p.parse_args()
    data=load(a.records/'large-overlap.json')
    payload=dict(data,seats=SEATS)
    a.page.write_text(HTML.replace('PAYLOAD',json.dumps(payload,allow_nan=False,separators=(',',':'))),encoding='utf-8')
