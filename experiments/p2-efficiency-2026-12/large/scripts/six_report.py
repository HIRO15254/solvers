"""Render paired fixed-hand scores with direct warnings for outside-stack extrapolation."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from anchor_score import ESTIMATORS
from ordered_train import load
from screen import checksum
from six_effect import summarize


def checked(root):
    d=load(root/'six-effect.json')
    if (any(checksum(root/name)!=value for name,value in d['sources'].items()) or
            [t['seed'] for t in d['training']]!=[1603,1613] or d['bank']['seed']!=1623 or d['bank']['eval_seed']!=69000 or
            d['bank']['eval_boards']!=8 or len(d['data'])!=2):
        raise ValueError('different six-player trial')
    for i,t in enumerate(d['data']):
        if set(t)!=({'all','both'} if i else {'all','adjusted','pure','both'}):
            raise ValueError('incomplete six-player data')
        for samples in t.values():
            if len(samples)!=2:
                raise ValueError('incomplete price samples')
            for row in samples:
                for k in ESTIMATORS:
                    x=row[k]
                    weight=sum(v['weight'] for v in x['seat'].values())
                    for key in ('signed','absolute','bias'):
                        expected=sum(v['weight']*(abs(v['signed']) if key=='bias' else v[key]) for v in x['seat'].values())/weight
                        if abs(expected-x[key])>1e-12:
                            raise ValueError('hand weights do not match')
                    if (len(x['gains'])!=6 or mean(x['gains'])!=x['conv'] or mean(x['held_gains'])!=x['held'] or
                            bool(x['outside'])!=(x['worst']>900.)):
                        raise ValueError('seat or extrapolation mismatch')
    for k,summary in d['summary'].items():
        if any(agg!=summarize(d['data'],k,m) for m,agg in summary.items()):
            raise ValueError('different paired values')
    return d


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>6人の併用補正</title>
<style>body{max-width:1120px;margin:auto;padding:14px;font:15px/1.52 system-ui;color:#18394d}a{color:#005983}h1{font-size:1.5rem}h2{font-size:1.15rem}label{display:inline-block;margin:3px 14px 5px 0}select{font:inherit;padding:3px}div{overflow:auto}table{white-space:nowrap;width:100%;font-variant-numeric:tabular-nums;border-collapse:collapse}th,td{padding:5px 7px;text-align:right;border-bottom:1px solid #d6e5ea}td:first-child,th:first-child{text-align:left}th{background:#edf5fa}.up{color:#a2360c}.down{color:#085543}p{margin:8px 0}</style>
<a href="./">進捗とLarge</a>　<a target="_blank" rel="noopener" href="six-combined-a.html">1603：通常・相殺・配分・併用</a>　<a target="_blank" rel="noopener" href="six-combined-b.html">1613：通常・併用</a>
<h1>6人150bb・併用による変化と少数ボードでの不安定性</h1>
<p>1/1/1、3bb Open、各32反復。継続先1623、69000・69001を各8ボード。同じ組の同じ戦略に対し精算値の回帰だけを変更。追加の独立試行ではありません。単位bb。</p>
<label>学習 <select id="l"><option value="-1">両方</option><option value="0">1603（4方式）</option><option value="1">1613</option></select></label>
<label>ボード <select id="d"><option value="-1">2組</option><option value="0">69000</option><option value="1">69001</option></select></label>
<label>採点式 <select id="m"><option value="anchor">既知平均1点</option><option value="unit">傾き1</option><option value="current">現行条件</option><option value="lab">旧研究版</option></select></label>
<p id="warn"></p><div id="summary"></div><p>通常より低い値は緑、高い値は赤（符号を除く）。NashConvとHeldは1人あたり。固定手は本人の通常の初手で10〜90%混合する手。右2列はもう一方の学習の通常で選択。席別の符号平均の絶対値を混合の重みで平均したものを「偏り」とします。</p>
<h2>通常から併用への変化</h2><div id="seat"></div><p>左2列の差は併用−通常。固定手は全員が降りてからFoldとOpenを選ぶ席だけが対象で、該当しない席は「―」。固定手の数は学習ごとのクラス数（重複あり）。</p>
<h2>同じ学習とボードを4通りで採点</h2><div id="method"></div><p>900bb超は卓上の全チップを超える絶対行動EVの件数。回帰の外挿に注意。0件でも収束の証拠にはなりません。6人では4,635判断。8人の成績ではありません。</p>
<script>const x=DATA,el=k=>document.getElementById(k),v=k=>el(k).value,avg=a=>a.reduce((s,t)=>s+t,0)/a.length,seat=['BTN','SB','BB','UTG','HJ','CO'],names={all:'通常',pure:'相殺',adjusted:'配分',both:'併用'},table=(h,b)=>'<table><thead><tr>'+h.split('/').map(t=>`<th>${t}</th>`).join('')+'</tr></thead><tbody>'+b+'</tbody></table>',cell=(a,b=a)=>`<td class="${a<b?'down':a>b?'up':''}">${a.toFixed(6)}</td>`;
function show(){const m=v('m'),l=+v('l'),d=+v('d'),ls=[0,1].filter(i=>l<0||l===i),ds=[0,1].filter(i=>d<0||d===i),rows=(a,k=m)=>ls.flatMap(i=>ds.map(j=>x.data[i][a][j][k])),value=(a,z,k=m)=>avg(rows(a,k).map(t=>t[z])),modes=l===0?Object.keys(names):['all','both'];let html='';for(const a of modes)html+=`<tr><td>${names[a]}</td>`+['conv','held','absolute','signed','bias','other_abs','other_bias'].map(z=>cell(value(a,z),z==='signed'?undefined:value('all',z))).join('')+'</tr>';el('summary').innerHTML=table('方式/NashConv/Held/絶対差/符号/偏り/別の絶対差/別の偏り',html);
const outside=(a,k)=>rows(a,k).reduce((s,t)=>s+t.outside,0),count=modes.reduce((s,a)=>s+outside(a,m),0);el('warn').innerText=count?`この表示には絶対行動EVが900bbを超えるものが${count}件あります。回帰の不安定な条件です。`:'この表示では900bb超の行動EVなし。';el('warn').className=count?'up':'';
html='';for(const i of [3,4,5,0,1,2]){const gain=(a,z)=>avg(rows(a).map(t=>t[z][i])),fixed=a=>rows(a).map(t=>t.seat[i]).filter(Boolean),score=(a,z)=>avg(fixed(a).map(r=>r[z])),n=ls.map(j=>x.data[j].all[0][m].seat[i]?.classes.length??0);html+=`<tr><td>${seat[i]}</td>`+['gains','held_gains'].map(k=>cell(gain('both',k)-gain('all',k),0)).join('')+`<td>${n.join(' / ')}</td>`+(fixed('all').length?['absolute','signed'].map(z=>cell(score('all',z))+cell(score('both',z),z==='signed'?undefined:score('all',z))).join(''):'<td colspan="4">―</td>')+'</tr>'}el('seat').innerHTML=table('席/逸脱差/Held差/固定手数/絶対差 通常/併用/符号 通常/併用',html);
html='';for(const op of el('m').options){const k=op.value,peak=a=>Math.max(...rows(a,k).map(t=>t.worst));html+=`<tr><td>${op.text}</td>`+['conv','held','absolute','bias'].map(z=>cell(value('both',z,k)-value('all',z,k),0)).join('')+`<td>${outside('all',k)} → ${outside('both',k)}</td><td>${peak('all').toFixed(2)} → ${peak('both').toFixed(2)}</td></tr>`}el('method').innerHTML=table('採点式/逸脱差/Held差/絶対差の変化/偏りの変化/900bb超/最大の絶対行動EV',html)}document.addEventListener('change',show);show()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    args.out.write_text(HTML.replace('DATA',json.dumps(checked(args.root),allow_nan=False,separators=(',',':'))),encoding='utf-8')
