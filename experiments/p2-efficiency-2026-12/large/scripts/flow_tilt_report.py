"""Compare flow tilt with direct export and with the real next update."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from fixed_bank_cohorts import FIELDS,LABELS,load
from flow_tilt import CASES_TILT
from used_rows_report import header


def delta(trial,base):
    return ''.join(f'<td class="{"down" if trial[k]<base[k] else "up"}">{trial[k]-base[k]:+.6f}</td>'
                   if k!='signed' else f'<td>{base[k]:+.5f} → {trial[k]:+.5f}</td>' for k in FIELDS)


def table(data,baseline,control):
    body=header('木','固定手','NashConv/人','Held/人','固定絶対差','符号付き（対照 → 新）','席別偏り')
    for c,item in data.items():
        body+=f'<tr><td>{LABELS[c]}</td><td>{sum(baseline[c]["counts"].values())}</td>'
        body+=delta(item['averages'],baseline[c]['summary'][control])+'</tr>'
    return '<div>'+body+'</tbody></table></div>'


def learners(data,baseline):
    body=header('実レンジ','総費用/1反復','NashConv/人','Held/人','固定絶対差','符号付き（全補正 → 新）','席別偏り')
    for c,item in data.items():
        for i,t in enumerate(item['training']):
            def avg(panel):
                return {k:mean(x[k] for x in panel if x['learner']==i) for k in FIELDS}
            cost=(t['wall']+t['save_pure'])/t['next_seconds']
            link=f'study141-{c}-{"ab"[i]}.html'
            body+=f'<tr><td><a href="{link}">{LABELS[c]}・{t["seed"]}</a></td><td>{cost:.1%}</td>'
            body+=delta(avg(item['samples']),avg(baseline[c]['paired']['both']))+'</tr>'
    return '<div>'+body+'</tbody></table></div>'


def page(root):
    baseline=load(root/'fixed-bank-cohorts.json')
    data={c:load(root/f'flow-tilt-{c}.json') for c in CASES_TILT}
    for c,d in data.items():
        if d['control']!=baseline[c]['sha256'] or any(t['relative_error']>1e-10 for t in d['training']):
            raise ValueError('baseline or volume changed')
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>配分総量を保つ検証</title>
<style>body{{max-width:1100px;padding:15px;margin:auto;font:14px/1.6 system-ui;color:#16384a}}h1{{font-size:1.4rem}}h2{{font-size:1.12rem;margin:15px 0 6px}}p{{margin:8px 0}}a{{color:#075e80}}div{{overflow:auto}}table{{width:100%;white-space:nowrap;font-variant-numeric:tabular-nums;border-collapse:collapse}}td,th{{padding:4px 6px;text-align:right;border-bottom:1px solid #d1dde2}}td:first-child,th:first-child{{text-align:left}}th,tr:last-child{{background:#edf5fa}}.down{{color:#00644e}}.up{{color:#9a3a11}}</style>
<a href="./">進捗とLarge</a>　<a href="study140.html">総量も減らした場合</a>　<a href="study139.html">全補正と通常の比較</a>
<h1>配分量を変えず、学習の前後で相関の高い行動対を優先</h1>
<p>学習結果を保存する際、両passで手の選び方が似ている行動対の配分を増やし、他で減らします。各木2学習、各2組の配り。全方式を同じ別学習のHU・3人表、同じ固定手で採点しました。最後の3人100bb・2.5xは、前の4種類とは別に選んだ確認条件です。</p>
<p>新方式 − 対照（bb）。緑は低下、茶は上昇。符号付きだけはOpen−Foldの値を表示。Heldは別標本で選んだ応答の利得推定で、負にもなります。</p>
<h2>対 全補正（従来の相殺＋配分）</h2>{table(data,baseline,'both')}
<h2>対 追加1反復</h2>{table(data,baseline,'following')}
<h2>学習ごとの結果と比較レンジ：対 全補正</h2>{learners(data,baseline)}
<p>総費用は相殺と保存、外部での読込・検査・変換・書出しの合計を次の1反復で割ったもの。学習本体や評価費用は含めません。8人は未適用です。</p></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(page(a.root),encoding='utf-8')
