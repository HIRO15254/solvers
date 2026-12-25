"""Compare a frozen projection on eight runs, showing the two evaluation regimes separately."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from mature_parts import FIELDS,checksum,load
from split_flow_report import NAMES


def collect(records):
    for code,label in [('A','4人150bb Ante・128回'),('B','3人100bb・256回')]:
        doc=load(records/f'split-flow-{code}.json')
        for i,t in enumerate(doc['training']):
            def average(samples):
                pair=[v for v in samples if v['learner']==i]
                return [mean(v[f] if f in ('conv','held') else (v[f]+v['other'][f])/2 for v in pair) for f in FIELDS]
            yield 160,label,t['seed'],f'study160-{code}-{"ab"[i]}.html',{k:average(v) for k,v in doc['paired'].items()}
    for code,label in [('B','3人100bb・241回'),('I','3人80bb Ante・241回')]:
        control=records/f'long-cross-{code}.json'
        old=load(records/f'split-grade-{code}.json')
        result=load(records/f'project-grade-{code}.json')
        parts=records/f'project-parts-{code}.json'
        if (old['source']!=checksum(control) or result['source']!=checksum(control) or result['exports']!=checksum(parts) or
                any(result['prices'][k]!=old['prices'][k] for k in ('sha256','eval_seed','eval_boards','binary'))):
            raise ValueError('different continuation')
        anchor=load(control)['matrix']['240']['240']['240']['following']
        scores=dict(all=anchor,root=old['panel']['root'],**result['panel'])
        for i,t in enumerate(load(parts)):
            for k,points in scores.items():
                for x,y in zip(points,anchor,strict=True):
                    if (x['learner']!=y['learner'] or x['draw']!=y['draw'] or
                            any({s:v[f] for s,v in x['seat'].items()}!={s:v[f] for s,v in y['seat'].items()} for f in ('weight','classes'))):
                        raise ValueError('inconsistent draw or cohort')
            if (t['proposal']!=old['prices']['profiles'][i*2] or
                    [t[k] for k in ('first','flow')]!=result['prices']['profiles'][2*i:2*i+2]):
                raise ValueError('wrong profiles')
            table={k:[mean(z[f] for z in values if z['learner']==i) for f in FIELDS] for k,values in scores.items()}
            yield 161,label,t['seed'],f'study161-{code}-{t["learner"]}.html',table


def build(records):
    runs=list(collect(records))
    body=[]
    for mode in ('first','flow','root'):
        for base in ('all','root','raw'):
            rows=[]
            for study,caption in [(161,'追試・別学習で手を固定'),(160,'前回・2組の固定手の平均')]:
                results=[]
                for origin,label,seed,link,table in runs:
                    if origin!=study:
                        continue
                    ref=table[base] if base!='raw' else [0.]*5
                    values=[x-y for x,y in zip(table[mode],ref,strict=True)]
                    if base=='all' and study==161:
                        print('REPLICATION',mode,seed,*[round(v,7) for v in values])
                    cells=''.join(f'<td class="{"" if base=="raw" or v==0 or i==4 else "good" if v<0 else "bad"}">{v:+.7f}</td>' for i,v in enumerate(values))
                    rows.append(f'<tr><td>{label}</td><td><a href="{link}">{seed}</a></td>{cells}</tr>')
                    results.append(values)
                if base!='raw':
                    counts=[sum(v[i]<0 for v in results) for i in range(4)]
                    rows.append(f'<tr><th colspan="2">{caption}：改善</th>'+''.join(f'<th>{v}/4</th>' for v in counts)+'<th></th></tr>')
                    if base=='all':
                        print('PROJECTION_WINS',study,mode,counts)
            body.append(f'<tbody data-view="{mode}-{base}"'+('' if (mode,base)==('first','all') else ' hidden')+'>'+''.join(rows)+'</tbody>')
    options=''.join(f'<option value="{k}">{NAMES[k]}</option>' for k in ('first','flow','root'))
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>初手の総量維持の追試</title><style>
body{{font:15px/1.5 system-ui;max-width:1160px;margin:18px auto;padding:0 12px;color:#193b4d}}a{{color:#135979}}h1{{font-size:1.35rem}}div{{overflow:auto}}select{{font:inherit;padding:4px}}table{{margin:12px 0;width:100%;font-size:14px;font-variant-numeric:tabular-nums;white-space:nowrap;border-collapse:collapse}}td,th{{border-bottom:1px solid #dce5e7;padding:7px;text-align:right}}td:first-child,th:first-child{{text-align:left}}th{{background:#ebf2f6}}.bad{{color:#9a3719}}.good{{color:#006345}}</style>
<a href="./">進捗とLarge</a>　<a href="study157.html">二期間の分け方</a>　<a href="study160.html">前回の固定手別</a>
<h1>初手の行動総量を維持する方法は、別の学習でも効くか</h1>
<p>上段は3人で独立の240回学習から継続先と固定手を選び、同じ24ボード×2組で採点。下段は前回の4学習。学習番号から各4戦略のレンジを開けます。</p>
<label>方法 <select id="mode">{options}</select></label>　<label>表示 <select id="base"><option value="all">通常平均との差</option><option value="root">平方根平均との差</option><option value="raw">実測値</option></select></label>
<div><table><thead><tr><th>条件</th><th>学習</th><th>逸脱/人</th><th>Held/人</th><th>絶対差</th><th>偏り</th><th>符号</th></tr></thead>{''.join(body)}</table></div>
<p>単位bb、緑は減少。符号はOpen−Fold、偏りは席ごとの平均の絶対値を重み付けしたもの。Heldでは、別のボード群で選んだ最適応答を今回のボード群で評価するため、負値にもなります。</p>
<p>前回と追試では学習時間や継続先、手の選び方も違います。8学習は8種類のゲームではなく、数値の大小は同じ行内で比較してください。</p>
<script>const m=document.getElementById('mode'),b=document.getElementById('base');m.onchange=b.onchange=()=>{{for(const x of document.querySelectorAll('tbody'))x.hidden=x.dataset.view!==m.value+'-'+b.value}}</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(build(a.records),encoding='utf-8')
