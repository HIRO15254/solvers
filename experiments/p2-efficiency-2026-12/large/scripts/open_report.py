"""Interactive comparison of fixed hands, missed RFI value and whole-table deviation."""
from argparse import ArgumentParser
import json
from pathlib import Path

from open_run import CLOCKS, schedule


def data(root,holdout):
    rows=[]
    for n in CLOCKS:
        first={}
        for arm in ('bound','revisit'):
            suffix='-holdout' if holdout else ''
            report=json.loads((root/f'open-{arm}{suffix}-{n}.json').read_bytes())
            steps,budget,seeds=schedule(n,holdout)
            for kind,bank in report['banks'].items():
                base=[bank[k] for k in ('sha256','binary','eval_seed','eval_boards')]
                if first.setdefault(kind,base)!=base:
                    raise ValueError('different evaluation inputs')
                for key,scores in bank['paired'].items():
                    name,policy=key.split('/')
                    group,code=name.split('-')
                    if code not in ('ref',arm) or len(scores)!=2:
                        raise ValueError('unexpected case')
                    if code=='ref' and policy=='all' and first.setdefault((kind,key),scores)!=scores:
                        raise ValueError('different endpoint controls')
                    run=report['training'][f'{group}{n}-{code}']
                    if (run['seed'],run['steps'],run['clock']['budget'])!=(seeds[group=='b'],steps,budget):
                        raise ValueError('different seed or time budget')
                    for r in scores:
                        rows.append(dict(n=n,test=arm,group=group,code=code,bank=kind,policy=policy,
                                         limit=f'{steps}回' if policy=='all' else f'{budget}秒',
                                         steps=run['steps'] if policy=='all' else run['clock']['step'],**r))
    return rows


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Openを学ぶときの後続プレイの影響</title><style>
body{margin:3vw auto;padding:0 18px;max-width:1080px;background:#f5f7fa;color:#13283d;font:15px/1.65 system-ui}h1{font-size:22px}h2{font-size:18px;margin-top:0}a{color:#105696}small,p{color:#3b556e}label{display:inline-block;margin:4px 12px 4px 0}select{font:inherit;padding:3px;border:1px solid #acbccb;border-radius:5px;background:white;color:inherit}section{margin:15px 0;padding:16px;overflow:auto;background:white;border-radius:10px;border:1px solid #ced8e1}table{font-variant-numeric:tabular-nums;white-space:nowrap;border-collapse:collapse;width:100%;margin:7px 0 16px}th,td{padding:6px 10px;border-bottom:1px solid #d4dee8;text-align:right}th{background:#edf2f7}th:first-child,td:first-child{text-align:left}.up{color:#af412b}.down{color:#137449}summary{cursor:pointer}</style>
<h1>SUBTITLEOpenを学ぶときの後続プレイの影響</h1>
<p>最初の16回だけ、初手を更新する際の損失の扱いを変えました。実際の採点EVは無加工です。小規模の検証用で、8人の解ではありません。</p>
<label>木 <select id="n"><option>4</option><option>3</option></select></label>
<label>条件 <select id="policy"><option value="clock">同じ時間</option><option value="all">同じ反復数</option></select></label>
<label>学習 <select id="group"><option value="">LABEL1とLABEL2</option><option value="a">LABEL1</option><option value="b">LABEL2</option></select></label>
<label>継続先 <select id="bank"><option value="">両方</option><option value="frozen">早期固定</option><option value="dense">高密度</option></select></label>
<label>混合ハンド <select id="cohort"><option value="seat">同時点の対照</option><option value="other">別の学習の終点</option></select></label>
<div id="panels"></div>
<details open><summary>読み方</summary><p>初手の損失は、そのハンドで後の打ち方を固定し、OpenかFoldの有利な方だけを選べば取り戻せる推定額。全体の逸脱とは別で、標本誤差を含みます。符号はOpen − Fold。対象は対照でOpenが10〜90％の手。重みはコンボ数×Open率×Fold率で固定し、Open率もその対象内のみ。実レンジ全体は各リンクを参照してください。</p><p>各試験の対照に対し、緑は低下、赤は上昇。符号はゼロからの距離で比較。Heldは片側のボードで選んだ応答を残りで採点。独立評価は各継続先で32ボードを2組。時刻の揺れにより試験間で同時間の対照は異なります。</p></details>
<script>const records=DATA, el=x=>document.getElementById(x), val=x=>el(x).value;
const label=g=>g==='a'?'LABEL1':'LABEL2';
function update(){const n=+val('n'),mix=val('cohort'),kind=val('policy');
 const selected=records.filter(r=>r.n===n&&r.policy===kind&&(!val('group')||r.group===val('group'))&&(!val('bank')||r.bank===val('bank')));
 const time=selected[0].limit;
 el('panels').innerHTML=['bound','revisit'].map((arm,i)=>{const rows=selected.filter(r=>r.test===arm),title=i?'最初に再び手番が来たときのFoldを考慮':'Open後の損失を最大3bbに制限';
 const avg=(rr,f)=>rr.reduce((z,r)=>z+f(r),0)/rr.length,code=x=>x==='ref'?'対照':'変更後';
 function table(labels,fields){let base;return '<table><tr><th>学習</th>'+labels.map(x=>`<th>${x}</th>`).join('')+'</tr>'+['ref',arm].map(k=>{const rr=rows.filter(r=>r.code===k),values=fields.map(f=>avg(rr,f));if(k==='ref')base=values;
 return `<tr><td>${code(k)}</td>`+values.map((x,j)=>{const label=labels[j],signed=label.includes('符号'),delta=signed?Math.abs(x)-Math.abs(base[j]):x-base[j];if(label==='Open率')return `<td>${(x*100).toFixed(1)}%</td>`;return `<td class="${delta<-.0005?'down':delta>.0005?'up':''}">${signed&&x>0?'+':''}${x.toFixed(3)}</td>`}).join('')+'</tr>'}).join('')+'</table>'}
 const combined=r=>mix==='seat'?r:r.independent;
 const steps=[...new Set(rows.map(r=>code(r.code)+' '+label(r.group)+r.steps+'回'))].join('、');
 return `<section><h2>${title} ・ ${time}</h2><a href="open${i?SECOND_PAGE:FIRST_PAGE}-${n}.html">レンジと差分</a>　<small>${steps}。各行${rows.length/2}比較、単位bb。</small>`+
 table(['NashConv/人','Held/人','最大席','RFI絶対差','RFI符号','席別偏り'],[r=>r.conv,r=>r.held,r=>r.worst,r=>combined(r).absolute,r=>combined(r).signed,r=>combined(r).seat_bias])+
 (n===4?[3,0]:[0]).map(s=>{const counts=[...new Set(rows.map(r=>label(r.group)+'：'+r[mix][s].classes+'クラス'))].join('、');return `<b>${s?'CO':'BTN'}</b>　<small>${counts}</small>`+table(['席の逸脱','EV絶対差','EV符号','初手の損失','Open率'],[r=>r.gains[s],...['absolute','signed','loss','raise_rate'].map(k=>r=>r[mix][s][k])])}).join('')+'</section>'}).join('')}
document.addEventListener('change',update);update();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('page',type=Path)
    p.add_argument('--holdout',action='store_true')
    args=p.parse_args()
    payload=json.dumps(data(args.root,args.holdout),allow_nan=False,separators=(',',':'))
    labels='CD' if args.holdout else 'AB'
    page=(PAGE.replace('SUBTITLE','別の学習・長い予算での追試：' if args.holdout else '')
          .replace('LABEL1',labels[0]).replace('LABEL2',labels[1])
          .replace('FIRST_PAGE','54' if args.holdout else '50')
          .replace('SECOND_PAGE','56' if args.holdout else '52'))
    args.page.write_text(page.replace('DATA',payload),encoding='utf-8')
