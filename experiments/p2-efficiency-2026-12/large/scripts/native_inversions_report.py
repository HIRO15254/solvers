"""Validate the native realization, compare against another iteration, and publish the measured costs."""
from argparse import ArgumentParser
import json
from pathlib import Path

from joint_export import setup
from native_inversions import SEEDS,PATHS,timings
from ordered_report import validate
from ordered_train import load
from screen import checksum
from transfer_loss import price_rows
from transfer_scores import cohort,measure


def collect(records,study,folder,c):
    z=load(records/f'native-inversions-{c}.json')
    first,draw=SEEDS[c]
    game,bank,_=setup(study,c)
    if (z['case']!=c or z['bank']['eval_seed']!=draw or any(v!=checksum(bank/k) for k,v in z['bank']['sha256'].items()) or
            z['bank']['profiles']!=[t['profiles'][m] for t in z['training'] for m in PATHS]):
        raise ValueError('different game, bank or profile order')
    validate(z,draw)
    root=folder/c
    if c in ('D','A'):
        q=z['proof']
        if (q['oracle']['source']!=checksum(records/f'overlay-inversions-{c}.json') or max(q['oracle']['errors'].values())>1e-10 or
                any(q[k]!=v for k,v in timings(root/'check',q['steps']).items())):
            raise ValueError('unverified historical comparison')
    fixed=[cohort(root/g/PATHS['all'],f'raise-to:{game.opening}') for g in 'ab']
    for i,(g,t) in enumerate(zip('ab',z['training'],strict=True)):
        if (t['seed']!=first+10*i or any(t[k]!=v for k,v in timings(root/g,t['steps']).items()) or
                t['profiles']!={k:checksum(root/g/f) for k,f in PATHS.items()} or t['binary']!=z['training'][0]['binary'] or
                (root/g/'training.jsonl.zst').exists() or ('proof' in z and z['proof']['binary']!=t['binary'])):
            raise ValueError('wrong implementation or timing')
        for j,m in enumerate(PATHS):
            for d in (0,1):
                row=z['paired'][m][2*i+d]
                quotes=price_rows(root/'prices'/f'control{4*i+j}-all-{draw+d}.jsonl.zst')
                for target,weight in ((row,fixed[i]),(row['other'],fixed[1-i])):
                    value=measure(quotes,weight)
                    if any(value[k]!=target[k] for k in ('absolute','signed','bias')):
                        raise ValueError('changed opening cohort or price')
        print('NATIVE_COST',c,t['seed'],t['bytes'],[round(1000*x,4) for x in (t['history'],*t['times']['overlay'].values(),t['charged'],t['extra'])],round(100*t['ratio'],3))
    for key in ('all','joint','following'):
        pairs=list(zip(z['paired'][key],z['paired']['overlay'],strict=True))
        print('NATIVE_RESULT',c,key,'to overlay',round((1-z['summary']['overlay']['conv']/z['summary'][key]['conv'])*100,4),
              [sum(b[m]<a[m] for a,b in pairs) for m in ('conv','held','absolute','bias')],
              [sum(b['other'][m]<a['other'][m] for a,b in pairs) for m in ('absolute','bias')])
    return z


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>補正するか、もう1回学習するか</title>
<style>body{font:15px/1.6 system-ui;color:#213649;max-width:1120px;padding:16px;margin:auto}a{color:#105f9c}h1{font-size:1.5rem}h2{font-size:1.25rem}p{margin:8px 0}section{margin-top:20px;border-top:1px solid #b4c4ca}label{display:inline-block;margin:3px 10px 3px 0}select{font:inherit;padding:3px}table{width:100%;border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{padding:5px 7px;border-bottom:1px solid #dae4e9;text-align:right}th{background:#eef4f7}td:first-child,th:first-child{text-align:left}div{overflow:auto}summary{cursor:pointer}details{margin-top:12px}.good{color:#076547}.bad{color:#a73f1a}</style>
<a href="./">進捗とLarge</a>　<a href="study124.html">併用の考え方</a><h1>同じ学習から、補正するかもう1回進めるか</h1>
<p>新しい学習で、元の平均戦略、相殺・配分、そこに初手交換を加えた併用、元の学習をさらに1回進めた戦略を比較しました。初手の履歴は追加の1回を含みません。相殺は本人の再行動、配分は全手番、交換は最初の手番が対象です。</p>
<label>学習 <select id="l"><option value="-1">平均</option><option value="0">1</option><option value="1">2</option></select></label><label>採点 <select id="d"><option value="-1">平均</option><option value="0">組1</option><option value="1">組2</option></select></label><label>固定集合 <select id="f"><option value="own">同じ学習の通常</option><option value="other">他方の学習の通常</option></select></label><label>色の基準 <select id="b"><option value="following">追加1回</option><option value="joint">相殺・配分</option><option value="all">通常</option></select></label>
<p>単位bb。NashConv・Heldは1人あたり。緑は基準より低い値、赤は高い値。符号は色分けなし。固定手は通常版で混合したRFIです。独立の継続先を固定したPF評価であり、全ゲームの均衡誤差ではありません。</p><main></main>
<script>const data=PAYLOAD,get=k=>document.getElementById(k).value,avg=v=>v.reduce((a,b)=>a+b,0)/v.length,names={A:'4人150bb Ante',B:'3人100bb 通常ブラインド',D:'3人40bb Ante'},labels={all:'通常',joint:'相殺・配分',overlay:'併用',following:'追加1回'},table=(h,b)=>`<div><table><thead><tr>${h.split('/').map(x=>`<th>${x}</th>`).join('')}</tr></thead><tbody>${b}</tbody></table></div>`,cell=(v,b)=>`<td class="${v<b?'good':v>b?'bad':''}">${v.toFixed(7)}</td>`;
function render(){const l=+get('l'),d=+get('d'),other=get('f')==='other',base=get('b');let html='';for(const code of ['A','B','D']){const z=data[code],draw=z.bank.eval_seed,seats=code==='A'?['BTN','SB','BB','CO']:['BTN','SB','BB'],runs=z.training.filter((r,i)=>l<0||i===l);let stats={},body='';for(const k of Object.keys(labels)){const rows=z.paired[k].filter(t=>(l<0||t.learner===l)&&(d<0||t.draw===draw+d));stats[k]=['conv','held','absolute','signed','bias'].map((h,i)=>avg(rows.map(t=>(other&&i>=2?t.other:t)[h]))).concat(seats.map((s,i)=>avg(rows.map(t=>t.gains[i]))))}for(const [k,label] of Object.entries(labels))body+=`<tr><td>${label}</td>`+stats[k].map((x,i)=>cell(x,i===3?x:stats[base][i])).join('')+'</tr>';html+=`<section><h2>${names[code]}　<a target="_blank" rel="noopener" href="native-inversions-${code}.html">実レンジと差分</a></h2><p>学習 ${runs.map(t=>t.seed).join('・')}、${runs[0].steps}回と${runs[0].steps+1}回。継続先 ${z.bank.seed}、採点 ${draw}・${draw+1}、各${z.bank.eval_boards}ボード。</p>`+table('方式/NashConv/Held/絶対差/符号/席別偏り/'+seats.join('/'),body);
body=runs.map(t=>{const q=t.times.overlay;return `<tr><td>${t.seed}</td><td>${t.nodes}</td><td>${(t.bytes/1024).toFixed(1)}</td>`+[t.history,q.compute,q.write,t.charged,t.extra].map(s=>`<td>${(1000*s).toFixed(3)}</td>`).join('')+`<td>${(100*t.ratio).toFixed(2)}%</td></tr>`}).join('');html+='<details><summary>実測時間：併用に必要な追加処理と1反復の比較</summary>'+table('学習/記録手番/累積配列KiB/履歴ms/変換ms/保存ms/合計ms/追加1回ms/合計÷追加',body)+'<p>履歴は初手の領域確保と各反復での記録、変換は元の平均から併用まで、保存はPFのJSON。追加1回には保存と比較のための退避を含めません。時間比は求解全体の高速化率ではありません。</p>';if(z.proof)html+=`<p>過去の学習 ${z.proof.seed} の再現：通常PFのバイト一致、併用後の全行動確率の最大差 ${z.proof.oracle.errors.overlay.toExponential(3)}。</p>`;html+='</details></section>'}document.querySelector('main').innerHTML=html}document.addEventListener('change',render);render()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('study',type=Path)
    p.add_argument('root',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=SEEDS)
    a=p.parse_args()
    data={c:collect(a.records,a.study,a.root,c) for c in a.cases}
    if data.keys()==SEEDS.keys():
        a.out.write_text(HTML.replace('PAYLOAD',json.dumps(data,separators=(',',':'),allow_nan=False)),encoding='utf-8')
