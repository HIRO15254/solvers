"""Keep profile preparation, HU training and wall time separate."""
from argparse import ArgumentParser
from pathlib import Path

from ordered_train import load
from used_rows import summary


def cell(delta):
    return f'<td class="{"faster" if delta<0 else "slower"}">{delta:+.2f}%</td>'


def header(*cols):
    return '<table><thead><tr>'+''.join(f'<th>{k}</th>' for k in cols)+'</tr></thead><tbody>'


def profile(r):
    table=header('枚数','学習用ボード','変換した要素','通常 ms','選択 ms','変化','短縮した組')
    for count in (8,32):
        items=[x for x in r['samples'] if x['count']==count]
        if len(items)!=16 or r['by_boards'][str(count)]!=summary(items):
            raise ValueError('incomplete profile timings')
        for seed in (13401,13402,None):
            sub=[x for x in items if seed is None or x['seed']==seed]
            t=summary(sub)
            table+=(f'<tr><td>{count}</td><td>{seed or "合計"}</td><td>{t["share"]:.1%}</td>'
                    f'<td>{t["base_ns"]/1e6:.2f}</td><td>{t["reuse_ns"]/1e6:.2f}</td>'
                    +cell(t['delta'])+f'<td>{t["shorter"]} / {len(sub)}</td></tr>')
    return table+'</tbody></table>'


def training(records,case):
    matches=[load(records/f'active-rows-{case}-{g}.json') for g in 'ab']
    labels={'P3':'3人 60bb','P4':'4人 120bb','R3':'3人 60bb','R4':'4人 120bb'}
    for r,g in zip(matches,'ab',strict=True):
        if (r['case']!=case or r['learner']!=g or len(r['proof']['sha256'])!=8 or
                r['binary']!=matches[0]['binary'] or len(r['proof']['scores'])!=2):
            raise ValueError('incomplete endpoint')
        if case.startswith('P') and r['proof']!=load(records/f'sibling-bucket-{case}-{g}.json')['proof']:
            raise ValueError('different control')
    r=matches[0]
    levels=16 if case[0]=='R' else 4
    link=f'study135-{case}.html' if levels==16 else f'study132-{case}.html'
    print(case,'controls',r['seed'],matches[1]['seed'])
    title=f'<h3>{labels[case]}・{levels}分位・{r["boards"]}枚・第二pass {r["steps"]}回　<a href="{link}">実レンジ</a></h3>'
    table=header('対象','学習1','学習2','通常 合計秒','選択 合計秒','変化')
    for key,label in [('hu','Postflop学習'),('train','両passの学習'),('wall','全部込み')]:
        a,b=[[x['time'][mode][key] for x in matches] for mode in ('full','subset')]
        d=100*(sum(b)/sum(a)-1)
        print(key,sum(a),sum(b),d)
        table+=f'<tr><td>{label}</td>'+''.join(cell(100*(y/x-1)) for x,y in zip(a,b,strict=True))
        table+=f'<td>{sum(a):.3f}</td><td>{sum(b):.3f}</td>'+cell(d)+'</tr>'
    return title+table+'</tbody></table>'


def panel(a):
    full=''.join(training(a.records,c) for c in a.cases)
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>使える手札分類だけを確率に変換</title>
<style>body{{font:15px/1.6 system-ui;color:#173649;padding:16px;margin:auto;max-width:1040px}}a{{color:#15668a}}h1{{font-size:1.55rem}}h2{{font-size:1.28rem}}h3{{font-size:1.05rem}}div{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap;width:100%;font-variant-numeric:tabular-nums}}td,th{{text-align:right;padding:6px 9px;border-bottom:1px solid #d4dfea}}td:first-child,th:first-child{{text-align:left}}th{{background:#ebf3f7}}.faster{{color:#00644e}}.slower{{color:#98360f}}p{{margin:8px 0}}</style>
<a href="./">進捗と実レンジ</a>　<a href="study133.html">Largeの抽出地点</a>
<h1>今回のボードで使える行だけを行動確率に変換</h1>
<p>手番ごとの戦略更新を残し、今回配られない種類のフロップに対応する行の変換を省きます。配られたフロップでは、全ての手の強さ、勝率の段階、ドローの種類を残します。マイナスが短縮です。</p>
<h2>8人Largeの8地点｜行動確率を用意する時間だけ</h2>
<div>{profile(load(a.records/'used-rows.json'))}</div>
<p>1,000回時点のPFを使用。HUは1回予熱した状態。通常・選択を各4回、順序を反転し、行選びを含めて計測。選ばない行を非数にした別走査も含め、全32組で両席の価値と更新が一致。ここから求解全体の短縮率は推定しません。</p>
<h2>別の木での学習と評価</h2>
<p>全組でPF・HU・学習値・EV等の8ファイルと全席の採点を照合。1回目は通常が先、2回目は選択が先。全部込みは起動・採点・保存を含みます。並列実行や他の負荷で数％の差は逆転しえます。実レンジは手法間ではなく別の学習同士の差です。</p>
<div>{full or '計測後に掲載します。'}</div></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('cases',nargs='*')
    a=p.parse_args()
    a.output.write_text(panel(a),encoding='utf-8')
