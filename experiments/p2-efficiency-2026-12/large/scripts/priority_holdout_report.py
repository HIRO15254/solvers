"""Display independent continuation and selector changes without inflating the trial count."""
from argparse import ArgumentParser
import json
from pathlib import Path

from priority_holdout import COHORTS,LABELS,SEEDS,checksum,load


def checked(root,c):
    x=load(root/f'priority-holdout-{c}.json')
    if x['banks'][1]!=SEEDS[c] or any(checksum(root/f)!=h for f,h in x['sources'].items()):
        raise ValueError('different inputs')
    ref=x['panel']['old']['following'][0]
    for bank in LABELS:
        for m in ('priority','following','ahead'):
            data=x['panel'][bank][m]
            if len(data)!=4:
                raise ValueError('missing pair')
            for i,t in enumerate(data):
                if t['learner']!=i//2 or t['draw']!=x['draw']+i%2:
                    raise ValueError('wrong draw')
                for key in COHORTS:
                    v=t[key]
                    seats=v['seat']
                    if {s:len(o['classes']) for s,o in seats.items()}!=x['counts'][key]:
                        raise ValueError('missing fixed hands')
                    for s,u in seats.items():
                        if any(u[h]!=ref[key]['seat'][s][h] for h in ('classes','weight')):
                            raise ValueError('reselected hands')
                        if key=='fresh' and set(u['classes'])!=set(t['new']['seat'][s]['classes'])-set(t['old']['seat'][s]['classes']):
                            raise ValueError('not a disjoint holdout')
                    for h in ('signed','absolute','bias'):
                        avg=sum(u['weight']*(abs(u['signed']) if h=='bias' else u[h]) for u in seats.values())/sum(u['weight'] for u in seats.values())
                        if abs(avg-v[h])>1e-12:
                            raise ValueError('price mismatch')
    return x


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>優先配分の独立追試</title>
<style>body{max-width:1070px;margin:auto;padding:18px;font:15px/1.55 system-ui;color:#18384b}h1{font-size:1.52rem}h2{font-size:1.14rem;margin-bottom:5px}a{color:#075985}label{display:inline-block;margin:4px 12px 4px 0}select{font:inherit;padding:4px}div{overflow:auto}p{margin:8px 0}table{font-variant-numeric:tabular-nums;border-collapse:collapse;white-space:nowrap;width:100%}th,td{text-align:right;padding:5px 7px;border-bottom:1px solid #d5e4ee}th{background:#edf5fa}td:first-child,th:first-child{text-align:left}.good{color:#006547}.bad{color:#a03916}</style>
<a href="./">進捗とLarge</a>　<a href="study168.html">元の比較・費用</a>　<a href="study166.html">符号の反転</a>
<h1>優先配分の追試｜継続先と混合手の選び方を切り分ける</h1>
<p>PF戦略と採点ボードを固定し、別学習のポストフロップ戦略と3人用の表に入れ替えました。固定手は継続先ごとに独立に選んだ10〜90%混合のRFI。「新規のみ」は元の集合にない席と手の組です。</p>
<label>木 <select id="tree"><option value="N4">4人120bb Ante・57回</option><option value="N3">3人60bb・81回</option></select></label><label>比較元 <select id="base"><option value="ahead">同量の配分型</option><option value="following">通常</option></select></label><label>学習 <select id="g"><option value="-1">両方</option><option value="0">1つ目</option><option value="1">2つ目</option></select></label><label>ボード <select id="d"><option value="-1">2組平均</option><option value="0">組1</option><option value="1">組2</option></select></label>
<p id="meta"></p><h2>優先配分 − 比較元（bb）</h2><div id="totals"></div><p>NashConv・Heldは1席あたり。表示は低下が緑、上昇が赤。括弧は低下した組の数です。同じ学習・同じボードの再評価なので、継続先や固定手を替えても試行数は増えません。</p>
<h2>固定混合手の価格差</h2><div id="hands"></div><p>手数は席ごとのクラス数の合計。絶対差は手ごとの |Open−Fold| を平均。偏りは席内で符号を平均してから絶対値を取り、固定重みで集計。符号の列は変化量ではなくそれぞれのOpen−Foldです。</p>
<h2>席別に比較</h2><label>固定手 <select id="cohort"><option value="fresh">新規のみ</option><option value="old">元の集合</option><option value="new">別の集合</option></select></label><div id="seat"></div>
<script>const z=DATA,el=id=>document.getElementById(id),get=id=>el(id).value,avg=a=>a.reduce((s,x)=>s+x,0)/a.length,cols={old:'元の集合',new:'別の集合',fresh:'新規のみ'},cell=a=>`<td>${avg(a).toFixed(7)}</td>`,change=(a,b)=>{const d=a.map((x,i)=>x-b[i]);return `<td class="${avg(d)<0?'good':avg(d)>0?'bad':''}">${avg(d).toFixed(7)} (${d.filter(x=>x<0).length}/${d.length})</td>`},table=(id,h,b)=>el(id).innerHTML='<table><thead><tr>'+h.split('/').map(x=>`<th>${x}</th>`).join('')+'</tr></thead><tbody>'+b+'</tbody></table>';
function draw(){const c=get('tree'),base=get('base'),g=+get('g'),d=+get('d'),co=get('cohort'),t=z[c],pick=(bank,m)=>t.panel[bank][m].filter(r=>(g<0||r.learner===g)&&(d<0||r.draw===d+t.draw)),group=(bank,m,f)=>pick(bank,m).map(f),diff=(bank,f)=>change(group(bank,'priority',f),group(bank,base,f)),banks=['old','new'];
el('meta').innerHTML=`採点 ${[...new Set(pick('old',base).map(r=>r.draw))].join('・')} 各${t.boards}ボード。`+t.learners.map((s,i)=>g<0||g===i?` <a target="_blank" rel="noopener" href="study168-${c}-${'ab'[i]}.html">学習${s}の実レンジ</a>`:'').join('');
table('totals','継続先/NashConv差/Held差/最大席の逸脱差',banks.map((b,i)=>`<tr><td>${t.banks[i]}</td>`+['conv','held','worst'].map(k=>diff(b,r=>r[k])).join('')+'</tr>').join(''));
table('hands','継続先/固定手/手数/絶対差の変化/偏りの変化/符号 元/符号 優先',banks.map((b,i)=>Object.entries(cols).map(([k,v])=>`<tr><td>${t.banks[i]}</td><td>${v}</td><td>${Object.values(t.counts[k]).reduce((a,y)=>a+y,0)}</td>`+['absolute','bias'].map(h=>diff(b,r=>r[k][h])).join('')+[base,'priority'].map(m=>cell(group(b,m,r=>r[k].signed))).join('')+'</tr>').join('')).join(''));
table('seat','継続先/席/手数/絶対差の変化/符号 元/符号 優先',banks.map((b,i)=>Object.entries(t.counts[co]).map(([s,n])=>`<tr><td>${t.banks[i]}</td><td>${['BTN','SB','BB','CO'][s]}</td><td>${n}</td>`+diff(b,r=>r[co].seat[s].absolute)+[base,'priority'].map(m=>cell(group(b,m,r=>r[co].seat[s].signed))).join('')+'</tr>').join('')).join(''))}
document.addEventListener('change',draw);draw()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    data={c:checked(a.records,c) for c in SEEDS}
    a.output.write_text(PAGE.replace('DATA',json.dumps(data,allow_nan=False,separators=(',',':'))),encoding='utf-8')
