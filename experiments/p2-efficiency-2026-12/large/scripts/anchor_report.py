"""Render the fixed-profile estimator comparison separately from the strategy study."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from anchor_score import ESTIMATORS
from compare import CLASSES
from ordered_train import load
from screen import checksum


def collect(root):
    trace=load(root/'bb-trace.json')
    panels=[]
    for code in ('G','B','U'):
        d=load(root/f'anchor-{code}.json')
        previous=root/f'balance-deep-{code}.json'
        ref=load(previous)
        bank=d['bank']
        if (d['source']!=checksum(previous) or d['code']!=code or
                any(bank[k]!=ref['bank'][k] for k in ('eval_seed','eval_boards','sha256','threads')) or
                bank['profiles']!=ref['bank']['profiles'][:2 if code=='G' else 4]):
            raise ValueError('different input or continuation')
        if len(d['results'])!=len(bank['profiles'])*2:
            raise ValueError('incomplete pricing')
        for i,r in enumerate(d['results']):
            s=r['estimates']
            if (set(s)!=set(ESTIMATORS) or r['draw']!=bank['eval_seed']+i%2 or r['learner']!=i//4 or
                    r['profile']!=('all' if i%4<2 else 'adjusted')):
                raise ValueError('different fit order or board')
            baseline=ref['paired'][r['profile']][r['learner']*2+i%2]
            if any(abs(baseline[k]-s['lab'][k])>1e-10 for k in ('conv','held','absolute','bias','signed')):
                raise ValueError('different reference score')
            for m in s.values():
                if any(abs(m[k]-mean(x[z] for x in m['seats']))>1e-10 for k,z in [('conv','gain'),('held','held')]):
                    raise ValueError('inconsistent seat scores')
                for seat in m['seats']:
                    peak=seat['peak']
                    if peak and abs(peak['correction']+peak['slope']*(peak['mean']-peak['target']))>1e-6*max(1,abs(peak['correction'])):
                        raise ValueError('not the stored extrapolation')
            if code=='G' and abs(s['lab']['seats'][2]['gain']-trace['checks'][i//2]['br'][i%2])>1e-6:
                raise ValueError('different BB reconstruction')
        panels.append(d)
    for i,r in enumerate(trace['cases']):
        diff=trace['checks'][1]['br'][i]-trace['checks'][0]['br'][i]
        if abs(diff-r['totals']['change'])>1e-9 or abs(diff-sum(t['change'] for t in r['paths']))>1e-9:
            raise ValueError('BB branches do not sum')
    population=load(root/'anchor-population.json')
    for x,y in zip(population['cases'],load(root/'board-fit.json')['cases'],strict=True):
        if x['source']!=y['source'] or x['subset']!=y['subset'] or any(
                abs(x['scores'][n]['current'][k]-v)>1e-11 for n,t in y['scores'].items() for k,v in t['fit'].items()):
            raise ValueError('different finite-population reference')
    return dict(trace=trace,panels=panels,pop=population['cases'],hands=CLASSES)


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>6人BBと少数ボード時の採点</title>
<style>body{font:15px/1.6 system-ui;color:#213949;max-width:1080px;margin:auto;padding:16px}a{color:#1561a0}h1{font-size:1.5rem}h2{font-size:1.25rem}p{margin:.65em 0}select{font:inherit;padding:3px}section{border-top:1px solid #acbdc4;margin-top:15px}div{overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{padding:5px 7px;text-align:right;border-bottom:1px solid #d3e0e4}th:first-child,td:first-child{text-align:left}th{background:#eef5f7}summary{cursor:pointer}details{margin:.6em 0 1em}.bad{color:#ae401e}</style>
<a href="./">進捗とLarge</a>　<a href="study96.html">前回の比較とレンジ</a>　<a href="#fits">採点式</a>　<a href="#population">既知の平均に対する検査</a>
<h1>6人BBの逸脱はなぜ増えたか</h1>
<p>6人150bb・学習1603・継続先1623。通常から配分型に変えたとき、BBの逸脱が増えた組と減った組。各8ボードです。補正された戦略自体と、相手や評価価格が変わった影響を切り分けます。</p>
<p>「本人のみ」は通常版の価格を固定し、BBだけ配分型でプレイした場合の逸脱の変化。「別組の応答」は別の8ボードで選んだ最適応答をそのまま当該組で採点した利得の変化です。単位bb。マイナスは低下。</p>
<div id="branch"></div><label>手の内訳 <select id="sample"><option value="0">69000</option><option value="1">69001</option></select></label><div id="top"></div>
<p>配分型の行動EVは本人の後続を平均戦略でプレイした値。寄与は後続も最適化し、手の確率と到達を含む逸脱の差です。先頭の5行動はUTG・HJ・CO・BTN・SBの順。</p>
<section id="fits"><h2>同じ戦略で採点式だけを変える</h2>
<p>旧研究式、現行の小分散条件、既知平均に仮の観測を1点足した式、傾き1固定を比較。6人は学習1603のみ、3人は2学習。判定した手・ボード・継続先は同じです。推定値が下がること自体は戦略の改善ではありません。</p>
<label>戦略 <select id="profile"><option value="all">通常</option><option value="adjusted">配分型</option></select></label>　<label>ボード組 <select id="draw"><option value="-1">両方</option><option value="0">1組目</option><option value="1">2組目</option></select></label>
<p>NashConvとHeldは1人あたり、固定手は通常版の10〜90%混合。右の2列は全判断の行動EVの最大絶対値と、絶対値が人数×150bbを超えた行動の合計数（3人100bbでも同じ緩い検出基準）。</p><main></main></section>
<section id="population"><h2>母平均が分かるHUで推定誤差を確認</h2><p>保存した256ボードを母集団として、既知のチェックダウン平均だけを各式に与え、64回分割。BBがSBのレイズにCallする2つの固定戦略。RMSEは追加プレイの差額の母平均に対する誤差、選択損はCall/Foldを誤った損失です。ボードは2例で共通。実戦の正解や本番の逸脱ではありません。</p>
<label>指標 <select id="metric"><option value="rmse">RMSE</option><option value="loss">選択損</option><option value="bias_rms">偏りの二乗平均平方根</option></select></label><div id="accuracy"></div></section>
<script>
const {trace,panels,pop,hands}=DATA,methods={lab:'旧研究式',current:'現行条件',anchor:'既知平均1点',unit:'傾き1',leverage:'既存のクラス共有'},get=id=>document.getElementById(id),avg=a=>a.reduce((s,x)=>s+x,0)/a.length,fmt=x=>x.toFixed(6),table=(titles,rows)=>'<table><tr>'+titles.map(t=>`<th>${t}</th>`).join('')+'</tr>'+rows.map(r=>'<tr>'+r.map(v=>`<td>${v}</td>`).join('')+'</tr>').join('')+'</table>',short=x=>x==='fold'?'F':x==='check'?'X':x.replace('raise-to:','R').replace('call:','C');
get('branch').innerHTML=table(['組','BB逸脱の変化','本人のみ','残り','別組の応答'],trace.cases.map(({draw,totals:z})=>[draw,...[z.change,z.own,z.change-z.own,z.cross].map(fmt)]));
function show(){const r=trace.cases[+get('sample').value];get('top').innerHTML=table(['BBまでの行動','手','寄与','最適応答','その行動のEV','別組でのEV','別組の最適応答'],r.hands.map(t=>{const b=t.views[1],j=t.actions.indexOf(b.choice);return [t.path.map(short).join(' '),t.hand,fmt(t.change),short(b.choice),b.ev[j].toFixed(2),b.other_ev[j].toFixed(2),short(b.other_choice)]}));
let h='';for(const p of panels){const d=+get('draw').value,rows=p.results.filter(x=>x.profile===get('profile').value&&(d<0||x.draw===p.bank.eval_seed+d));h+=`<h2>${{G:'6人150bb',B:'3人100bb',U:'3人150bb'}[p.code]} ｜ ${p.bank.eval_boards}ボードずつ　<a href="deep-${p.code}.html" target="_blank" rel="noopener">実レンジ</a></h2><div>`+table(['式','NashConv','Held','固定絶対差','符号','席別偏り','最大絶対値','超過数'],['lab','current','anchor','unit'].map(k=>{const q=rows.map(x=>x.estimates[k]);return [methods[k],...['conv','held','absolute','signed','bias'].map(f=>fmt(avg(q.map(v=>v[f])))),Math.max(...q.map(v=>v.worst)).toFixed(2),q.reduce((a,v)=>a+v.outside,0)]}))+'</div>';
if(p.code==='G')h+='<details><summary>BBで補正幅が最大のHU地点（各組・各式で別に抽出）</summary><div>'+table(['組・式','行動列','手','既知平均','標本平均','標準偏差','傾き','補正分'],rows.flatMap(x=>['lab','current','anchor'].map(k=>{const z=x.estimates[k].seats[2].peak;return [x.draw+' '+methods[k],z.path.map(short).join(' '),hands[z.class],...[z.target,z.mean,z.deviation,z.slope,z.correction].map(fmt)]})))+'</div></details>'}
document.querySelector('main').innerHTML=h;
const f=get('metric').value;get('accuracy').innerHTML=table(['例','枚数',...['current','anchor','unit','leverage'].map(k=>methods[k])],pop.flatMap((p,i)=>Object.entries(p.scores).map(([n,values])=>[i+1,n,...['current','anchor','unit','leverage'].map(k=>fmt(values[k][f]))])))}document.addEventListener('change',show);show();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    packed=json.dumps(collect(args.root),ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c')
    args.output.write_text(PAGE.replace('DATA',packed),encoding='utf-8')
