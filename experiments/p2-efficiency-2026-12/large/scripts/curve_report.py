"""Report unilateral screens separately from fully repriced, simultaneous policy changes."""
from argparse import ArgumentParser
import json
from pathlib import Path

import numpy as np

from curve_balance import CODES,MODES
from curve_grade import SEEDS
from ordered_report import validate
from ordered_train import load
from policy_curve import choose,VARIANTS,SCREEN
from screen import checksum
from transfer_report import check


def collect(root):
    path=root/'curve-screen.json'
    s=load(path)
    if s['winner']!=choose(s['results']) or s['winner']!='reinforce':
        raise ValueError('expected the preselected reinforcement rule')
    for code in (*SCREEN,'A2'):
        trial=s['results'][code]
        src='sequence-A2-dense.json' if code=='A2' else f'centered-{code}-base.json'
        if checksum(root/src)!=trial['source']:
            raise ValueError('different fixed-price screens')
        record=load(root/src)
        trial['seeds']=[x['seed'] for x in record['training']]
        for m in VARIANTS:
            a=np.array([v['gain'][m] for v in trial['samples']])
            if a.shape!=(2,2,4 if code.startswith('A') else 3) or a.mean()!=trial['scores'][m]:
                raise ValueError('missing cells in screen')
        for r in trial['samples']:
            if max(r['checks'])>1e-6 or r['balance']>1e-10:
                raise ValueError('failed BR or balance check')
    panels=[]
    for code,seed in SEEDS.items():
        result=load(root/f'curve-{code}.json')
        bank=result['bank']
        if result['source']!=checksum(path) or result['mode']!=s['winner'] or result['code']!=code or seed!=bank['eval_seed']:
            raise ValueError('wrong trial')
        validate(result,seed)
        trains=result['training']
        if (len(trains)!=2 or len({bank['seed'],*(x['seed'] for x in trains)})!=3 or
                [x[k] for x in trains for k in ('before','after')]!=bank['profiles']):
            raise ValueError('different priced files')
        reasons=check(result,'curve')
        if any(x['limit'] is not None and x['seconds']+x['change']['seconds']>x['limit'] for x in trains):
            reasons.append('時間超過')
        if reasons!=result['fail']:
            raise ValueError('different decision')
        panels.append(result)
        print(code,reasons)
    walks=load(root/'curve-walk.json')
    for code in CODES:
        path=root/f'curve-balance-{code}.json'
        extra=load(path)
        bank=extra['bank']
        validate(extra,bank['eval_seed'])
        old=next((x for x in panels if x['code']==code),None)
        if old is not None:
            if (extra['source']!=checksum(root/f'curve-{code}.json')
                    or old['paired']['all']!=extra['paired']['all']
                    or any(bank[k]!=old['bank'][k] for k in ('binary','sha256','seed','eval_seed','eval_boards','threads'))):
                raise ValueError('different balance control')
            for a,b in zip(old['training'],extra['training'],strict=True):
                if any(a[k]!=b[k] for k in ('seed','before','fixed','steps','limit','seconds')):
                    raise ValueError('different training time')
                a['changes']={'curve':a['change'],**b['changes']}
            old['paired'].update(extra['paired'])
            target=old
        else:
            if code!='F' or bank['eval_seed']!=67000 or extra['source'] is not None:
                raise ValueError('not the held-out open size')
            target=extra
            panels.append(target)
        train=extra['training']
        if len({bank['seed'],*(x['seed'] for x in train)})!=3:
            raise ValueError('correlated learning')
        modes=MODES if code=='F' else MODES[1:]
        if bank['profiles']!=[t['before'] if m=='all' else t['changes'][m]['after'] for t in train for m in modes]:
            raise ValueError('priced a different policy')
        for m in MODES[1:]:
            reasons=check(extra,m)
            if any(t['limit'] is not None and t['seconds']+t['changes'][m]['seconds']>t['limit'] for t in train):
                reasons.append('時間超過')
            if reasons!=extra['fail'][m]:
                raise ValueError('different gate')
        target['decisions']=dict(extra['fail'])
        if old is not None:
            target['decisions']['curve']=old['fail']
        z=walks[code]
        if z['source']!=checksum(path) or len(z['learners'])!=2 or any(set(x)!=set(target['paired']) for x in z['learners']):
            raise ValueError('wrong walk data')
        for x in z['learners']:
            for side in ('same','other'):
                if abs(x['redistribute'][side]['frequency']-x['all'][side]['frequency'])>1e-12:
                    raise ValueError('unblocked fold rates changed')
        target['walk']=z
        print(code,target['decisions'])
    return dict(screen=s['results'],panels=panels)


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>平均戦略からの追加学習なしの補正</title><style>
body{font:15px/1.6 system-ui;color:#213949;max-width:1080px;margin:auto;padding:16px}a{color:#1561a0}p{margin:.6em 0}h1{font-size:1.5rem}h2{font-size:1.26rem}h3{font-size:1.1rem}select{font:inherit;padding:3px}label{display:inline-block;margin:3px 15px 3px 0}summary{cursor:pointer}section{border-top:1px solid #acbdc4}table{border-collapse:collapse;width:100%;white-space:nowrap;font-variant-numeric:tabular-nums}div{overflow:auto}th,td{padding:5px 7px;text-align:right;border-bottom:1px solid #d3e0e4}th:first-child,td:first-child{text-align:left}th{background:#eef5f7}.win{color:#086955}.loss{color:#a13320}small{color:#516474}
</style><a href="./">進捗とLarge</a>　<a href="study89.html">更新則の比較</a>
<h1>手ごとの行動頻度を少し強調する</h1>
<p>学習が終わった平均戦略だけを使い、すでに多い行動に確率を移します。行動の削除や採点EVの参照はありません。複数アクションでも各行動の確率 p に p × (p − その手の全行動の確率の二乗和) / 2 を加算します。</p>
<label>学習 <select id="learner"><option value="-1">両方</option><option value="0">1</option><option value="1">2</option></select></label>
<label>評価ボード <select id="draw"><option value="-1">両方</option><option value="0">1</option><option value="1">2</option></select></label>
<h2>本人だけが変更した場合：EV増加がプラスなら有利</h2>
<p>他席と継続の価格・分類を固定した、本人の収支変化の全席平均（bb）。これは全員変更後の逸脱ではありません。選定3条件のうち最も小さい平均利得が最大になった「強調」を選び、学習を変えた4人と別の木で検査。逆方向は比較専用。</p>
<div id="screen"></div><small>配分型は変更前の各地点の自分の手の重みで行動ごとの総量を保持。最終判断型はその席が再び行動しない地点だけを変更。</small>
<h2>全員が変更した場合：逸脱・誤差が小さいほど良い</h2>
<p>全員を同時に変更し、手札分類を含めて新しいボードで再評価。NashConvとHeldは1人あたり。混合は通常の規定回数の終点でOpenが10〜90%の手。符号はOpen−Fold、偏りは席ごとの符号平均の絶対値を加重平均。4人は24秒内、3人は同じ反復数に変換時間を追加した検査です。</p>
<p>「半分」は強調の係数だけ半減。「配分型」は同じ係数で、各行動対の間で動かす確率の平均を差し引きます。3人100bb・2.5bb Openはこの比較から追加。判定は画面での絞り込みに関係なく2学習・2組のボードと両方の固定方法で行います。</p>
<label>固定する手 <select id="fixed"><option value="same">同じ学習の通常版</option><option value="other">別学習の通常版</option></select></label><main></main><script>
const data=DATA,names={A:'4人150bb',B:'3人100bb',D:'3人40bb',A2:'4人150bb・新学習',E:'3人200bb・0.5/1',I:'3人80bb・1/1/1',F:'3人100bb・2.5bb Open・75% bet'},labels={all:'通常',curve:'強調',half:'半分',redistribute:'配分型'},avg=a=>a.reduce((s,x)=>s+x,0)/a.length,get=k=>document.getElementById(k).value;
function cell(v,better){return `<td class="${better>0?'win':better<0?'loss':''}">${v.toFixed(6)}</td>`}
function render(){let g=+get('learner'),d=+get('draw'),other=get('fixed')==='other',h='<table><tr><th>条件</th><th>学習seed</th><th>強調</th><th>配分型</th><th>最終判断型</th><th>逆方向</th></tr>';
for(const [code,r] of Object.entries(data.screen)){h+=`<tr><td>${names[code]}</td><td>${r.seeds.filter((_,i)=>g<0||g===i).join(' / ')}</td>`;for(const m of ['reinforce','redistribute','terminal','reverse']){const a=r.samples.filter((_,i)=>g<0||g===i).flatMap(x=>x.gain[m].filter((_,j)=>d<0||d===j).flat()),v=avg(a);h+=cell(v,v)}h+='</tr>'}
document.getElementById('screen').innerHTML=h+'</table>';h='';
for(const r of data.panels){const t=r.training.filter((_,i)=>g<0||g===i),modes=Object.keys(labels).filter(m=>m in r.paired),walk=r.walk.learners.filter((_,i)=>g<0||i===g),side=get('fixed');let ref,base,detail='';
h+=`<section><h3>${names[r.code]} ｜ ${t.map(x=>x.steps).join(' / ')}反復</h3><p><a href="balance-${r.code}.html" rel="noopener" target="_blank">比較レンジ</a>　学習 ${t.map(x=>x.seed).join(' / ')}　継続先 ${r.bank.seed}　評価 ${r.bank.eval_boards}ボードずつ</p><div><table><tr><th>方式</th><th>秒</th><th>NashConv</th><th>Held</th><th>固定絶対差</th><th>符号</th><th>席別偏り</th></tr>`;
for(const m of modes){const rows=r.paired[m].filter(x=>(g<0||g===x.learner)&&(d<0||x.draw===r.bank.eval_seed+d));const a=['conv','held','absolute','signed','bias'].map((k,j)=>avg(rows.map(x=>(j>=2&&other?x.other:x)[k])));if(!ref)ref=a;h+=`<tr><td>${labels[m]}</td><td>${t.map(x=>(x.seconds+(m==='all'?0:x.changes[m].seconds)).toFixed(4)).join(' / ')}</td>`+a.map((x,i)=>cell(x,i===3?Math.abs(ref[i])-Math.abs(x):ref[i]-x)).join('')+'</tr>';
const p=avg(walk.map(x=>x[m][side].physical)),q=avg(walk.map(x=>x[m][side].frequency));if(!base)base=[p,q];const money=(p-base[0])*r.walk.pot;
detail+=`<tr><td>${labels[m]}</td><td>${(p*100).toFixed(4)}%</td>`+[r.walk.pot*(q-base[1]),money,a[3]-ref[3],a[3]-ref[3]-money].map(x=>`<td>${x.toFixed(6)}</td>`).join('')+'</tr>'}
h+='</table></div><p>'+modes.slice(1).map(m=>labels[m]+'：'+(r.decisions[m].length?'未達（'+r.decisions[m].join('・')+'）':r.code==='A2'?'時間内で精度基準を満たす':'同反復で精度基準を満たす。同時間は未判定')).join(' ／ ')+'</p>';
h+=`<details><summary>Open後に全員がFoldする確率と収支変化</summary><p>手札の重複を除き、先にFoldした席の影響も含む条件付き確率。金額は通常との差（bb）。即時分は確率差×${r.walk.pot}bbで、SBではFoldなら失うブラインドも含めます。独立近似は手札の重複を無視した場合。残差には抵抗された後の収支変化や評価モデルとの差も含み、因果の内訳とは限りません。</p><div><table><tr><th>方式</th><th>全員Fold</th><th>独立近似</th><th>即時分</th><th>符号差</th><th>残差</th></tr>${detail}</table></div></details></section>`}
document.querySelector('main').innerHTML=h}
document.addEventListener('change',render);render();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    packed=json.dumps(collect(a.root),allow_nan=False,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    a.output.write_text(PAGE.replace('DATA',packed),encoding='utf-8')
