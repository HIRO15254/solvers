"""Actual time cutoffs, not interpolation between snapshots or assumed speedups."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from ordered_train import load
from packed_clock import PLANS,MODES
from used_rows_report import header


KEYS=('conv','held','absolute','signed','bias')


def seat_details(r,first):
    names=('BTN','SB','BB','CO')
    table=header('学習','席','固定した手','逸脱利得','固定絶対差','符号付き')
    baseline=r['paired']['base'][0]['seat']
    for i in (0,1):
        for seat in sorted(r['paired']['base'][0]['gains'],key=lambda s:(int(s)-3)%len(names)):
            count=len(baseline[seat]['classes']) if seat in baseline else 0
            table+=f'<tr><td>{first+i}</td><td>{names[int(seat)]}</td><td>{count or "対象外"}</td>'
            for k in ('gain','absolute','signed'):
                if k!='gain' and not count:
                    table+='<td>—</td>'
                    continue
                pair=[]
                for mode in MODES:
                    samples=[s for s in r['paired'][mode] if s['learner']==i]
                    if count and any(s['seat'][seat]['classes']!=baseline[seat]['classes'] for s in samples):
                        raise ValueError('fixed hand cohort changed')
                    pair.append(mean(s['gains'][seat] if k=='gain' else s['seat'][seat][k] for s in samples))
                table+=f'<td>{pair[0]:.5f} → {pair[1]:.5f}</td>'
            table+='</tr>'
    return '<details><summary>席別の変化（RFIのFoldがない席も逸脱利得に含む）</summary><div>'+table+'</tbody></table></div></details>'


def section(d,c):
    r=load(d/f'packed-clock-{c}.json')
    ref=load(d/f'packed-sign-{c}.json')
    budget,steps,first,seed=PLANS[c]
    bank=r['bank']
    if bank['sha256']['pf-all.json']!=ref['source'] or bank['eval_seed']!=seed:
        raise ValueError('wrong independent cohort or grading draws')
    game='3人60bb・2.5bb Open' if c=='R3' else '4人120bb・3bb Open'
    title=f'<h2>{game}｜第二pass {budget}秒　<a href="study138-{c}.html">時点別の実レンジ</a></h2>'
    table=header('学習','方式','完了反復','経過秒','次の反復完了秒',f'同一{steps}反復の秒数')
    stable=[]
    for i,x in enumerate(r['training']):
        if x['seed']!=first+i or x['budget']!=budget or x['steps']!=steps:
            raise ValueError('different training')
        lo=max(v['seconds'] for v in x['runs'].values())
        hi=min(v['next_seconds'] for v in x['runs'].values())
        stable.append(f'{x["seed"]}：{lo:.3f}秒以上、{hi:.3f}秒未満')
        for j,k in enumerate(MODES):
            t=x['runs'][k]
            if not (t['seconds']<=budget<t['next_seconds'] and t['strategy']==bank['profiles'][2*i+j]):
                raise ValueError('clock boundary or profile mismatch')
            tag='通常' if not j else '併用'
            table+=(f'<tr><td>{x["seed"]}</td><td>{tag}</td><td>{t["step"]}</td><td>{t["seconds"]:.3f}</td>'
                    f'<td>{t["next_seconds"]:.3f}</td><td>{t["final"]:.3f}</td></tr>')
    caption=(f'別学習 {ref["seed"]} の{ref["steps"]}反復の継続戦略で、固定した{ref["classes"]}件を含めて採点。'
             f'配りは {seed} と {seed+1} 各{bank["eval_boards"]}枚。各欄は通常 → 併用、単位bb。')
    score=header('学習','NashConv/人','Held/人','固定絶対差','符号付き','席別偏り')
    for i in (0,1,None):
        label='平均' if i is None else str(first+i)
        score+=f'<tr><td>{label}</td>'
        for key in KEYS:
            pair=[]
            for k in MODES:
                panel=r['paired'][k]
                if [(t['learner'],t['draw']) for t in panel]!=[(j,s) for j in (0,1) for s in (seed,seed+1)]:
                    raise ValueError('wrong sample indices')
                value=mean(x[key] for x in panel if i is None or x['learner']==i)
                if i is None and value!=r['summary'][k][key]:
                    raise ValueError('inconsistent average')
                pair.append(value)
            left,right=pair
            cls='equal' if left==right else ('down' if abs(right)<abs(left) else 'up')
            score+=f'<td class="{cls}">{left:.5f} → {right:.5f}</td>'
        score+='</tr>'
    print(c,[(x['seed'],*[x['runs'][k]['step'] for k in MODES]) for x in r['training']],
          [(k,*[round(r['summary'][m][k],6) for m in MODES]) for k in KEYS])
    band='今回の計測で両方式の反復数が表と同じになる時間枠（概算）　'+' ／ '.join(stable)+'。'
    return title+'<div>'+table+'</tbody></table></div><p>'+band+'</p><p>'+caption+'</p><div>'+score+'</tbody></table></div>'+seat_details(r,first)


def page(a):
    sections=''.join(section(a.records,c) for c in a.cases)
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>同じ学習時間での独立採点</title>
<style>body{{font:14px/1.65 system-ui;color:#173246;max-width:1100px;padding:16px;margin:auto}}a{{color:#075f80}}h1{{font-size:1.5rem}}h2{{font-size:1.16rem;border-top:1px solid #bfd4de;padding-top:14px}}div{{overflow:auto}}table{{border-collapse:collapse;width:100%;white-space:nowrap;font-variant-numeric:tabular-nums}}td,th{{padding:5px 7px;text-align:right;border-bottom:1px solid #d4dfea}}td:first-child,th:first-child{{text-align:left}}th{{background:#eaf3f7}}tr:nth-child(even){{background:#f4f8fa}}.down{{color:#00644e}}.up{{color:#9a3a11}}p{{margin:8px 0}}</style>
<a href="./">進捗とLarge</a>　<a href="study137.html">同一反復での照合</a>　<a href="study136.html">8人での走査時間</a>
<h1>勝敗順＋同時精算で、同じ秒数のPFはどこまで進むか</h1>
<p>同一の学習で通常→併用、次の学習は逆順。16分位・32枚、第一pass 2回は時間枠の外。第二passで制限秒数以内に完了した最後の反復を比較しました。別に同じ反復まで進めた出力も照合しています。停止点の比較は学習時間だけで、起動・採点・保存を含みません。</p>
<p>両方式のPFを同じ別学習のHU・3人表に接続。RFIのOpen率10〜90%の席と手も、その別学習で選びました。符号付きはOpen−Fold、席別偏りは席内の平均の絶対値を集計。重みはコンボ数×Open率×Fold率です。色は差の大きさが小さくなった場合が緑、大きくなった場合が茶です。</p>
{sections}
<p>学習ごとの差を残しています。同じPFを2回採点したことは独立な学習2回にはなりません。この短い測定で、全ての木や長時間の学習に同じ効果があるとは判断できません。</p></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('cases',nargs='+',choices=PLANS)
    a=p.parse_args()
    a.output.write_text(page(a),encoding='utf-8')
