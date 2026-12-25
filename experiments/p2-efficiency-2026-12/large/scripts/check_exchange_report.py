"""Display the marginal effect of the check-through BB adjustment in both orders."""
from argparse import ArgumentParser
import json
from pathlib import Path

from check_exchange import CASES,ORDER,split
from ordered_report import validate
from ordered_train import load
from screen import checksum


def check(records,label):
    c,native=CASES[label]
    z=load(records/f'check-exchange-{label}.json')
    ref=records/f"{'native' if native else 'overlay'}-inversions-{c}.json"
    old=load(ref)
    if z['source']!=checksum(ref) or z['case']!=label or any(z['paired'][k]!=old['paired'][k] for k in ('joint','overlay','all')):
        raise ValueError('different control profiles')
    validate(z,z['bank']['eval_seed'])
    if z['bank']['profiles']!=[t[k] for t in z['training'] for k in ('check','others')]:
        raise ValueError('different check crossover')
    for i,p in enumerate(z['parts']):
        rows={m:z['paired'][m][i] for m in ORDER}
        for k,v in p.items():
            if v!=split(rows,k):
                raise ValueError('incorrect attribution')
        for a,b in (('joint','check'),('others','overlay')):
            if any(rows[a][k]!=rows[b][k] for k in ('seat','other','signed','absolute','bias')):
                raise ValueError('RFI diagnostics changed without changing any opening or response to it')
    print('CHECK_EFFECT',label,'removal improves',[(k,sum(x[k]['remove']<0 for x in z['parts'])) for k in ('conv','held','seat1','seat2')])
    return z


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SBチェックに対するBBの影響</title>
<style>body{font:15px/1.6 system-ui;max-width:1090px;padding:16px;margin:auto;color:#20394b}a{color:#12649e}h1{font-size:1.5rem}h2{font-size:1.25rem}label{display:inline-block;margin:2px 10px 2px 0}select{font:inherit;padding:3px}p{margin:9px 0}section{border-top:1px solid #aec3ca;margin-top:18px}table{width:100%;font-variant-numeric:tabular-nums;white-space:nowrap;border-collapse:collapse}th,td{padding:4px 8px;border-bottom:1px solid #dce5eb;text-align:right}th{background:#edf5f8}td:first-child,th:first-child{text-align:left}div{overflow:auto}summary{cursor:pointer}details{margin-top:8px}.good{color:#076947}.bad{color:#af421e}</style>
<a href="./">進捗とLarge</a>　<a href="study125.html">追加1回との比較</a>
<h1>全員Fold → SBチェックの後、BBだけ入れ替えると何が起きるか</h1>
<p>「BBのみ」はSBまで全員がFoldし、SBがチェックした直後だけを指します。「他のみ」はその判断だけを交換対象から外します。戦略の比較であり、判断や行動は削除していません。</p>
<label>学習 <select id="l"><option value="-1">平均</option><option value="0">1</option><option value="1">2</option></select></label><label>採点 <select id="d"><option value="-1">平均</option><option value="0">組1</option><option value="1">組2</option></select></label>
<p>単位bb。NashConv・Heldは1人あたり、SB・BBは各席の逸脱。変化の基準は相殺・配分です。2要素を変える順番を入れ替え、各順番での変化を平均して寄与を分けました。緑は低下、赤は上昇。固定手と偏りは通常学習のRFI手です。</p><main></main>
<script>const data=PAYLOAD,avg=v=>v.reduce((a,b)=>a+b,0)/v.length,names={new40:'3人40bb・新学習',old40:'3人40bb・旧学習',ante80:'3人80bb',four:'4人150bb'},rows={change:'全交換の差',check:'うちBBの寄与',others:'うち他の寄与',remove:'他のみ − 全交換'},policies={joint:'相殺・配分',check:'BBのみ',others:'他のみ',overlay:'全交換'},metrics=['conv','held','seat1','seat2','absolute','bias'],table=body=>'<div><table><thead><tr><th>条件</th><th>NashConv</th><th>Held</th><th>SB</th><th>BB</th><th>絶対差</th><th>席別偏り</th></tr></thead><tbody>'+body+'</tbody></table></div>';
function render(){const l=+document.getElementById('l').value,d=+document.getElementById('d').value,matches=(_,i)=>(l<0||Math.floor(i/2)===l)&&(d<0||i%2===d);let out='';for(const [c,z] of Object.entries(data)){const first=z.bank.eval_seed,learn=z.training.filter((t,i)=>l<0||l===i),parts=z.parts.filter(matches);out+=`<section><h2>${names[c]}　<a href="check-exchange-${c}.html" target="_blank" rel="noopener">実レンジと差分</a></h2><p>学習 ${learn.map(t=>t.seed).join('・')}、BBの移動 ${learn.map(t=>t.combos.toFixed(3)).join('・')} コンボ。継続先 ${z.bank.seed}、採点 ${first}・${first+1}、各${z.bank.eval_boards}ボード。</p>`;let body='';for(const [k,name] of Object.entries(rows)){body+=`<tr><td>${name}</td>`+metrics.map(h=>{const v=avg(parts.map(p=>p[h][k]));return `<td class="${v<0?'good':v>0?'bad':''}">${v.toFixed(8)}</td>`}).join('')+'</tr>'}out+=table(body);body='';for(const [k,name] of Object.entries(policies)){const scores=z.paired[k].filter(matches);body+=`<tr><td>${name}</td>`+metrics.map(h=>`<td>${avg(scores.map(s=>h.startsWith('seat')?s.gains[h.slice(4)]:s[h])).toFixed(8)}</td>`).join('')+'</tr>'}out+='<details><summary>4通りの実測値</summary>'+table(body)+'</details></section>'}document.querySelector('main').innerHTML=out}document.addEventListener('change',render);render()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    data={k:check(a.records,k) for k in CASES}
    a.out.write_text(HTML.replace('PAYLOAD',json.dumps(data,separators=(',',':'),allow_nan=False)),encoding='utf-8')
