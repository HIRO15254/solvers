"""Report finalization costs independently from training and compare coefficients on paired boards."""
from argparse import ArgumentParser
import json
from pathlib import Path

from native_reply import CASES,MODES
from ordered_report import validate
from ordered_train import load
from reply_replay import PLAN
from screen import checksum
from transfer_report import check


def collect(root):
    results=[]
    for c in CASES:
        d=load(root/f'native-reply-{c}.json')
        path=root/f'reply-match-{c}.json'
        old=load(path)
        src=load(root/f'reply-{c}.json')
        validate(d,PLAN[c][1])
        bank=d['bank']
        if (d['code']!=c or d['source']!=checksum(path) or old['source']!=checksum(root/f'reply-{c}.json') or
                d['paired']['all']!=old['paired']['all'] or d['fail']!={m:check(d,m) for m in MODES} or
                any(bank[k]!=old['bank'][k] for k in ('eval_seed','eval_boards','threads','binary','sha256')) or
                bank['seed']!=src['bank']['seed'] or len({bank['seed'],*(r['seed'] for r in d['training'])})!=3):
            raise ValueError('mixed comparison')
        if bank['profiles']!=[t['timed'][m]['profile'] for t in d['training'] for m in MODES]:
            raise ValueError('strategy changed')
        for r,f,t in zip(d['training'],src['training'],old['training'],strict=True):
            if (r['sha256']['pf-all.json']!=f['source'] or r['sha256']['training.jsonl.zst']!=f['train'] or
                    r['seed']!=f['learner'] or r['steps']!=f['steps'] or len(r['sha256'])!=8 or
                    any(not (v['max_error']<=1e-10 and v['drift']<=1e-10 and v['count']>0 and v['save']>0 and v['seconds']>0)
                        for v in r['timed'].values())):
                raise ValueError('missing training identity or failed parity check')
            r['previous']=f['seconds']+t['matched']['seconds']
        delta=max(abs(a[k]-b[k]) for a,b in zip(d['paired']['one'],old['paired']['matched'],strict=True)
                  for k in ('conv','held','absolute','signed','bias'))
        if delta!=d['price_difference']:
            raise ValueError('inconsistent full replay')
        print(c,'price difference',delta,'4x',d['fail']['four'])
        results.append(d)
    return results


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>応答の相殺：計算費用と重み</title>
<style>body{max-width:1120px;margin:auto;padding:14px;color:#1f3845;font:15px/1.55 system-ui}a{color:#046394}h1{font-size:1.5rem}h2{font-size:1.18rem}section{border-top:1px solid #a6beca;margin-top:15px}label{display:inline-block;margin:4px 18px 5px 0}select{font:inherit;padding:3px}small{font-size:.91rem}div{overflow:auto}table{border-collapse:collapse;white-space:nowrap;width:100%;font-variant-numeric:tabular-nums}th,td{text-align:right;padding:5px 8px;border-bottom:1px solid #cedde3}th{background:#eef5f7}td:first-child,th:first-child{text-align:left}.up{color:#983114}.down{color:#096852}summary{cursor:pointer}details{margin:12px 0}</style>
<a href="./">進捗とLarge</a>　<a href="study103.html">相殺の原理と各条件の追試</a>
<h1>応答の相殺：最終処理の費用と補正の重み</h1>
<p>学習・初手は変えず、本人に手番が戻る時の戦略を補正。1倍・4倍は最終反復の重みを単位とした追加量で、4反復学習したわけではありません。採点には他の学習の継続戦略と前回と同じボードを使用。新しい独立追試ではありません。</p>
<label>学習 <select id="group"><option value="-1">両方</option><option value="0">1</option><option value="1">2</option></select></label>
<label>ボード <select id="draw"><option value="-1">両組</option><option value="0">1</option><option value="1">2</option></select></label>
<label>固定手 <select id="cohort"><option value="same">同じ学習の元</option><option value="other">別学習の元</option></select></label>
<p>単位bb。NashConv・Heldは1人あたり。固定絶対差は混合手のOpen−Foldの絶対値、偏りは席別符号平均の絶対値。元より低い値を緑、高い値を赤で表示（符号を除く）。</p>
<main></main><p>時間は1回ずつの実測値。従来は保存ファイルを2回変換、研究版はメモリ内で計算して1回保存。どちらも学習中の後悔の記録を利用します。記録を取らない通常のソルバーに対する追加費用は、この差だけでは求められません。</p>
<script>const data=DATA, title={B:'3人 100bb',D:'3人 40bb',A:'4人 150bb'},nameOf={all:'元',one:'1倍',four:'4倍'},get=k=>document.getElementById(k).value,avg=x=>x.reduce((a,b)=>a+b)/x.length,ms=x=>(1000*x).toFixed(3);
function render(){const g=+get('group'),d=+get('draw'),other=get('cohort')==='other';let html='';for(const x of data){const rows=x.training.filter((t,i)=>g<0||g===i);html+=`<section><h2>${title[x.code]}　<a target="_blank" rel="noopener" href="native-${x.code}.html">実レンジ・差分</a></h2><p>学習 ${rows.map(t=>t.seed).join(' / ')}、${rows[0].steps}反復。継続先 ${x.bank.seed}、各${x.bank.eval_boards}枚。</p><div><table><tr><th>方式</th><th>NashConv</th><th>Held</th><th>固定絶対差</th><th>符号</th><th>偏り</th></tr>`;let ref;
for(const [mode,name] of Object.entries(nameOf)){const sample=x.paired[mode].filter(t=>(g<0||g===t.learner)&&(d<0||x.bank.eval_seed+d===t.draw)),v=['conv','held','absolute','signed','bias'].map((k,i)=>avg(sample.map(t=>(other&&i>1?t.other:t)[k])));if(!ref)ref=v;html+=`<tr><td>${name}</td>`+v.map((a,i)=>`<td class="${i===3||a===ref[i]?'':a<ref[i]?'down':'up'}">${a.toFixed(7)}</td>`).join('')+'</tr>'}
html+='</table></div><p>4倍で未達（全組）：'+(x.fail.four.join('・')||'なし')+'</p><details><summary>学習・計算・保存の費用と再現誤差</summary><div><table><tr><th>学習</th><th>重み</th><th>第2段階 s</th><th>従来1倍 ms</th><th>計算 ms</th><th>保存 ms</th><th>最大確率差</th></tr>';for(const t of rows)for(const k of ['one','four']){const r=t.timed[k];html+=`<tr><td>${t.seed}</td><td>${nameOf[k]}</td><td>${t.training.toFixed(2)}</td><td>${k==='one'?ms(t.previous):'—'}</td><td>${ms(r.seconds)}</td><td>${ms(r.save)}</td><td>${r.max_error.toExponential(2)}</td></tr>`}html+=`</table></div><small>確率差は同じ重みを別計算した場合との最大差。1倍を前回と同じ条件で再採点した全組の5指標の最大差 ${x.price_difference.toExponential(2)}bb。</small></details></section>`}document.querySelector('main').innerHTML=html}document.addEventListener('change',render);render()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    packed=json.dumps(collect(args.records),ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c')
    args.output.write_text(HTML.replace('DATA',packed),encoding='utf-8')
