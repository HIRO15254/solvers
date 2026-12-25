"""Separate gains with an alternate cohort from directional changes on the learner's own hands."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from ordered_report import validate
from pure_horizon import plan
from screen import checksum
from split_root import PARTS,load


LABELS={'A':'4人150bb Ante','B':'3人100bb'}
NAMES={'root':'平方根平均','suffix':'後半だけ'}
FIELDS=('conv','held','absolute','bias','signed')


def render(records):
    headings=[]
    metrics={k:[] for k in PARTS}
    for c,label in LABELS.items():
        doc=load(records/f'split-transfer-{c}.json')
        validate(doc,plan(c)[4])
        if doc['source']!=checksum(records/f'pure-horizon-{c}.json'):
            raise ValueError('source changed')
        pairs=doc['paired']
        for i,t in enumerate(doc['training']):
            g=t['learner']
            learner=label+'・'+str(t['seed'])
            headings.append(f'<tr><td><a href="study158-{c}-{g}.html">{learner}</a></td><td>{t["first"]} / {t["last"]}</td>'
                            f'<td>{doc["bank"]["eval_boards"]}×2</td><td>{t["fraction"]:.2%}</td>'
                            f'<td>{t["missing"]/t["total"]:.2%}</td><td>{1000*t["seconds"]:.1f}</td></tr>')
            for k in PARTS:
                def score(m,alt,f):
                    sample=[r for r in pairs[m] if r['learner']==i]
                    if len(sample)!=2:
                        raise ValueError('incomplete draw pair')
                    return mean((r['other'] if alt else r)[f] for r in sample)
                delta=[score(k,False,f)-score('all',False,f) for f in FIELDS]
                delta.extend(score(k,True,f)-score('all',True,f) for f in FIELDS[2:])
                metrics[k].append((learner,delta))
                print('TRANSFER_DELTA',c,g,k,*[round(x,7) for x in delta])
    panels=[]
    for k,values in metrics.items():
        rows=[]
        for learner,d in values:
            cells=''.join(f'<td class="{"" if i in (4,7) else "down" if v<0 else "up" if v>0 else ""}">{v:+.6f}</td>' for i,v in enumerate(d))
            rows.append(f'<tr><td>{learner}</td>{cells}</tr>')
        wins=[sum(d[i]<0 for _,d in values) if i not in (4,7) else None for i in range(8)]
        print('TRANSFER_WINS',k,wins)
        rows.append('<tr><th>改善した学習</th>'+''.join('<td></td>' if n is None else f'<th>{n}/4</th>' for n in wins)+'</tr>')
        panels.append(f'<tbody id="{k}"'+(' hidden' if k=='suffix' else '')+'>'+''.join(rows)+'</tbody>')
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>別人数での二期間平均</title><style>
body{{font:15px/1.5 system-ui;max-width:1220px;margin:16px auto;padding:0 12px;color:#193b4d}}a{{color:#135979}}h1{{font-size:1.35rem}}h2{{font-size:1.08rem}}div{{overflow:auto}}select{{font:inherit;padding:4px}}table{{margin:10px 0;width:100%;font-size:14px;font-variant-numeric:tabular-nums;white-space:nowrap;border-collapse:collapse}}td,th{{border-bottom:1px solid #dce5e7;padding:6px;text-align:right}}td:first-child,th:first-child{{text-align:left}}th{{background:#ebf2f6}}thead tr:first-child th{{text-align:center}}.up{{color:#9a3719}}.down{{color:#006345}}</style>
<a href="./">進捗とLarge</a>　<a href="study157.html">前回の3人241回</a>
<h1>学習を二期間に分ける方法を4人と別の3人に移す</h1>
<p>同じ学習の序盤とその後で、確率の平方根を平均して二乗・正規化する方法と、後半だけを使う方法を比べます。各戦略の評価先は学習とは別の固定された継続戦略です。</p>
<label>通常平均との差 <select id="which">{''.join(f'<option value="{k}">{v}</option>' for k,v in NAMES.items())}</select></label>
<div><table><thead><tr><th rowspan="2">条件・学習seed</th><th colspan="2">全席・1人あたり</th><th colspan="3">本人の通常戦略で固定</th><th colspan="3">別学習の通常戦略で固定</th></tr>
<tr><th>逸脱</th><th>Held</th><th>絶対差</th><th>偏り</th><th>符号</th><th>絶対差</th><th>偏り</th><th>符号</th></tr></thead>{''.join(panels)}</table></div>
<p>表示は2組の平均差、単位bb。緑は減少。符号はOpen−Fold、偏りは席ごとに符号の平均の絶対値を取ってから平均。固定手の選び方を変えても全席の逸脱は同じです。</p>
<h2>実レンジと分割の条件</h2>
<div><table><thead><tr><th>比較レンジ</th><th>序盤 / 全反復</th><th>独立ボード</th><th>初手の序盤重み</th><th>後半に本人到達なし</th><th>変換ms</th></tr></thead><tbody>{''.join(headings)}</tbody></table></div>
<p>後半に本人が到達しない手番と手では通常の確率を維持。変換時間には元の2時点の読込と平方根平均の保存を含み、学習中に序盤を別途保存する時間は含みません。人数のほか、学習の長さや採点先も前回と異なります。</p>
<script>const s=document.getElementById('which');s.onchange=()=>{{for(const b of document.querySelectorAll('tbody[id]'))b.hidden=b.id!==s.value}}</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(render(a.records),encoding='utf-8')
