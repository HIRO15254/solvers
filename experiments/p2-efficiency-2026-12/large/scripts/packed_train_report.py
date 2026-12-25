"""Matched optimizer trials with the timing boundary and precision controls shown together."""
from argparse import ArgumentParser
from pathlib import Path

from ordered_train import load
from used_rows_report import cell,header


def compare(records,case):
    games=[load(records/f'packed-train-{case}-{g}.json') for g in 'ab']
    for x,g in zip(games,'ab',strict=True):
        if (x['learner']!=g or x['case']!=case or x['order']!=(['base','packed'] if g=='a' else ['packed','base'])
                or x['binaries']!=games[0]['binaries'] or len(x['proof']['sha256'])!=8 or len(x['proof']['scores'])!=2):
            raise ValueError('unexpected learner, binary or endpoint')
        if case!='R4' and x['proof']!=load(records/f'active-rows-{case}-{g}.json')['proof']:
            raise ValueError('different historical solution')
    n=int(case[1])
    title='3人60bb・2.5bb Open' if n==3 else '4人120bb・3bb Open'
    level=16 if case[0]=='R' else 4
    link={'P3':132,'P4':132,'R3':135,'R4':137}[case]
    h=f'<h2>{title}・{level}分位・学習{x["boards"]}枚　<a href="study{link}-{case}.html">実レンジ</a></h2>'
    table=header('時間の区間',*[f'学習 {r["seed"]}' for r in games],'通常 合計秒','併用 合計秒','増減')
    for key,label in [('board_preparation','ボード準備'),('postflop','Postflop学習'),('t3','3人表（変更なし）'),
                      ('training','両passの学習'),('evaluation','標準の採点'),('wall','全体')]:
        a,b=[[r['time'][k][key] for r in games] for k in ('base','packed')]
        diffs=[100*(y/q-1) for q,y in zip(a,b,strict=True)]
        delta=100*(sum(b)/sum(a)-1)
        print(case,key,round(sum(a),5),round(sum(b),5),*[round(v,3) for v in (*diffs,delta)])
        table+=f'<tr><td>{label}</td>'+''.join(cell(d) for d in diffs)+f'<td>{sum(a):.4f}</td><td>{sum(b):.4f}</td>'+cell(delta)+'</tr>'
    return h+'<div>'+table+'</tbody></table></div>'


def page(a):
    body=''.join(compare(a.records,c) for c in a.cases)
    metrics=header('条件','固定した手','NashConv/人','Held/人','絶対差','符号付き','席別偏り')
    for c in a.cases:
        s=load(a.records/f'packed-sign-{c}.json')
        if s['case']!=c or len(s['samples'])!=4:
            raise ValueError('incomplete price checks')
        metrics+=f'<tr><td>{c[1]}人・{16 if c[0]=="R" else 4}分位</td><td>{s["classes"]}</td>'
        for k in ('conv','held','absolute','signed','bias'):
            metrics+=f'<td>{s["mean"][k]:+.5f}</td>' if k=='signed' else f'<td>{s["mean"][k]:.5f}</td>'
        metrics+='</tr>'
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>同時精算の採点・保存込み比較</title>
<style>body{{font:15px/1.6 system-ui;color:#19354a;padding:16px;margin:auto;max-width:1100px}}a{{color:#15668a}}h1{{font-size:1.45rem}}h2{{font-size:1.12rem;margin-top:23px}}div{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap;width:100%;font-variant-numeric:tabular-nums}}td,th{{text-align:right;padding:5px 8px;border-bottom:1px solid #d4dfea}}td:first-child,th:first-child{{text-align:left}}th,tr:last-child{{background:#ebf3f7;font-weight:600}}.faster{{color:#00644e}}.slower{{color:#98360f}}p{{margin:8px 0}}</style>
<a href="./">進捗とLarge</a>　<a href="study136.html">8人の走査だけの比較</a>
<h1>勝敗順のデータとFold・Call同時精算｜学習・採点・保存</h1>
<p>同じ入力で通常→併用、別の学習で逆順。全比較でPF・HU・行動EVなど8ファイルのハッシュと逸脱・Held・全席の評価が一致。レンジの差は計算方法によるものではなく、学習用の配札が違うためです。</p>
<p>4分位は第一2＋第二12回、16分位は第一2＋第二8回。各学習を16枚ずつ別の2組で採点しました。短い動作比較なので、表示値は十分に収束した戦略の精度ではありません。</p>
<p>マイナスが短縮。学習の内訳と合計は重複します。全体は起動から追加の採点・保存まで。3人表は変更対象外であり、短い計測のばらつきを見るために掲載しています。</p>
<h2>両方式で一致した精度（bb）</h2>
<p>手の選択は別の学習（3人80回、4人56回）でOpen率10〜90%の席と手に固定。Open−Foldをコンボ数×Open率×Fold率で重み付けし、席別偏りは席内の符号付き平均の絶対値を同じ重みで集計。2学習×2採点の平均です。評価の配札は学習とは別で、HU戦略そのものは各学習のものです。</p>
<div>{metrics}</tbody></table></div>
{body}</html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('cases',nargs='+')
    a=p.parse_args()
    a.output.write_text(page(a),encoding='utf-8')
