"""Validate both first-choice exchanges against the archived long-horizon learners."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import median

from long_exchange import MODES,NEW,ORDER,plan
from ordered_report import validate
from ordered_train import load
from screen import checksum


def wins(data,before,after):
    pairs=[(x,y) for z in data.values() for x,y in zip(z['paired'][before],z['paired'][after],strict=True)]
    return [sum(y[k]<x[k] for x,y in pairs) for k in ('conv','held','absolute','bias')]+[
        sum(y['other'][k]<x['other'][k] for x,y in pairs) for k in ('absolute','bias')]


def check(records):
    data={}
    for c in ORDER:
        z=load(records/f'long-exchange-{c}.json')
        p=records/f'pure-horizon-{c}.json'
        ref=load(p)
        validate(z,plan(c)[-1])
        if (z['case']!=c or z['source']!=checksum(p) or z['paired'].keys()!=set(MODES) or
                z['bank']['profiles']!=[t[k]['sha'] for t in z['training'] for k in NEW] or
                any(ref['paired'][k]!=z['paired'][k] for k in MODES[:2])):
            raise ValueError('different controls')
        for a,b in zip(z['training'],ref['training'],strict=True):
            if a['seed']!=b['seed'] or a['steps']!=b['steps'] or a['history']!=b['final']:
                raise ValueError('different learner')
            for m in NEW:
                v=a[m]
                if v['oracle']>1e-12 or v['drift']>1e-10 or min(v['seconds'],v['combos'])<=0:
                    raise ValueError('not a checked transfer')
        data[c]=z
        print('PAIRS',c,'sign vs both',wins({c:z},'both','sign'))
    for group in (data,{k:data[k] for k in data if k!='F'}):
        for after in NEW:
            for before in MODES[:MODES.index(after)]:
                print('WINS',''.join(group),before,after,wins(group,before,after))
    for m in NEW:
        times=[v[m] for z in data.values() for v in z['training']]
        print('TIME',m,1000*median(t['seconds'] for t in times),max(t['drift'] for t in times),max(t['oracle'] for t in times))
    return data


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>長期学習での初手の入れ替え</title>
<style>body{font:15px/1.56 system-ui;color:#233f52;max-width:1100px;padding:16px;margin:auto}a{color:#105d92}h1{font-size:1.45rem}h2{font-size:1.15rem}section{margin-top:16px;border-top:1px solid #acc2c9}label{display:inline-block;margin:2px 10px 3px 0}select{font:inherit;padding:3px}p{margin:9px 0}table{width:100%;font-variant-numeric:tabular-nums;white-space:nowrap;border-collapse:collapse}th,td{padding:4px 7px;border-bottom:1px solid #d6e5ec;text-align:right}th{background:#edf5f8}td:first-child,th:first-child{text-align:left}div{overflow:auto}summary{cursor:pointer}details{margin-top:8px}.good{color:#006b46}.bad{color:#a43a10}</style>
<a href="./">進捗とLarge</a>　<a href="study125.html">短い学習と追加1反復</a>　<a href="study107.html">相殺・配分の対照</a>
<h1>初手の入れ替え：手の順位で選ぶか、行動の優劣で選ぶか</h1>
<p>相殺・配分の後に、順位または符号の片方を適用します。順位は前半3/4と末尾1/4で行動の有利さの順序が同じなのに、戦略の確率が逆順の手を交換。符号は両期間で同じ行動が有利な手と、逆の行動が有利な手をまとめて相殺。どちらも初手の行動別コンボ総量を保ちます。</p>
<label>学習 <select id="l"><option value="-1">平均</option><option value="0">1</option><option value="1">2</option></select></label><label>採点 <select id="d"><option value="-1">平均</option><option value="0">組1</option><option value="1">組2</option></select></label><label>色の基準 <select id="b"><option value="both">相殺・配分</option><option value="all">通常</option><option value="overlay">順位</option><option value="sign">符号</option></select></label>
<p>単位bb。NashConv・Heldは1人あたり。緑は低下、赤は上昇。固定手は通常で混合したRFI。偏りは席別の符号平均の絶対値を重み付けした値。右2列は他方の通常戦略で手を固定。Heldは別組で選んだ応答の利得で、負になり得ます。</p><main></main>
<script>const data=PAYLOAD,get=k=>document.getElementById(k).value,avg=v=>v.reduce((a,b)=>a+b,0)/v.length,titles={B:'3人100bb・3bb Open',U:'3人150bb・Ante',A:'4人150bb・Ante',V:'4人150bb・別学習',F:'短期対照：3人100bb・2.5bb Open'},labels={all:'通常',both:'相殺・配分',overlay:'順位',sign:'符号'},seat=['BTN','SB','BB','CO'],cell=(v,b=v)=>`<td class="${v<b?'good':v>b?'bad':''}">${v.toFixed(7)}</td>`,table=(h,b)=>'<div><table><thead><tr>'+h.split('/').map(s=>`<th>${s}</th>`).join('')+'</tr></thead><tbody>'+b+'</tbody></table></div>';
function render(){const l=+get('l'),d=+get('d'),base=get('b');let out='';for(const [c,z] of Object.entries(data)){const learn=z.training.filter((t,i)=>l<0||l===i),start=z.bank.eval_seed,rows=m=>z.paired[m].filter(t=>(l<0||t.learner===l)&&(d<0||t.draw===start+d)),mean=(m,k)=>avg(rows(m).map(t=>k==='other_abs'?t.other.absolute:k==='other_bias'?t.other.bias:t[k]));out+=`<section><h2>${titles[c]}・${learn[0].steps}反復　<a href="long-exchange-${c}.html" target="_blank" rel="noopener">実レンジと差分</a></h2><p>学習 ${learn.map(t=>t.seed).join('・')}、継続先 ${z.bank.seed}、採点 ${start}・${start+1}、各${z.bank.eval_boards}ボード。</p>`;let b='';for(const [m,label] of Object.entries(labels))b+=`<tr><td>${label}</td>`+['conv','held','absolute','signed','bias','other_abs','other_bias'].map(k=>cell(mean(m,k),k==='signed'?undefined:mean(base,k))).join('')+'</tr>';out+=table('方式/NashConv/Held/絶対差/符号平均/偏り/別の絶対差/別の偏り',b);b='';for(const s of Object.keys(rows('all')[0].gains)){const gain=m=>avg(rows(m).map(t=>t.gains[s]));b+=`<tr><td>${seat[s]}</td>`+Object.keys(labels).map(m=>cell(gain(m),gain(base))).join('')+'</tr>'}out+='<details><summary>席別の逸脱・初手変換の計算量</summary>'+table('席/通常/相殺・配分/順位/符号',b);b='';for(const t of learn)for(const k of ['overlay','sign']){const r=t[k];b+=`<tr><td>${t.seed} ${labels[k]}</td><td>${r.nodes}</td><td>${r.combos.toFixed(3)}</td><td>${(r.seconds*1000).toFixed(3)}</td><td>${r.drift.toExponential(3)}</td></tr>`}out+=table('学習と方式/初手数/延べ移動コンボ/変換ms/行動総量の最大差',b)+'<p>Pythonの変換本体のみ。履歴作成・読込・検算・保存は除き、求解時間全体の比較ではありません。</p></details></section>'}document.querySelector('main').innerHTML=out}document.addEventListener('change',render);render()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(HTML.replace('PAYLOAD',json.dumps(check(a.records),allow_nan=False,separators=(',',':'))),encoding='utf-8')
