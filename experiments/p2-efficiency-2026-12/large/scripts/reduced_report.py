"""Display independently repriced responses with and without retrospective regret windows."""
from argparse import ArgumentParser
import json
from pathlib import Path

from ordered_report import validate
from ordered_train import load
from reduced_reply import CASES,FRESH,MODES,REDUCED
from reply_replay import PLAN
from screen import checksum
from transfer_report import check


def collect(root):
    items=[]
    for c in CASES:
        fresh=c in FRESH
        src=root/f'reduced-reply-{c}.json'
        d=load(src)
        ref=root/(f'reply-match-{c}.json' if fresh else f'native-reply-{c}.json')
        prior=load(ref)
        seed=FRESH[c] if fresh else PLAN[c][1]
        validate(d,seed)
        bank=d['bank']
        if (d['case']!=c or d['source']!=checksum(ref) or d['fail']!={m:check(d,m) for m in MODES[1:]} or
                len({bank['seed'],*(x['seed'] for x in d['training'])})!=3 or bank['eval_seed']!=seed or
                any(bank[k]!=prior['bank'][k] for k in ('seed','sha256','binary','eval_boards','threads'))):
            raise ValueError('unpaired training or prices')
        hashes=[]
        for t,old in zip(d['training'],prior['training'],strict=True):
            if (t['seed']!=old['learner' if fresh else 'seed'] or t['steps']!=old['steps'] or
                    t['source']!=(old['fixed'] if fresh else old['sha256']['pf-all.json']) or
                    t['final_state']!=(old['first']['train'] if fresh else old['sha256']['training.jsonl.zst'])):
                raise ValueError('different learning state')
            if fresh:
                hashes.append(t['source'])
            for m in MODES[1:] if fresh else REDUCED:
                x=t['edits'][m]
                if x['source']!=t['source'] or not 0<x['changed']<=x['rows'] or not 0<x['retained']<=x['proposed'] or x['local']>1e-10:
                    raise ValueError('unbalanced or inactive')
                hashes.append(x['after'])
        if hashes!=bank['profiles']:
            raise ValueError('priced different strategies')
        if not fresh:
            proof=load(root/f'reduced-reply-{c}-proof.json')
            original=prior['training'][0]
            if (proof['case']!=c or proof['source']!=checksum(src) or proof['seed']!=original['seed'] or
                    proof['sha256']!={k:v for k,v in original['sha256'].items() if k!='training.jsonl.zst'} or
                    any(prior['paired'][m]!=d['paired'][m] for m in ('all','four')) or
                    any(not (0<=x['error']<=1e-10 and x['seconds']>0 and x['save']>0) for x in proof['native'].values())):
                raise ValueError('solver path or control differs')
            d['proof']=proof
        items.append(d)
        print(c,[(m,round((1-d['summary'][m]['conv']/d['summary']['all']['conv'])*100,4),d['fail'][m]) for m in REDUCED])
    return items


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>追加履歴なしの相殺</title>
<style>body{max-width:1120px;margin:auto;padding:14px;color:#193945;font:15px/1.55 system-ui}h1{font-size:1.5rem}h2{font-size:1.18rem}a{color:#076396}label{display:inline-block;margin:4px 15px 5px 0}select{font:inherit;padding:3px}section{border-top:1px solid #bacbd2;margin-top:16px}p{margin:.55rem 0}div{overflow:auto}table{white-space:nowrap;border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}th,td{border-bottom:1px solid #d2dfe1;padding:5px 8px;text-align:right}th{background:#edf5f6}th:first-child,td:first-child{text-align:left}.better{color:#0a6955}.worse{color:#983114}summary{cursor:pointer}details{margin-top:10px}</style>
<a href="./">進捗とLarge</a>　<a href="study104.html">履歴を使う場合</a>
<h1>最終時点の後悔だけで応答を補正できるか</h1>
<p>相殺の重みは全て最終反復の4倍。本人の初手は固定し、本人が再行動する時に逆向きの移動を組み合わせます。履歴ありは全期間・最後の4分の1・最終割引後で一致した行動、単独最大は最終割引後だけで1位の行動、正が1つはさらに正の行動が1つしかない手に限定。</p>
<label>採点 <select id="phase"><option value="all">全て</option><option value="new">未使用ボード</option><option value="old">前回のボード</option></select></label>
<label>学習 <select id="group"><option value="-1">両方</option><option value="0">1</option><option value="1">2</option></select></label>
<label>ボード <select id="draw"><option value="-1">両組</option><option value="0">1</option><option value="1">2</option></select></label>
<label>固定手 <select id="hand"><option value="same">同じ学習の元</option><option value="other">別学習の元</option></select></label>
<label>比較先 <select id="ref"><option value="all">元</option><option value="four">履歴あり</option></select></label>
<p>単位bb。NashConvとHeldは1人あたり。固定絶対差はOpen−Foldの絶対値、偏りは席別の符号付き平均の絶対値。選択した比較先より低い値は緑、高い値は赤（符号を除く）。</p><main></main>
<script>const items=DATA,title={B:'3人100bb',D:'3人40bb',A:'4人150bb',C:'3人100bb・レーキなし',E:'3人200bb',V:'4人150bb・別学習'},label={all:'元',four:'履歴あり',max:'単独最大',pure:'正が1つ'},val=id=>document.getElementById(id).value,avg=v=>v.reduce((a,b)=>a+b)/v.length;
function show(){const phase=val('phase'),g=+val('group'),j=+val('draw'),other=val('hand')==='other';let html='';for(const x of items){const fresh=!x.proof;if(phase==='new'&&!fresh||phase==='old'&&fresh)continue;const learners=x.training.filter((_,i)=>g<0||i===g);const calc=m=>{const p=x.paired[m].filter(t=>(g<0||g===t.learner)&&(j<0||x.bank.eval_seed+j===t.draw));return ['conv','held','absolute','signed','bias'].map((k,i)=>avg(p.map(t=>(i>=2&&other?t.other:t)[k])))};
html+=`<section><h2>${fresh?'未使用ボード':'前回と同じボード'} ｜ ${title[x.case]}　<a target="_blank" rel="noopener" href="reduced-${x.case}.html">実レンジと差分</a></h2><p>学習 ${learners.map(t=>t.seed).join(' / ')}・${learners[0].steps}反復、継続先 ${x.bank.seed}、各${x.bank.eval_boards}ボード。</p><div><table><tr><th>方式</th><th>NashConv</th><th>Held</th><th>固定絶対差</th><th>符号</th><th>偏り</th></tr>`;
const ref=calc(val('ref'));for(const [m,name] of Object.entries(label)){const vs=calc(m);html+=`<tr><td>${name}</td>`+vs.map((v,i)=>`<td class="${i===3||v===ref[i]?'':v<ref[i]?'better':'worse'}">${v.toFixed(7)}</td>`).join('')+'</tr>'}html+='</table></div><details><summary>元に対して未達の指標・変更量・計算時間</summary>';for(const [m,fail] of Object.entries(x.fail)){html+=`<p>${label[m]}（全組）：${fail.join('・')||'未達なし'}</p>`}for(const k of ['max','pure']){const t=x.proof?.native[k];html+=`<p>${label[k]}：変更した手番×手は ${learners.map(r=>r.edits[k].changed).join(' / ')} 件。`+(t?`学習1で履歴なしの実装を検算。計算 ${(t.seconds*1000).toFixed(3)}ms、保存 ${(t.save*1000).toFixed(3)}ms。最大確率差 ${t.error.toExponential(2)}。`:'保存済みの最終後悔から再構成。')+'</p>'}html+='</details></section>'}document.querySelector('main').innerHTML=html}document.addEventListener('change',show);show()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    contents=json.dumps(collect(args.records),ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c')
    args.output.write_text(HTML.replace('DATA',contents),encoding='utf-8')
