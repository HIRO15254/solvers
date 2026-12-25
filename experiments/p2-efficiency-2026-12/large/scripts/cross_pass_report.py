"""Display both learned profiles against their controls; no score-dependent selection."""
from argparse import ArgumentParser
from pathlib import Path

from cross_pass import GAMES
from fixed_bank_cohorts import FIELDS,LABELS,checksum,load
from used_rows_report import header


def section(root,c):
    ref=load(root/'fixed-bank-cohorts.json')[c]
    path=root/f'cross-pass-{c}.json'
    gate=load(path)
    if ref['sha256']!=gate['control']:
        raise ValueError('unmatched control')
    arms={'通常':ref['summary']['all'],'全補正':ref['summary']['both'],'相関で縮小':gate['averages']}
    ctrl=load(root/f'cross-pass-controls-{c}.json')
    if checksum(path)!=ctrl['gate']:
        raise ValueError('different gated trial')
    arms.update({'同量を一律配分':ctrl['summary']['uniform'],'相殺のみ':ctrl['summary']['pure']})
    arms['追加1反復']=ref['summary']['following']
    links='　'.join(f'<a href="study140-{c}-{g}.html">学習 {s} の実レンジ</a>' for g,s in zip('ab',ref['learners'],strict=True))
    table=header('方式','NashConv/人','Held/人','固定絶対差','符号付き','席別偏り')
    for name,row in arms.items():
        table+=f'<tr><td>{name}</td>'
        for f in FIELDS:
            cls=''
            if name!='全補正' and f!='signed':
                cls='down' if row[f]<arms['全補正'][f] else 'up'
            table+=f'<td class="{cls}">{row[f]:.6f}</td>'
        table+='</tr>'
    ratios=' ／ '.join(f'{r["fraction"]:.1%}' for r in gate['training'])
    costs=' ／ '.join(f'{1e3*(r["wall"]+r["save_pure"]):.1f}ms' for r in gate['training'])
    return (f'<h2>{LABELS[c]}　{sum(ref["counts"].values())}件</h2><p>{links}</p><div>{table}</tbody></table></div>'
            f'<p>相関で残した移動量 {ratios}　相殺の出力＋読込・変換・保存 {costs}</p>')


def page(a):
    sections=''.join(section(a.root,c) for c in GAMES)
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>前後の学習で補正量を変える</title>
<style>body{{max-width:940px;padding:16px;margin:auto;font:14px/1.6 system-ui;color:#16384a}}h1{{font-size:1.45rem}}h2{{font-size:1.12rem;margin:16px 0 0;border-top:1px solid #c4d4db;padding-top:12px}}p{{margin:6px 0}}a{{color:#075e80}}div{{overflow:auto}}table{{width:100%;white-space:nowrap;font-variant-numeric:tabular-nums;border-collapse:collapse}}td,th{{padding:5px 7px;text-align:right;border-bottom:1px solid #d1dde2}}td:first-child,th:first-child{{text-align:left}}th,tr:nth-child(2){{background:#edf5fa}}.down{{color:#00644e}}.up{{color:#9a3a11}}</style>
<a href="./">進捗とLarge</a>　<a href="study139.html">全補正を6種類の木で比較</a>
<h1>第一・第二passで手の選び方が似た局面ほど強く補正する</h1>
<p>全補正は後悔値を使った相殺と、手ごとの行動確率の再配分です。相殺は変えず、配分量だけを行動対ごとに両passの相関で縮小しました。相関が正でない場合は配分しません。全4種類で通常よりNashConvは下がりましたが、全補正よりも改善幅が小さく、偏りが悪化する木も残りました。</p>
<p>各木2学習・各2回の採点。独立した別学習のHUと3人表、その別学習で選んだ混合手を固定。数値はbb。青地の全補正に比べて緑は改善、茶は悪化。符号付きはOpen−Foldです。同量を一律配分では、移動する量の合計だけを相関方式に合わせ、全ての行動対で同率に縮小します。</p>
{sections}
<p>移動量は本人の到達量を掛けた行動対ごとの移動幅の合計。後続判断の重みは配分前に固定。費用は保存戦略を使う外部処理の実測で、独立採点の時間を含みません。8人の戦略には未適用。</p></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(page(a),encoding='utf-8')
