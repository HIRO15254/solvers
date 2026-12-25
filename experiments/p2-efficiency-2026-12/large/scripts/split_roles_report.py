"""Paired initial-only versus return-only effects in four trees."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from common_transfer_report import KEYS,checked
from split_roles import CASES,FIELDS,MODES,checksum,load


def collect(root,c):
    old=checked(root,c)
    archive=root/f'common-grade-{c}.json'
    grade=load(root/f'roles-grade-{c}.json')
    meta=root/f'roles-parts-{c}.json'
    runs=load(meta)
    prices=grade['prices']
    if (grade['source']!=checksum(archive) or grade['exports']!=checksum(meta) or
            any(prices[k]!=load(archive)['prices'][k] for k in KEYS) or
            prices['profiles']!=[t[m] for t in runs for m in MODES]):
        raise ValueError('evaluation mismatch')
    for t,r in zip(runs,old['runs'],strict=True):
        if (any(t[k]!=r[k] for k in ('seed','control','first')) or t['error']>1e-10 or
                t['drift']>1e-9 or not 0<t['entry_bytes']<t['full_bytes'] or
                not 0<t['entry_changed']<=t['choices']<=t['initial']<t['rows']):
            raise ValueError('profile mismatch')
    panel={k:old['panel'][k] for k in ('control','first')}
    panel.update(grade['panel'])
    for m,rows in panel.items():
        for u,v in zip(rows,panel['control'],strict=True):
            if (any(u[k]!=v[k] for k in ('learner','draw')) or u['seat'].keys()!=v['seat'].keys() or
                    any(u['seat'][s][k]!=v['seat'][s][k] for s in u['seat'] for k in ('classes','weight'))):
                raise ValueError('unmatched fixed hands')
        print('ROLES_MEAN',c,m,[round(mean(r[k] for r in rows),8) for k in FIELDS])
    return dict(panel=panel,runs=runs,boards=prices['eval_boards'])


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>二期間補正｜初回だけで足りるか</title><style>
body{font:15px/1.6 system-ui;margin:auto;padding:16px;max-width:990px;color:#163341;background:#fcfdfe}h1{font-size:23px;margin:10px 0}h2{font-size:18px;margin-bottom:5px}p{margin:7px 0}a{color:#075992}label{display:inline-block;margin:2px 10px 2px 0}select{font-size:15px;padding:4px}section{overflow:auto}table{width:100%;white-space:nowrap;border-collapse:collapse;font-variant-numeric:tabular-nums}th,td{padding:4px 9px;text-align:right;border-bottom:1px solid #d5dfe3}th:first-child,td:first-child{text-align:left}thead{background:#e2edf5}.up{color:#b23616}.down{color:#086053}small{color:#46596c}aside{border-left:4px solid #147a72;padding:8px 12px;background:#e9f6f5;margin:8px 0}
</style><main><a href="/">進捗</a>　<a href="study172.html">8人の偏り</a><h1>二期間補正｜初回だけで足りるか</h1>
<aside id="space"></aside><p>初回とは、その席が最初に判断する場面。先に誰かがレイズしている場合も含みます。再行動は同じ席に手番が戻った後。全手番は両方を変え、初回だけ行動ごとの総コンボ量を保ちます。</p>
<label>候補 <select id="candidate"><option value="entry">初回のみ</option><option value="return">再行動のみ</option><option value="first">全手番</option></select></label>
<label>比較元 <select id="base"><option value="control">通常</option><option value="first">全手番</option><option value="entry">初回のみ</option><option value="return">再行動のみ</option></select></label>
<h2>候補 − 比較元（bb、2学習 × 2ボード組の平均）</h2><section id="diff"></section>
<small>括弧内は低下した組数。緑は低下、赤は増加。独立した継続戦略と固定手を使用。同じ学習のボード違いは独立な学習ではありません。</small>
<h2>評価値と実レンジ</h2>
<label>木 <select id="tree"><option value="B">3人100bb・241回</option><option value="I">3人80bb Ante・241回</option><option value="N3">3人60bb・81回</option><option value="N4">4人120bb Ante・57回</option></select></label>
<label>学習 <select id="learner"><option value="-1">両方</option><option value="0">学習1</option><option value="1">学習2</option></select></label>
<label>ボード <select id="board"><option value="-1">2組平均</option><option value="0">組1</option><option value="1">組2</option></select></label>
<p id="info"></p><section id="values"></section>
<small>逸脱とHeldは1席あたり。交差採点のHeldは負になる場合があります。Open − Foldの絶対差と席別偏りは、独立学習のOpen頻度10〜90%の固定手をコンボ数 × p × (1−p)で加重。符号付き平均は方向を示します。</small>
<section id="views"></section><small>補正対象は複数の行動を持つ初回判断。容量は序盤の倍精度行動累積値だけで、エンジン全体のメモリではありません。8人での初回限定の精度は未測定。</small></main>
<script>
const D=__DATA__,el=k=>document.getElementById(k),val=k=>el(k).value,keys=['conv','held','absolute','bias'],labels={control:'通常',entry:'初回のみ',return:'再行動のみ',first:'全手番'},avg=v=>v.reduce((a,b)=>a+b,0)/v.length,fmt=(v,d=0,s='')=>`<td class="${d<0?'down':d>0?'up':''}">${v.toFixed(7)}${s}</td>`,put=(k,h,rows)=>el(k).innerHTML=`<table><thead><tr>${h.split('|').map(x=>`<th>${x}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table>`;
const space=D.space;el('space').textContent=`8人Largeの追加記録量（計算上）：${(space.full_bytes/2**20).toFixed(2)} → ${(space.entry_bytes/2**20).toFixed(2)} MiB。${space.rows.toLocaleString()}判断のうち、最初の手番で選択肢がある${space.choices}判断だけを保存。`;
function draw(){const c=val('candidate'),b=val('base'),x=val('tree'),l=+val('learner'),d=+val('board'),t=D.trees[x],selected=m=>t.panel[m].filter((r,i)=>(l<0||r.learner===l)&&(d<0||i%2===d)),get=(m,k)=>avg(selected(m).map(v=>v[k]));
put('diff','木|NashConv|Held|固定絶対差|席別偏り',[...el('tree').options].map(o=>{const a=D.trees[o.value].panel;return `<tr><td>${o.text}</td>`+keys.map(k=>{const ds=a[c].map((v,i)=>v[k]-a[b][i][k]);return fmt(avg(ds),avg(ds),` (${ds.filter(z=>z<0).length}/4)`)}).join('')+'</tr>'}));
const v=selected('control');el('info').textContent=`各${t.boards}ボード、採点seed ${[...new Set(v.map(z=>z.draw))].join('・')}。固定${Object.values(v[0].seat).reduce((s,i)=>s+i.classes.length,0)}組。`;
put('values','方式|NashConv|Held|固定絶対差|席別偏り|符号付き',Object.entries(labels).map(([m,title])=>`<tr><td>${title}</td>`+keys.map(k=>fmt(get(m,k),get(m,k)-get(b,k))).join('')+fmt(get(m,'signed'))+'</tr>'));
put('views','学習seed・4戦略|補正対象|全判断|初回記録 KiB|全記録 KiB',t.runs.map((r,i)=>l<0||l===i?`<tr><td><a href="study173-${x}-${'ab'[i]}.html" target="_blank" rel="noopener">${r.seed} 実レンジ</a></td><td>${r.choices}</td><td>${r.rows}</td><td>${(r.entry_bytes/1024).toFixed(1)}</td><td>${(r.full_bytes/1024).toFixed(1)}</td></tr>`:''));}
document.addEventListener('change',draw);draw();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    record=dict(space=load(args.records/'roles-storage.json'),trees={c:collect(args.records,c) for c in CASES})
    for m,b in (('entry','control'),('return','control'),('first','control'),('entry','first')):
        pairs=[(x,y) for t in record['trees'].values() for x,y in zip(t['panel'][m],t['panel'][b],strict=True)]
        print('ROLES_COUNT',m,b,[(k,sum(x[k]<y[k] for x,y in pairs)) for k in FIELDS[:-1]])
    args.output.write_text(PAGE.replace('__DATA__',json.dumps(record,allow_nan=False)),encoding='utf8')
