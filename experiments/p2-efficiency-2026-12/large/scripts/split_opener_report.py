"""Compare two ways to retain a subset of re-actions while preserving all initial corrections."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from split_opener import CASES,MODES,checksum,load
from split_roles_report import FIELDS,KEYS,collect


def matched(root,c):
    t=collect(root,c)
    source=root/f'roles-parts-{c}.json'
    meta=root/f'opener-parts-{c}.json'
    old=load(root/f'roles-grade-{c}.json')
    record=load(root/f'opener-grade-{c}.json')
    runs=load(meta)
    if (record['exports']!=checksum(meta) or record['source']!=old['source'] or
            any(record['prices'][k]!=old['prices'][k] for k in KEYS) or
            record['prices']['profiles']!=[r[k] for r in runs for k in MODES]):
        raise ValueError('unmatched replay')
    for r,b in zip(runs,t['runs'],strict=True):
        if (r['previous']!=checksum(source) or r['seed']!=b['seed'] or r['size']['entry']!=b['entry_bytes'] or
                max(r['error'].values())>1e-10 or sum(r['size'].values())+(r['rows']-sum(r['count'].values()))*8*169!=b['full_bytes']):
            raise ValueError('unmatched originals')
    panel=t['panel']
    del panel['return']
    for key in MODES:
        panel[key]=record['panel'][key]
        for x,y in zip(panel[key],panel['entry'],strict=True):
            if any(x[k]!=y[k] for k in ('draw','learner')) or x['seat'].keys()!=y['seat'].keys() or any(
                    x['seat'][s][k]!=y['seat'][s][k] for s in y['seat'] for k in ('classes','weight')):
                raise ValueError('changed board group or cohort')
        print('PAIR',c,key,[round(mean(x[k] for x in panel[key]),8) for k in FIELDS])
    return dict(panel=panel,train=runs,boards=t['boards'])


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>初回に加えるなら、誰の再行動か</title>
<style>body{font:15px/1.6 system-ui;color:#193543;max-width:1000px;margin:auto;padding:16px}h1{font-size:23px;margin:8px 0}h2{font-size:18px;margin:15px 0 3px}a{color:#075993}p{margin:6px 0}small{color:#3f5663}label{display:inline-block;margin:3px 12px 3px 0}select{font-size:15px;padding:4px}section{overflow:auto}table{border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums;width:100%}th,td{padding:4px 8px;text-align:right;border-bottom:1px solid #d4dce3}th:first-child,td:first-child{text-align:left}thead,.on{background:#e9f1f8}.up{color:#a12f19}.down{color:#006845}</style>
<main><a href="/">進捗</a>　<a href="study173.html">初回と再行動の分離</a><h1>初回に加えるなら、誰の再行動か</h1><p>各席の初めての手番は二期間で補正し、行動別の総量を維持。その後で、最初のレイズをした人（Open側）か、それ以外の席（他席）の再行動だけを追加で補正。チェック後の最初のレイズもOpen側です。</p>
<label>候補 <select id="test"><option value="opener">初回＋Open側</option><option value="defender">初回＋他席</option></select></label>
<label>基準 <select id="base"><option value="entry">初回だけ</option><option value="control">通常</option><option value="first">全手番</option></select></label>
<h2>候補 − 基準（bb、2学習×2組の平均）</h2><section id="deltas"></section><small>緑は低下、赤は増加。括弧は低下した組数。2組は同じ学習を別のボードで採点しており、独立な4学習ではありません。</small>
<h2>評価値と実レンジ</h2><label>木 <select id="case"><option value="N3">3人60bb・81回</option><option value="N4">4人120bb Ante・57回</option><option value="B">3人100bb・241回</option><option value="I">3人80bb Ante・241回</option></select></label><label>学習 <select id="seed"><option value="-1">両方</option><option value="0">1</option><option value="1">2</option></select></label><label>ボード <select id="board"><option value="-1">2組平均</option><option value="0">組1</option><option value="1">組2</option></select></label>
<p id="meta"></p><section id="scores"></section><small>逸脱とHeldは1席当たり。Heldは交差採点で負になることもあります。混合手は独立学習のOpen頻度10〜90%に固定。Open − Foldの絶対差、席ごとの符号付き平均との差の大きさ（0基準）、全体の符号付きをコンボ数 × p × (1−p)で加重。</small>
<h2>追加する序盤の記録量</h2><section id="space"></section><small>全手番の列は強制行動も含めて全て記録した場合。他の列は選択肢がある手番のみ。倍精度の行動別累積値で、実行メモリ全体ではありません。8人では容量のみを数えました。</small></main>
<script>
const D=__DATA__,el=k=>document.getElementById(k),val=k=>el(k).value,avg=a=>a.reduce((v,x)=>v+x,0)/a.length,keys=['conv','held','absolute','bias'],names={control:'通常',entry:'初回だけ',opener:'初回＋Open側',defender:'初回＋他席',first:'全手番'},num=(n,d=0,s='')=>`<td class="${d>0?'up':d<0?'down':''}">${n.toFixed(7)}${s}</td>`,table=(id,cols,r)=>el(id).innerHTML=`<table><thead><tr>${cols.split('|').map(h=>`<th>${h}</th>`).join('')}</tr></thead><tbody>${r.join('')}</tbody></table>`;
function show(){const k=val('case'),l=+val('seed'),b=+val('board'),a=val('test'),r=val('base'),t=D.trees[k],take=m=>t.panel[m].filter((v,i)=>(l<0||l===v.learner)&&(b<0||b===i%2)),score=(m,f)=>avg(take(m).map(x=>x[f]));
table('deltas','木|NashConv|Held|固定絶対差|席別偏り',[...el('case').options].map(z=>{const p=D.trees[z.value].panel;return `<tr><td>${z.text}</td>`+keys.map(f=>{const diff=p[a].map((v,i)=>v[f]-p[r][i][f]);return num(avg(diff),avg(diff),` (${diff.filter(x=>x<0).length}/4)`)}).join('')+'</tr>'}));
el('meta').innerHTML=t.train.map((x,i)=>l<0||l===i?`<a href="study174-${k}-${'ab'[i]}.html" target="_blank" rel="noopener">${x.seed} 実レンジ</a>`:'').filter(Boolean).join(' ／ ')+`　各${t.boards}ボード、採点seed ${[...new Set(take('control').map(z=>z.draw))].join('・')}`;
table('scores','戦略|NashConv|Held|固定絶対差|席別偏り|符号付き',Object.entries(names).map(([m,n])=>`<tr class="${m===a?'on':''}"><td>${n}</td>`+keys.map(f=>num(score(m,f),score(m,f)-score(r,f))).join('')+num(score(m,'signed'))+'</tr>'));
table('space','木|初回 MiB|初回＋Open側|初回＋他席|全手番',[[el('case').selectedOptions[0].text,t.train[0]],['8人 Large',D.large]].map(([n,x])=>{const v=x.size,e=v.entry,w=e+v.opener+v.defender+(x.rows-Object.values(x.count).reduce((u,y)=>u+y,0))*169*8;return `<tr><td>${n}</td>`+[e,e+v.opener,e+v.defender,w].map(z=>`<td>${(z/1048576).toFixed(3)}</td>`).join('')+'</tr>'}));}
document.addEventListener('change',show);show();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    size=load(a.records/'opener-storage.json')
    if size['previous']!=checksum(a.records/'roles-storage.json'):
        raise ValueError('different large source')
    trees={c:matched(a.records,c) for c in CASES}
    for m in MODES:
        for b in ('control','entry','first'):
            pairs=[(x,y) for t in trees.values() for x,y in zip(t['panel'][m],t['panel'][b],strict=True)]
            print('PAIR_COUNT',m,b,[(k,sum(x[k]<y[k] for x,y in pairs),round(mean(x[k]-y[k] for x,y in pairs),7)) for k in FIELDS[:-1]])
    a.out.write_text(PAGE.replace('__DATA__',json.dumps(dict(trees=trees,large=size),allow_nan=False)),encoding='utf8')
