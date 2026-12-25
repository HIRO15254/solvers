"""Fixed-hand and held-out menu comparisons using the original as well as the new prices."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from menu_transfer import SEEDS,FIELDS,checksum,load


def table(root,c):
    files=[root/name for name in (f'split-rebank-{c}.json',f'menu-transfer-{c}.json')]
    cases=list(map(load,files))
    hands=load(root/f'menu-hands-{c}.json')
    if hands['sources']!=list(map(checksum,files)):
        raise ValueError('hand data does not match prices')
    output=[]
    for data in cases:
        rows=data['paired']
        x=rows['control']
        y=rows['first']
        delta=lambda k,j:y[j][k]-x[j][k]
        output.append(dict(means=[[mean(r[k] for r in source) for k in FIELDS] for source in (x,y)],
                           diff=[[delta(k,j) for k in FIELDS] for j in range(4)],
                           wins=[sum(delta(k,j)<0 for j in range(4)) for k in FIELDS[:4]]))
    for j,r in enumerate(hands['samples']):
        if (r['learner'],r['draw'])!=(j//2,cases[1]['draw']+j%2):
            raise ValueError('hand sample order changed')
    return dict(menu=output,learners=[load(root/f'split-native-{c}-{g}.json')['seed'] for g in 'ab'],
                boards=cases[1]['eval_boards'],seed=cases[1]['seed'],samples=hands['samples'])


def page(root,cases):
    data={c:table(root,c) for c in cases}
    return '''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>同じPF・別のHUメニュー</title>
<style>body{font:15px/1.55 system-ui;color:#173649;padding:16px;margin:auto;max-width:1080px}a{color:#15668a;margin-right:12px}h1{font-size:1.55rem}h2{font-size:1.16rem}div{overflow:auto}table{border-collapse:collapse;white-space:nowrap;width:100%;font-variant-numeric:tabular-nums}td,th{text-align:right;padding:5px 8px;border-bottom:1px solid #d4dfea}td:first-child,th:first-child{text-align:left}th{background:#ebf3f7}.down{color:#00644e}.up{color:#98360f}select{padding:4px;font:inherit;margin-right:12px}#scroll{max-height:420px}#scroll th{position:sticky;top:0}small{color:#496474}</style>
<a href="./">進捗と公開解</a><a href="study163.html">補正費用</a><a href="study164.html">元の採点</a><a href="study177.html">HUの選択肢</a>
<h1>同じPF戦略を別のPostflopで採点</h1>
<label>条件 <select id="tree"></select></label><span id="links"></span>
<p>通常と二期間補正のPF、混合手、重み、採点seedは固定。独立学習側のHU設定を単一ベット・レイズなしから、50%とAll-in、初回レイズに50%・100%・All-inを使う設定へ変更。継続先を再学習するため、HU戦略だけでなく3人表も変わります。</p>
<div><table><thead><tr><th>採点側 / PF</th><th>NC/席</th><th>Held/席</th><th>固定絶対差</th><th>席別偏り</th><th>Open−Fold</th></tr></thead><tbody id="all"></tbody></table></div>
<p id="notes"></p>
<h2>二期間補正 − 通常（同じ採点側で比較）</h2>
<div><table><thead><tr><th>採点側 / 学習</th><th>NC/席</th><th>Held/席</th><th>固定絶対差</th><th>席別偏り</th><th>Open−Fold</th></tr></thead><tbody id="pairs"></tbody></table></div>
<small>緑は減少、赤は増加。符号付き平均は方向を表すので色を付けません。4組は学習2本×各2配りで、4本の独立学習ではありません。</small>
<h2>価格が動いた大きさ</h2>
<div><table><thead><tr><th>席</th><th>固定手</th><th>採点側変更</th><th>単一でPF補正</th><th>複数でPF補正</th><th>優劣の反転</th><th>採点側変更の方向</th></tr></thead><tbody id="effects"></tbody></table></div>
<p>通常PFで採点側を替えたときと、同じ採点側でPFを補正したときの、各手のOpen−Foldの変化幅を比較。反転は通常PFでOpenとFoldの優劣が逆になった重みの比率。方向は複数−単一の符号付き平均です。</p>
<label>学習・配り <select id="sample"></select></label><label>席 <select id="seat"></select></label><label>並び順 <select id="sort"><option value="shift">採点側変更の影響順</option><option value="flip">反転を先に</option><option value="weight">重み順</option></select></label>
<div id="scroll"><table><thead><tr><th>席・手</th><th>重み</th><th>単一・通常</th><th>単一・補正</th><th>複数・通常</th><th>複数・補正</th><th>通常の変化</th></tr></thead><tbody id="hands"></tbody></table></div>
<p>すべてbb。固定手は採点側・検証対象とは別の学習でOpen率10～90%の手。重みはコンボ数×Open率×Fold率。絶対差は各手で絶対値を取り、偏りは各席の符号付き平均の絶対値を集計。NCはNashConv、Heldは別標本で評価した逸脱推定です。8人の結果や、追加したサイズ単独の因果効果ではありません。</p>
<script>const source=PAYLOAD,$=id=>document.getElementById(id),names=['BTN','SB','BB','CO'],fmt=v=>v.toFixed(6),avg=v=>v.reduce((a,b)=>a+b,0)/v.length;
const num=(v,c)=>`<td class="${c&&v?(v<0?'down':'up'):''}">${fmt(v)}</td>`,row=(name,r,c)=>`<tr><td>${name}</td>${r.map((v,i)=>num(v,c&&i<4)).join('')}</tr>`;
for(const c of Object.keys(source))$('tree').add(new Option(c==='N3'?'3人60bb・2.5bb Open':'4人120bb・3bb Open',c));
function change(){const c=$('tree').value,d=source[c],m=[c==='N3'?'単一60%':'単一67%','複数'],ss=d.samples;
$('links').innerHTML=d.learners.map((v,i)=>`<a href="study163-${c}-${'ab'[i]}.html">PF ${v}</a>`).join('')+`<a href="study178-${c}.html">採点側の学習レンジ</a>`;
$('all').innerHTML=d.menu.map((v,i)=>v.means.map((r,j)=>row(`${m[i]} / ${j?'補正':'通常'}`,r,false)).join('')).join('');
$('notes').innerText=`各値は2学習×${d.boards}ボード2組の平均。独立学習seed ${d.seed}。複数サイズで補正後に減少した組：NC ${d.menu[1].wins[0]}/4、Held ${d.menu[1].wins[1]}/4、絶対差 ${d.menu[1].wins[2]}/4、偏り ${d.menu[1].wins[3]}/4。`;
$('pairs').innerHTML=d.menu.map((v,i)=>d.learners.map((s,j)=>row(`${m[i]} / ${s}`,v.diff[2*j].map((x,k)=>(x+v.diff[2*j+1][k])/2),true)).join('')).join('');
$('sample').replaceChildren(...ss.map((r,j)=>new Option(`${d.learners[r.learner]} / ${r.draw}`,j)));
const keys=Object.keys(ss[0].seats);$('seat').replaceChildren(new Option('全席','all'),...keys.map(k=>new Option(names[k],k)));
$('effects').innerHTML=['all',...keys].map(k=>{const rows=ss.map(s=>k==='all'?s.overall:s.seats[k]),f=q=>avg(rows.map(r=>r[q]));return `<tr><td>${k==='all'?'全席':names[k]}</td><td>${f('count')}</td>${num(f('menu'))}${num(f('single'))}${num(f('multiple'))}<td>${(100*f('flip')).toFixed(1)}%</td>${num(f('direction'))}</tr>`}).join('');display()}
function display(){let rows=source[$('tree').value].samples[$('sample').value].hands.filter(r=>$('seat').value==='all'||r.seat===+$('seat').value);const shift=r=>r.price[2]-r.price[0],flip=r=>r.price[0]*r.price[2]<0,sort=$('sort').value;
rows.sort((x,y)=>sort==='weight'?y.weight-x.weight:(sort==='flip'?flip(y)-flip(x):0)||Math.abs(shift(y))-Math.abs(shift(x)));
$('hands').innerHTML=rows.map(r=>row(`${names[r.seat]} ${r.hand}${flip(r)?' 反転':''}`,[r.weight,...r.price,shift(r)],false)).join('');$('scroll').scrollTop=0}
$('tree').onchange=change;for(const id of ['sample','sort','seat'])$(id).onchange=display;change()</script></html>'''.replace('PAYLOAD',json.dumps(data,ensure_ascii=False,allow_nan=False))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=SEEDS)
    a=p.parse_args()
    a.out.write_text(page(a.records,a.cases),encoding='utf8')
