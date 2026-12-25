"""Validate simultaneous and frozen comparisons, present actual reach-weighted losses separately."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from ordered_report import validate
from ordered_train import load
from reply_prior import METHODS
from reply_replay import PLAN
from screen import checksum
from transfer_report import check


def collect(root):
    result=[]
    old=load(root/'reply-prior.json')
    scores=load(root/'reply-effect.json')
    samples=[v for group in old.values() for v in group['runs']]
    if len(samples)!=20:
        raise ValueError('wrong screen size')
    for method in METHODS:
        gains=[mean(y for x in r['edits'][method]['gains'] for y in x) for r in samples]
        print(method,sum(y>0 for y in gains),mean(gains))
    for case,(code,seed) in PLAN.items():
        ref=root/(f'centered-{code}-base.json' if code=='A' else f'blind-train-{code}.json')
        src=root/f'reply-{case}.json'
        d=load(src)
        validate(d,seed)
        bank=d['bank']
        if (scores[case]['source']!=checksum(src) or d['source']!=checksum(ref) or d['case']!=case or d['code']!=code
                or bank['eval_seed']!=seed or d['fail']!=check(d,'last') or len({bank['seed'],*(x['learner'] for x in d['training'])})!=3):
            raise ValueError('wrong comparison')
        if bank['profiles']!=[t[k] for t in d['training'] for k in ('source','after')]:
            raise ValueError('incorrect profile order')
        if code!='A':
            previous=load(ref)['bank']
            if any(previous[k]!=bank[k] for k in ('binary','sha256','eval_boards','threads','seed')):
                raise ValueError('different bank')
            for i,t in enumerate(d['training']):
                match,=[row for row in old[f'{code}-True']['runs'] if row['learner']==i and row['mode']==('blinds' if case=='X' else 'all')]
                if any(match['edits']['last'][k]!=t[k] for k in ('source','after','train')):
                    raise ValueError('different screened policy')
        d['effect']=scores[case]['rows']
        for x,y,z in zip(d['effect'],d['paired']['all'],d['paired']['last'],strict=True):
            if (x['learner'],x['draw'])!=(y['learner'],y['draw']) or abs(mean(s['own']+s['rest'] for s in x['seats'])-z['conv']+y['conv'])>1e-6:
                raise ValueError('wrong attribution')
        result.append(d)
    return result


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>後続の応答だけを補う</title>
<style>body{margin:auto;max-width:1120px;padding:16px;font:15px/1.55 system-ui;color:#203948}a{color:#146399}h1{font-size:1.5rem}h2{font-size:1.2rem}section{border-top:1px solid #b8c9d0;margin-top:15px}label{display:inline-block;margin:3px 10px 3px 0}select{font:inherit;padding:3px}p{margin:9px 0}div{overflow:auto}table{border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums;width:100%}td,th{padding:5px 7px;text-align:right;border-bottom:1px solid #d5e1e6}td:first-child,th:first-child{text-align:left}th{background:#ebf4f5}summary{cursor:pointer}details{margin-top:12px}.up{color:#a03610}.down{color:#086a4e}</style>
<a href="./">進捗とLarge</a>　<a href="study101.html">Open後の応答が未成熟な例</a>
<h1>本人の初手を残したまま、後続の判断だけを補う</h1>
<p>学習中にたまった後悔を全期間・最後の約1/4・割引後で比較。3つとも同じ行動を単独で支持したときだけ、最後の1反復に相当する重みを加えます。初手は変更なし。採点ボードは補正に使っていません。</p>
<label>学習 <select id="g"><option value="-1">両方</option><option value="0">1</option><option value="1">2</option></select></label>
<label>評価組 <select id="d"><option value="-1">両組</option><option value="0">1</option><option value="1">2</option></select></label>
<label>固定混合手 <select id="f"><option value="same">同じ学習の通常版</option><option value="other">もう一方の通常版</option></select></label>
<p>単位bb。NashConvとHeldは1人あたり。Open−Foldの絶対差、符号付き平均、席ごとの平均の絶対値を比較。最終2列は同じ学習の通常版の固定手で、負の分にOpen率を掛けた損失と、Foldを選んだときの損失も加えた初手全体の損失。頻度を掛ける前の価格の変化と区別します。</p><main></main>
<script>
const data=DATA,avg=x=>x.reduce((a,b)=>a+b)/x.length,get=x=>document.getElementById(x).value,caption={B:'3人100bb',D:'3人40bb',A:'4人150bb',X:'3人40bb・SBとBB限定で学習した反例'},fmt=(x,y)=>`<td class="${x>y?'up':x<y?'down':''}">${x.toFixed(7)}</td>`;
function render(){let page='';const g=+get('g'),d=+get('d'),other=get('f')==='other';for(const c of data){const selected=x=>(g<0||x.learner===g)&&(d<0||x.draw===c.bank.eval_seed+d),rows=c.effect.filter(selected),train=c.training.filter((_,i)=>g<0||i===g),pair=f=>train.map(f).join(' / '),seats=['BTN','SB','BB','CO'].slice(0,rows[0].seats.length);let ref;
page+=`<section><h2>${caption[c.case]}　<a href="repaired-${c.case}.html" target="_blank" rel="noopener">実レンジ・差分</a></h2><p>学習 ${pair(x=>x.learner)}・${train[0].steps}反復、継続先 ${c.bank.seed}、各${c.bank.eval_boards}ボード。変換 ${pair(x=>(1000*x.seconds).toFixed(1))}ms、学習の1反復平均 ${pair(x=>(1000*x.training/x.steps).toFixed(1))}ms。</p><div><table><tr><th>応答</th><th>NashConv</th><th>Held</th><th>絶対差</th><th>符号</th><th>席別偏り</th><th>Open損失</th><th>初手損失</th></tr>`;
for(const m of ['all','last']){const x=c.paired[m].filter(selected),v=['conv','held','absolute','signed','bias'].map((k,i)=>avg(x.map(t=>(other&&i>=2?t.other:t)[k])));v.push(...['open_loss','loss'].map(k=>avg(rows.map(t=>t.fixed[m][k]))));if(!ref)ref=v;page+=`<tr><td>${m==='all'?'元':'補正'}</td>`+v.map((y,i)=>fmt(y,i===3?y:ref[i])).join('')+'</tr>'}
page+='</table></div><p>全標本で未達の指標：'+(c.fail.join('・')||'なし（この条件のみの判定）')+'</p>';
if(c.case==='X'&&g!==1){const x=rows.filter(v=>v.learner===0);page+=`<p>学習1のK7oはOpen率 ${(100*x[0].fixed.all.k7o).toFixed(6)}%のまま。Open−Foldは ${['all','last'].map(m=>avg(x.map(t=>t.fixed[m].k7o_gap)).toFixed(5)).join(' → ')}bb。</p>`}
page+='<details><summary>逸脱変化を本人の戦略と相手・価格に分ける</summary><p>マイナスが改善。本人だけを変更した効果は、元と補正後の各環境に固定して測った平均。残りは相手やポストフロップの分類・価格の変化。別組の応答は他方のボード組で応答を選んだ場合の差です。</p><div><table><tr><th>席</th><th>本人</th><th>残り</th><th>合計</th><th>別組の応答</th></tr>';
for(let i=0;i<=seats.length;i++){let xs=i===seats.length?rows.flatMap(x=>x.seats):rows.map(x=>x.seats[i]);page+=`<tr><td>${seats[i]||'平均'}</td>`+['own','rest','delta','held'].map(k=>fmt(avg(xs.map(x=>x[k])),0)).join('')+'</tr>'}page+='</table></div></details></section>'}document.querySelector('main').innerHTML=page}document.addEventListener('change',render);render();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    packed=json.dumps(collect(a.records),ensure_ascii=False,separators=(',',':'),allow_nan=False).replace('<',r'\u003c')
    a.output.write_text(HTML.replace('DATA',packed),encoding='utf-8')
