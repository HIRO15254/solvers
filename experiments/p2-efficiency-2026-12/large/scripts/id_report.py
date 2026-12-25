"""Create a standalone review of the fixed RFI hands and the shadow decompositions."""
from argparse import ArgumentParser
import json
from pathlib import Path
from math import isclose
from id_windows import load,checksum,NORMAL


def data(study,records):
    history=load(records/'id-windows.json')
    panels={}
    for src in NORMAL:
        _,c,g,_=src.split('/')
        path=records/f'id-attribution-{c}-{g}.json'
        if not path.exists():
            continue
        ref=history[src]
        entry=load(path)
        root=study/'study193'/c/g
        if (ref['meta']!=entry['meta'] or ref['sources']!=entry['sources'] or entry['bridge']!=checksum(root/'stderr.log') or
                entry['control']!=checksum(records/f'depth-train-{c}-{g}.json')):
            raise ValueError('mismatched experiment')
        for s,rows in entry['groups'].items():
            v=ref['metrics'][s]
            if v['n']!=rows[0]['count'] or any(not isclose(rows[0]['stages'][a][k],v[b][k],abs_tol=1e-12)
                    for a,b in [('display','all-all'),('all','all'),('tail','tail')] for k in v[b]):
                raise ValueError('hand weights or trial changed')
        panels[c+g]=dict(groups=entry['groups'],meta=entry['meta'],hands=load(root/'id-hands.json'))
    if not panels:
        raise ValueError('no shadow results available')
    large=load(records/'split-eight-risk.json')
    endpoints={k:v['modes']['base']['cohorts'] for k,v in large['profiles'].items()}
    for key in ('public','standard'):
        left,right=(endpoints[k][key]['seat'] for k in ('standard','public'))
        if len(left)!=6 or {s:v['weight'] for s,v in left.items()}!={s:v['weight'] for s,v in right.items()}:
            raise ValueError('changed Large cohort')
    persist=load(records/'id-persistence.json')
    if persist['source']!=checksum(records/'split-eight-risk.json'):
        raise ValueError('different saved Large hand prices')
    return dict(history=history,panels=panels,endpoints=endpoints,largeHands=persist['hands'])


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RFI混合手の学習EVと表示EV</title>
<style>body{margin:auto;max-width:1120px;padding:16px;font:15px/1.55 system-ui;color:#143446}h1{font-size:1.45rem}h2{font-size:1.17rem;margin-bottom:.35em}a{margin-right:1em;color:#116088}select{font:inherit;color:inherit;padding:.22em;margin:3px .6em 3px 0}div{overflow:auto}table{width:100%;border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{padding:5px 8px;text-align:right;border-bottom:1px solid #d2dfe8}th{background:#e9f2f7}th:first-child,td:first-child{text-align:left}small{color:#466073}label{white-space:nowrap}.main{background:#eef8f6;font-weight:bold}summary{cursor:pointer}b{color:#135e66}</style>
<a href="./">進捗</a><a href="solution-large.html">8人の公開解</a><a href="study190.html">診断に使った通常戦略</a>
<h1>RFIの混合手：どの段階でOpenとFoldのEVが離れるか</h1>
<p>同じ学習の最終平均でOpen率10〜90%の非ブラインド席だけを選び、席・手・重みを全段階で固定。単位はbb。プラスはOpen有利。<b>8人の学習中EVは未保存のため、この分解は3・4人での直接測定です。</b></p>
<h2>8人Large：直近でも混合していた手の表示EV</h2>
<label>混合条件 <select id="band"><option value="0.1">10〜90%</option><option value="0.2">20〜80%</option><option value="0.3">30〜70%</option></select></label>
<label>対象期間 <select id="period"><option value="3">累積と直近2区間すべて</option><option value="2">累積と最後の100回</option><option value="1">累積のみ</option></select></label>
<label>席 <select id="position"><option value="">全席</option></select></label>
<p id="result"></p><details><summary>対象ハンド・各区間のOpen率と、1,000回累積でのEV差</summary>
<div><table><thead><tr><th>席・手</th><th>累積</th><th>801〜900</th><th>901〜1,000</th><th>累積の表示EV差</th></tr></thead><tbody id="persist"></tbody></table></div></details>
<small>区間のOpen率は保存済みのPFから復元。表示EVはどの条件でも1,000回累積の同じ値。区間ごとの学習EVではありません。平均は累積のコンボ数 × Open率 × Fold率で加重。組数は非加重です。</small>
<h2>3・4人：本人の更新直前からの直接測定</h2>
<label>学習 <select id="game"></select></label><label>席 <select id="seat"></select></label><label>評価 <select id="draw"><option>2組平均</option><option>組1</option><option>組2</option></select></label><label>手 <select id="hand"></select></label>
<p id="basis"></p>
<div><table><thead><tr><th>参照する戦略・計算法</th><th>平均差</th><th>絶対差平均</th><th>Open有利</th><th>±0.01内</th><th id="chosen"></th></tr></thead><tbody id="stages"></tbody></table></div>
<small>直近各回の本人更新直前に対戦相手と自分を固定。回帰なしでもチェックダウンとの差を使う補正は残します。2組平均は手ごとの評価を平均してから絶対値を取ります。比率の重みはコンボ数 × Open率 × Fold率。</small>
<h2>直近の学習 → 表示：何を替えて動いたか</h2>
<div><table><thead><tr><th>変更点</th><th>平均差への寄与</th><th>絶対差平均への寄与</th><th>手ごとの移動幅の平均</th></tr></thead><tbody id="effects"></tbody></table></div>
<small>PFとHUの寄与はどちらを先に平均へ替えるかの2順序を等分。絶対差平均への寄与は正で悪化。移動幅は正負の相殺前で、合計できません。配り変更には、先行席が学習に使った配りから独立した配りへの変更が含まれます。4人では枚数も6→8枚です。</small>
<h2>別の学習・別の窓で再現するか</h2>
<label>条件 <select id="old"></select></label><label>席 <select id="oldseat"></select></label><p id="oldbasis"></p>
<div><table><thead><tr><th>PF / HU</th><th>平均差</th><th>絶対差平均</th><th>Open有利</th><th>±0.01内</th></tr></thead><tbody id="history"></tbody></table></div>
<small>下段は更新直前の戦略ではなく、全期間平均と直近区間平均を比較。3人表の再計算は直近PFを入力にした別の表で、直近期間の表の平均ではありません。直近で未訪問の行には一様戦略が残りえます。上段と下段の比較は同じ学習・同じ席の中で行ってください。</small>
<h2>8人Largeで確認できる範囲</h2>
<label>固定手 <select id="fixed"><option value="public">公開解で混合した68組</option><option value="standard">当初設定で混合した102組</option></select></label>
<div><table><thead><tr><th>1,000回の表示EV</th><th>平均差</th><th>絶対差平均</th><th>席別偏り</th><th>Open有利</th></tr></thead><tbody id="large"></tbody></table></div>
<small>8人は保存した2解を同じ手で比較した値。学習時点の各戦略とHUの履歴を復元できないため、両者の差を平均化の効果とはみなしません。<a href="study172.html">8人の詳細</a></small>
<script>const db=PAYLOAD,$=k=>document.getElementById(k),opt=(k,v)=>new Option(v,k),fmt=x=>x.toFixed(6),pct=x=>(x*100).toFixed(2)+'%',td=x=>`<td>${x}</td>`,row=(name,x,extra='',strong=false)=>`<tr class="${strong?'main':''}">`+td(name)+[fmt(x.signed),fmt(x.absolute),pct(x.positive),pct(x.near)].map(td).join('')+extra+'</tr>',seats=(id,r)=>$(id).replaceChildren(...Object.keys(r).map(k=>opt(k,k==='total'?'全席':k))),label=m=>`${m.seats}人・${m.steps}回・seed ${m.seed}`,basis=(m,n)=>`${n}組の席と手を固定。直近は${m.steps-m.window+1}〜${m.steps}回、学習は1回${m.boards}枚、評価は各${m.eval_boards}枚（${m.eval_seed} / ${m.eval_seed+1}）。`;
function large(){const k=$('fixed').value;$('large').innerHTML=['standard','public'].map(tag=>{const m=db.endpoints[tag][k];return '<tr>'+td(tag==='standard'?'当初設定':'公開解')+[m.signed,m.absolute,m.bias].map(x=>td(fmt(x))).join('')+td(pct(m.positive))+'</tr>'}).join('')}
$('fixed').onchange=large;large();
for(const p of new Set(db.largeHands.map(h=>h.seat)))$('position').add(opt(p,p));
function persist(){const a=+$('band').value,keys=['p','late','early'].slice(0,+$('period').value),seat=$('position').value,rows=db.largeHands.filter(h=>(!seat||seat===h.seat)&&keys.every(k=>a<=h[k]&&h[k]<=1-a)),avg=f=>fmt(rows.reduce((s,h)=>s+h.w*f(h.ev),0)/rows.reduce((s,h)=>s+h.w,0));
 $('result').innerText=rows.length?`${rows.length}組中、Open有利 ${rows.filter(h=>h.ev>0).length}組、±0.01bb以内 ${rows.filter(h=>Math.abs(h.ev)<=.01).length}組。平均差 ${avg(x=>x)}bb、絶対差平均 ${avg(Math.abs)}bb。`:'この条件で混合する手はありません。';
 $('persist').innerHTML=rows.map(h=>'<tr>'+td(h.seat+' '+h.hand)+[h.p,h.early,h.late].map(x=>td(pct(x))).join('')+td(fmt(h.ev))+'</tr>').join('')}
for(const k of ['band','period','position'])$(k).onchange=persist;persist();
for(const [k,v] of Object.entries(db.panels))$('game').add(opt(k,label(v.meta)));
for(const [k,v] of Object.entries(db.history))$('old').add(opt(k,label(v.meta)+(v.meta.arm==='base'?'・標準':'・加速')));
const names={all:'全期間の学習中',tail:'直近の学習中',raw:'直近・学習時の回帰を外す',cc:'独立配り・PF現在 / HU現在',ac:'独立配り・PF平均 / HU現在',ca:'独立配り・PF現在 / HU平均',aa:'独立配り・PF平均 / HU平均',display:'表示用の回帰を適用'},why={history:'学習時の回帰を外す',boards:'配りを替える',pf:'PFを平均へ',hu:'HUを平均へ',fit:'表示用の回帰を加える'};
function show(){const d=db.panels[$('game').value],s=$('seat').value,j=$('draw').selectedIndex,q=d.groups[s][j],h=d.hands[+$('hand').value],v=k=>j?h.draws[j-1][k]:(h.draws[0][k]+h.draws[1][k])/2;
 $('basis').innerText=basis(d.meta,q.count);$('chosen').innerText=h.seat+' '+h.hand+' ('+pct(h.p)+')';$('stages').innerHTML=Object.keys(names).map(k=>row(names[k],q.stages[k],td(fmt(v(k))),k==='tail'||k==='display')).join('');
 $('effects').innerHTML=Object.keys(why).map(k=>'<tr>'+td(why[k])+[q.signed,q.absolute,q.magnitude].map(x=>td(fmt(x[k]))).join('')+'</tr>').join('')+'<tr class="main">'+td('合計')+['signed','absolute'].map(k=>td(fmt(q.stages.display[k]-q.stages.tail[k]))).join('')+td('—')+'</tr>'}
function hands(){const d=db.panels[$('game').value],s=$('seat').value;$('hand').replaceChildren(...d.hands.flatMap((h,i)=>s==='total'||h.seat===s?[opt(i,h.seat+' '+h.hand)]:[]));show()}
function init(){seats('seat',db.panels[$('game').value].groups);hands()}
function old(){const d=db.history[$('old').value],q=d.metrics[$('oldseat').value],n={all:'全期間の学習中',tail:'直近の学習中','all-all':'全期間 / 全期間（表示）','recent-all':'直近 / 全期間','all-recent':'全期間 / 直近','recent-recent':'直近 / 直近','recent-refreshed':'直近 / 直近・3人表を再計算'};
 $('oldbasis').innerText=basis(d.meta,q.n);$('history').innerHTML=Object.keys(n).filter(k=>q[k]).map(k=>row(n[k],q[k],'',k==='all-all')).join('')+q.displayDraws.map((x,i)=>row('表示・配り'+(i+1),x)).join('')}
function oldinit(){seats('oldseat',db.history[$('old').value].metrics);old()}
$('game').onchange=init;$('seat').onchange=hands;$('hand').onchange=$('draw').onchange=show;$('old').onchange=oldinit;$('oldseat').onchange=old;init();oldinit()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('study','records','out'):
        p.add_argument(k,type=Path)
    a=p.parse_args()
    a.out.write_text(PAGE.replace('PAYLOAD',json.dumps(data(a.study,a.records),allow_nan=False)),encoding='utf8')
