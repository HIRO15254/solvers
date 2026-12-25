"""Show the incremental pressure on opening prices and the direct fixed-price change."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from long_exchange_report import wins
from ordered_report import validate
from ordered_train import load
from screen import checksum
from sign_roles import CROSS,MODES,KEYS,parts,plan


def gather(records):
    data={}
    for c in 'BAUVF':
        z=load(records/f'sign-roles-{c}.json')
        ref=records/f'long-exchange-{c}.json'
        old=load(ref)
        if z['source']!=checksum(ref) or z['bank']['profiles']!=[t[k] for t in z['training'] for k in CROSS]:
            raise ValueError('different reference or candidates')
        validate(z,plan(c)[-1])
        if any(old['paired'][m]!=z['paired'][m] for m in ('both','all','sign')) or len(z['local'])!=4:
            raise ValueError('different prices or missing local comparison')
        for k in KEYS:
            if z['parts'][k]!=parts([z['summary'][m][k] for m in MODES]):
                raise ValueError('incorrect contributions')
        for panel in z['local']:
            for r in panel.values():
                if not 0<=r['fixed_ev']<=r['max_ev']:
                    raise ValueError('invalid action displacement')
                for who in ('own','other'):
                    t=r[who]
                    if abs(t['old']+t['direct']+t['open_price']+t['response_price']-t['joint'])>1e-12:
                        raise ValueError('local loss does not sum')
        print('ROLE_LOCAL',c,[(who,[round(mean(r['both'][who][k] for r in z['local']),8) for k in ('direct','open_price','response_price')]) for who in ('own','other')],
              'peak',max(r['both']['max_ev'] for r in z['local']),max(r['both']['fixed_ev'] for r in z['local']))
        data[c]=z
    for group in ('BA','UVF','UV'):
        for k,m in (('both','open'),('both','reply'),('sign','open')):
            print('ROLE_WINS',group,k,m,wins({c:data[c] for c in group},k,m))
    return data


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>先行と応答の価格変化</title>
<style>body{font:15px/1.56 system-ui;color:#233f52;max-width:1100px;padding:16px;margin:auto}a{color:#105d92}h1{font-size:1.45rem}h2{font-size:1.15rem}section{margin-top:16px;border-top:1px solid #acc2c9}label{display:inline-block;margin:2px 10px 3px 0}select{font:inherit;padding:3px}p{margin:9px 0}table{width:100%;font-variant-numeric:tabular-nums;white-space:nowrap;border-collapse:collapse}th,td{padding:4px 7px;border-bottom:1px solid #d6e5ec;text-align:right}th{background:#edf5f8}td:first-child,th:first-child{text-align:left}div{overflow:auto}summary{cursor:pointer}details{margin-top:8px}.good{color:#006b46}.bad{color:#a43a10}</style>
<a href="./">進捗とLarge</a>　<a href="study128.html">初手の符号相殺</a>
<h1>先行だけを変えた場合と、応答だけを変えた場合</h1>
<p>「先行」は未オープンでFoldとOpenが選べる席。「応答」はそれ以外の初手で、SBチェック後のBBも含みます。相殺・配分の後に、選んだ側でのみ符号を使って手を交換します。固定手は通常のRFI混合手。最初の2条件で先行限定案を選び、残る3条件で検証しました。</p>
<label>学習 <select id="l"><option value="-1">平均</option><option value="0">1</option><option value="1">2</option></select></label><label>採点 <select id="d"><option value="-1">平均</option><option value="0">組1</option><option value="1">組2</option></select></label><label>固定手 <select id="f"><option value="own">同じ学習</option><option value="other">別学習</option></select></label><label>色の基準 <select id="b"><option value="both">相殺・配分</option><option value="sign">両方</option><option value="open">先行のみ</option><option value="reply">応答のみ</option></select></label>
<p>単位bb。NashConv・Heldは1人あたり。緑は低下、赤は上昇。「寄与」は先行と応答を変える2通りの順序での変化を平均。2つの寄与の和が両方と相殺・配分の差です。継続先の方策表を固定しても、到達の違いを反映して価格は再評価されます。</p><main></main>
<script>const data=PAYLOAD,get=k=>document.getElementById(k).value,avg=v=>v.reduce((a,b)=>a+b,0)/v.length,titles={B:'選定：3人100bb',A:'選定：4人150bb',U:'検証：3人150bb',V:'検証：4人150bb・別学習',F:'検証：3人100bb・2.5bb Open'},labels={both:'相殺・配分',open:'先行のみ',reply:'応答のみ',sign:'両方'},cell=(v,b=v)=>`<td class="${v<b?'good':v>b?'bad':''}">${v.toFixed(7)}</td>`,table=(h,b)=>'<div><table><thead><tr>'+h.split('/').map(s=>`<th>${s}</th>`).join('')+'</tr></thead><tbody>'+b+'</tbody></table></div>';
function render(){const l=+get('l'),d=+get('d'),base=get('b'),who=get('f'),filter=(_,i)=>(l<0||Math.floor(i/2)===l)&&(d<0||i%2===d);let out='';for(const [c,z] of Object.entries(data)){const learned=z.training.filter((t,i)=>l<0||l===i),start=z.bank.eval_seed,scores={};out+=`<section><h2>${titles[c]}・${learned[0].steps}反復　<a href="sign-roles-${c}.html" target="_blank" rel="noopener">実レンジと差分</a></h2><p>学習 ${learned.map(t=>t.seed).join('・')}、継続先 ${z.bank.seed}、採点 ${start}・${start+1}、各${z.bank.eval_boards}ボード。</p>`;for(const m of Object.keys(labels)){const rows=z.paired[m].filter(filter);scores[m]=['conv','held','absolute','signed','bias'].map((k,i)=>avg(rows.map(t=>(who==='other'&&i>=2?t.other:t)[k])))}let b='';for(const [m,name] of Object.entries(labels))b+=`<tr><td>${name}</td>`+scores[m].map((v,i)=>cell(v,i===3?undefined:scores[base][i])).join('')+'</tr>';for(const [a,r,name] of [['open','reply','先行の寄与'],['reply','open','応答の寄与']])b+=`<tr><td>${name}</td>`+scores[a].map((v,i)=>cell((v-scores.both[i]+scores.sign[i]-scores[r][i])/2,i===3?undefined:0)).join('')+'</tr>';out+=table('方式/NashConv/Held/絶対差/符号平均/席別偏り',b);
const local=z.local.filter(filter);b='';for(const [m,name] of [['both','相殺・配分 → 先行のみ → 両方'],['reply','応答のみ → 両方 → 先行のみ']]){const v=k=>avg(local.map(t=>t[m][who][k]));b+=`<tr><td>${name}</td>`+cell(v('old'))+['direct','open_price','response_price'].map(k=>cell(v(k),0)).join('')+cell(v('joint'),v('old'))+cell(Math.max(...local.map(t=>t[m].max_ev)))+'</tr>'}out+='<details><summary>RFIで手を選び直す余地と、価格の動き</summary>'+table('変更順/元の損失/直接差/先行の価格差/応答の価格差/最終損失/根の最大変動',b)+'<p>損失は固定手でOpenかFoldを選び直せる額。直接差は元の価格で先行の確率だけを変えた差。残りは各段階の再評価による差。根の最大変動は先行だけを入れ替えたときの先頭席のOpen価格差の絶対値で、全169手と選択中の学習・採点で最大の値です。</p></details></section>'}document.querySelector('main').innerHTML=out}document.addEventListener('change',render);render()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(HTML.replace('PAYLOAD',json.dumps(gather(a.records),allow_nan=False,separators=(',',':'))),encoding='utf-8')
