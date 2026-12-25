"""Validate the multiway replays and expose which hand selection changed the verdict."""
import argparse
import json
from pathlib import Path

from balance_deep import PLANS
from ordered_report import validate
from ordered_train import load
from screen import checksum
from transfer_report import check


def collect(root):
    cohorts=load(root/'balance-cohorts.json')
    docs=[]
    for code,(_,_,game,steps,seed) in PLANS.items():
        path=root/f'balance-deep-{code}.json'
        d=load(path)
        t=d['training']
        bank=d['bank']
        if (bank['eval_seed']!=seed or len(t)!=2 or len({bank['seed'],*(r['seed'] for r in t)})!=3 or
                bank['profiles']!=[r[k] for r in t for k in ('before','after')] or d['code']!=code or
                any(r['steps']!=steps or r['change']['largest_shift']>1e-10 or
                    r['change']['changed']!=r['change']['total'] for r in t)):
            raise ValueError('unmatched plan')
        validate(d,seed)
        if check(d,'adjusted')!=d['fail']:
            raise ValueError('wrong verdict')
        for series in d['paired'].values():
            for r in series:
                if (len(r['gains'])!=game.seats or len(r['seat'])!=game.seats-(1 if game.bb>1 else 2) or
                        abs(sum(r['gains'].values())/game.seats-r['conv'])>1e-9):
                    raise ValueError('different number of positions')
        if code=='G':
            oracle=load(root/'balance-six-oracle.json')
            if (any(bank[k]!=oracle[k] for k in ('binary','sha256','eval_boards','threads')) or
                    oracle['profiles']!=[t[0]['before']] or oracle['eval_seed']==seed or
                    set(oracle['checks'])!={f"control0-all-{oracle['eval_seed']+i}.jsonl.zst" for i in (0,1)}):
                raise ValueError('unverified six-seat evaluator')
        else:
            flow=load(root/f'sequence-balance-{code}.json')
            validate(flow,seed)
            pair={k:{'flow':flow[k]['flow'],'all':flow[k]['adjusted']} for k in ('paired','summary')}
            if (flow['source']!=checksum(path) or flow['fail']!=check(flow,'flow') or
                    flow['against_adjusted']!=check(pair,'flow') or
                    any(flow['bank'][k]!=bank[k] for k in ('binary','sha256','eval_boards','threads','eval_seed')) or
                    any(flow['paired'][k]!=d['paired'][k] for k in ('all','adjusted')) or
                    [r['after_profile'] for r in flow['changes']]!=flow['bank']['profiles'] or
                    any(r['after']>1e-9 or r['visits']<1 for r in flow['changes'])):
                raise ValueError('wrong sequence comparison')
            d['paired']['flow']=flow['paired']['flow']
            d['flow']=dict(changes=flow['changes'],fail=flow['fail'],against=flow['against_adjusted'])
        if code in ('A','B'):
            x=cohorts[code]
            prev=root/f'balance-clock-{code}-long.json'
            if x['clock']!=checksum(prev) or x['endpoint']!=checksum(path):
                raise ValueError('different fixed-cohort study')
            if {(r['horizon'],r['population']) for r in x['samples']}!={(h,p) for h in ('clock','endpoint') for p in x['steps']}:
                raise ValueError('incomplete cohort comparisons')
            for case in x['samples']:
                src=load(prev) if case['horizon']=='clock' else d
                if check(dict(paired=src['paired'],summary=case['summary']),'adjusted')!=case['fail']:
                    raise ValueError('bad cohort verdict')
                for mode,s in case['summary'].items():
                    ref=src['summary'][mode]
                    anchor='original' if case['horizon']=='clock' else 'endpoint'
                    keys=s if case['population']==anchor else ('conv','held')
                    if any(s[k]!=ref[k] for k in keys):
                        raise ValueError('different price or reference group')
        print(code,d['fail'])
        docs.append(d)
    return dict(docs=docs,cohorts=cohorts)


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>6人と長期学習・固定手の選び方</title>
<style>
body{font:15px/1.6 system-ui;color:#213949;max-width:1060px;margin:auto;padding:16px}a{color:#1561a0}p{margin:.65em 0}h1{font-size:1.53rem}h2{font-size:1.2rem}select{font:inherit;padding:3px}label{display:inline-block;margin:3px 12px 3px 0}section{border-top:1px solid #acbdc4}div{overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{padding:5px 7px;text-align:right;border-bottom:1px solid #d3e0e4}th:first-child,td:first-child{text-align:left}th{background:#eef5f7}.win{color:#086955}.loss{color:#a13320}summary{cursor:pointer}details{margin:.6em 0 1.2em}small{color:#516474}
</style><a href="./">進捗とLarge</a>　<a href="study95.html">時間枠の比較</a>　<a href="#mix">固定手の入れ替えへ</a>
<h1>6人と長期学習で配分補正を試す</h1>
<p>各判断で元の自分の手の分布を使い、行動総量を維持してハンド配分だけ変更。両方の学習で通常版と補正版を、別学習の継続戦略と新しいボードで評価しました。反復数は同一。補正時間を追加しており、等時間の比較ではありません。</p>
<p>6人は32回・評価8ボードずつでUTGの固定手が2クラスだけの診断です。8人の解ではありません。長期の3・4人については、終点でも混合している手を通常版から選んで比較します。</p>
<p>3・4人では、本人に手番が戻った時点で、先の補正により持ち手の構成が変わる影響も補う「経路保存」を追加。カード除去を考慮する前の、自分の行動列ごとの総量を元に戻します。</p>
<label>学習 <select id="learner"><option value="-1">両方</option><option value="0">1</option><option value="1">2</option></select></label>
<label>ボード <select id="draw"><option value="-1">両方</option><option value="0">1組目</option><option value="1">2組目</option></select></label>
<label>固定手 <select id="fixed"><option value="same">同じ学習の通常版</option><option value="other">別学習の通常版</option></select></label>
<p>単位bb。NashConv・Heldは1人あたり。Heldは別標本での応答評価で負にもなります。絶対差はOpen−Foldの絶対値、偏りは席ごとの符号平均の絶対値を加重平均。判定は両学習の逸脱が各々減り、全体平均のHeldと両方の固定手で絶対差・偏りが悪化しないこと。</p>
<main></main><section id="mix"><h2>戦略と価格を固定し、測る手だけを変えた場合</h2>
<p>以下は両学習・両ボード組の平均で、上の選択には連動しません。同じ採点時点の3行では、どの時点の通常戦略から10～90%の混合手と重みを選んだかだけが異なります。後の混合手を使った行は事後診断です。</p><p>数値は配分型−通常。マイナスは改善、プラスは悪化。別学習は混合手と重みだけをもう一方から取得します。</p><article></article></section>
<script>
const {docs,cohorts}=DATA, titles={G:'6人150bb Ante',B:'3人100bb 通常ブラインド',U:'3人150bb Ante',A:'4人150bb Ante ①',V:'4人150bb Ante ②'},pos=['BTN','SB','BB','UTG','HJ','CO'],get=id=>document.getElementById(id).value,avg=a=>a.reduce((a,b)=>a+b,0)/a.length;
const cell=(x,ref=0)=>`<td class="${x>ref?'loss':x<ref?'win':''}">${x.toFixed(6)}</td>`,head=items=>'<div><table><tr>'+items.map(x=>`<th>${x}</th>`).join('')+'</tr>',end='</table></div>', show=a=>a.join(' / '),runs=a=>a[0]===a[1]?a[0]:show(a);
function render(){const g=+get('learner'),d=+get('draw'),other=get('fixed')==='other';let h='';
for(const r of docs){const t=r.training.filter((x,i)=>g<0||i===g),seat=s=>+s===3&&r.code!=='G'?'CO':pos[s],part=x=>other?x.other:x;
const [a,b]=['all','adjusted'].map(m=>r.paired[m].filter(x=>(g<0||x.learner===g)&&(d<0||x.draw===r.bank.eval_seed+d)));
h+=`<section><h2>${titles[r.code]} ｜ ${t[0].steps}反復　<a href="deep-${r.code}.html" target="_blank" rel="noopener">実レンジ・差分</a></h2><p>学習 ${show(t.map(x=>x.seed))}　継続先 ${r.bank.seed}　評価 ${r.bank.eval_boards}ボードずつ　補正 ${show(t.map(x=>(x.change.seconds*1000).toFixed(2)))}ms</p>`;
h+=head(['方式','NashConv','Held','固定絶対差','符号','席別偏り']);let ref;
const series=[a,b];if(r.flow)series.push(r.paired.flow.filter(x=>(g<0||x.learner===g)&&(d<0||x.draw===r.bank.eval_seed+d)));
for(const [idx,rows] of series.entries()){const v=['conv','held','absolute','signed','bias'].map((k,i)=>avg(rows.map(x=>(i<2?x:part(x))[k])));if(!idx)ref=v;h+=`<tr><td>${['通常','配分型','経路保存'][idx]}</td>`+v.map((x,j)=>j===3?`<td>${x.toFixed(6)}</td>`:cell(x,ref[j])).join('')+'</tr>'}
const verdict=a=>a.length?'未達（'+a.join('・')+'）':'通過';
h+=end+'<p>配分型の全標本の判定：'+verdict(r.fail)+'</p>';
if(r.flow){const changes=r.flow.changes.filter((x,i)=>g<0||g===i);h+=`<p>経路保存 ${show(changes.map(x=>(1000*x.seconds).toFixed(2)))}ms。総量の最大ずれ（コンボ）：配分型 ${show(changes.map(x=>x.before.toFixed(4)))} → 経路保存 ${show(changes.map(x=>x.after.toExponential(1)))}。</p><p>経路保存の全標本の判定　対通常：${verdict(r.flow.fail)} ／ 対配分型：${verdict(r.flow.against)}</p>`}
h+='<details><summary>通常と配分型：各席の逸脱と固定手の価格</summary>'+head(['席','逸脱','配分型','固定クラス数','絶対差','配分型','符号','配分型']);
for(const s in a[0].gains){const gain=rows=>avg(rows.map(x=>x.gains[s])),price=(rows,k)=>avg(rows.map(x=>part(x).seat[s][k]));h+=`<tr><td>${seat(s)}</td><td>${gain(a).toFixed(6)}</td>`+cell(gain(b),gain(a));
if(part(a[0]).seat[s])h+=`<td>${show(a.filter((x,i)=>!i||x.learner!==a[i-1].learner).map(x=>part(x).seat[s].classes.length))}</td><td>${price(a,'absolute').toFixed(6)}</td>`+cell(price(b,'absolute'),price(a,'absolute'))+`<td>${price(a,'signed').toFixed(6)}</td><td>${price(b,'signed').toFixed(6)}</td>`;else h+='<td colspan="5">RFI評価外</td>';h+='</tr>'}
h+=end+'</details></section>'}document.querySelector('main').innerHTML=h}
let html='';for(const code of ['B','A']){const c=cohorts[code];html+=`<h2>${titles[code]}</h2>`+head(['採点時点','手の選定時点','絶対差','偏り','別学習の絶対差','別学習の偏り','判定']);
for(const s of c.samples){html+=`<tr><td>${runs(c.steps[s.horizon])}回</td><td>${runs(c.steps[s.population])}回</td>`+['absolute','bias','other_abs','other_bias'].map(k=>cell(s.summary.adjusted[k]-s.summary.all[k])).join('')+`<td>${s.fail.length?'未達':'通過'}</td></tr>`}
html+=end+'<p>固定するクラス数：'+Object.keys(c.steps).map(k=>`${runs(c.steps[k])}回：`+Object.keys(c.counts[k][0]).map(s=>(s==='3'?'CO':pos[s])+' '+show(c.counts[k].map(y=>y[s]))).join('、')).join(' ｜ ')+'</p>'}
document.querySelector('article').innerHTML=html;document.addEventListener('change',render);render();</script></html>'''


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    packed=json.dumps(collect(args.root),allow_nan=False,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    args.output.write_text(HTML.replace('DATA',packed),encoding='utf-8')
