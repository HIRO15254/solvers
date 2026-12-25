"""Report paired full solves separately from classifier-only recomputation probes."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from holdout_transfer import CASES
from ordered_train import load
from screen import checksum


def read_pair(records,c,g):
    t=load(records/f'sibling-bucket-{c}-{g}.json')
    q=load(records/f'sibling-bucket-{c}-a-check.json')
    _,steps,first,boards,n,start,draw=CASES['N'+c[1]]
    i='ab'.index(g)
    if c.startswith('P'):
        first,steps,boards,n=2,12,6,16
    expected={'input.toml',f'prefix-{first}.json','pf-all.json','training.jsonl.zst','hu-all.bin.zst','frozen-tables.bin',
              f'all-all-{draw}.jsonl.zst',f'all-all-{draw+1}.jsonl.zst'}
    if (t['case']!=c or t['learner']!=g or t['seed']!=start+10*i or t['steps']!=steps or t['boards']!=boards or
            t['eval_boards']!=n or t['eval_seed']!=draw or set(t['proof']['sha256'])!=expected or
            q['checked_at_least']<1 or q['binary']!=t['binary'] or t['order']!=[['base','reuse'],['reuse','base']][i]):
        raise ValueError('incomplete or unmatched solver evidence')
    if c.startswith('N'):
        ref=records/f'holdout-transfer-{c}.json'
        old=load(ref)
        if (checksum(ref)!=t['holdout'] or old['training'][i]['profiles']['all']!=t['proof']['sha256']['pf-all.json'] or
                t['independent']!=old['paired']['all'][2*i:2*i+2]):
            raise ValueError('different independently graded profile')
    for k in ('hu','train','wall'):
        if not t['time']['base'][k]>0 or t['ratio'][k]!=t['time']['base'][k]/t['time']['reuse'][k]:
            raise ValueError('different timing comparison')
    return t,q['checked_at_least']


def panel(records,c):
    (a,n),(b,m)=[read_pair(records,c,g) for g in 'ab']
    if n!=m or a['binary']!=b['binary']:
        raise ValueError('different binaries or mismatched checks')
    rows=[]
    ratios=[]
    for key,title in [('hu','Postflop学習'),('train','両passの学習'),('wall','起動・評価・保存込み')]:
        cells=[]
        for group in [[a],[b],[a,b]]:
            x,y=[sum(t['time'][v][key] for t in group) for v in ('base','reuse')]
            pct=100*(y/x-1)
            cells.append(f'<td>{x:.3f} → {y:.3f} <b class="{"good" if pct<0 else "bad"}">{pct:+.2f}%</b></td>')
            if len(group)>1:
                ratios.append((round(x,4),round(y,4),round(pct,3)))
        rows.append(f'<tr><td>{title}</td>{"".join(cells)}</tr>')
    print('SIBLING_PANEL',c,n,ratios,flush=True)
    name='3人60bb・2.5bb Open' if c[1]=='3' else '4人120bb・Ante 1・3bb Open'
    description='相手別の段階なし' if c[0]=='N' else '相手別4段階・低SPRは2段階'
    if c[0]=='N':
        figures=[mean(r[k] for t in (a,b) for r in t['independent']) for k in ('conv','absolute','signed','bias')]
        stats='独立採点済みの通常版PFと一致。NashConv/人 {:.6f}、固定絶対差 {:.6f}、符号 {:+.6f}、席別偏り {:.6f} bb。'.format(*figures)
        target=f'holdout-transfer-{c}.html'
        anchor='実レンジ（通常）'
    else:
        stats='ここでは計算の一致だけを調べています。相手別の分類なしの戦略と強さを比較したものではありません。'
        target=f'study132-{c}.html'
        anchor='実レンジ'
    return f'''<section><h2>{name}・{description}　<a href="{target}" target="_blank" rel="noopener">{anchor}</a></h2>
    <p>最終段階{a['steps']}回、学習{a['boards']}ボード、採点{a['eval_boards']}ボード×2。別の短い確認用実行で少なくとも{n:,}判断の全対象コンボを分類し直し、一致。</p>
    <div><table><thead><tr><th>区間</th><th>学習 {a['seed']}</th><th>学習 {b['seed']}</th><th>2学習合計</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>
    <p>{stats}</p><details><summary>一致を調べた出力のSHA-256</summary><div><table><thead><tr><th>項目</th><th>学習 {a['seed']}</th><th>学習 {b['seed']}</th></tr></thead><tbody>'''+''.join(
        f'<tr><td>{key}</td><td>{x}</td><td>{b["proof"]["sha256"][key]}</td></tr>' for key,x in a['proof']['sha256'].items())+'</tbody></table></div></details></section>'


HEAD='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>HUの分位再利用</title>
<style>body{max-width:1120px;margin:auto;padding:16px;font:15px/1.56 system-ui;color:#18374b}a{color:#125b85}h1{font-size:1.48rem}h2{font-size:1.16rem;margin:12px 0 4px}p{margin:7px 0}table{width:100%;white-space:nowrap;border-collapse:collapse;font-variant-numeric:tabular-nums}th,td{text-align:right;padding:5px 7px;border-bottom:1px solid #c8dce7}th:first-child,td:first-child{text-align:left}th{background:#eaf4f8}.good{color:#106544}.bad{color:#9b3818}section{border-top:1px solid #bfd6e2;margin-top:14px}div{overflow:auto}summary{cursor:pointer}details table{font:13px monospace}</style>
<a href="./">進捗とLarge</a>　<a href="study131.html">独立評価と固定混合手</a>
<h1>HUで同じ側に手番が回るとき、手の強さの順位を再利用する</h1>
<p>たとえばチェックされた場合とベットされた場合で、自分のレンジが同じなら、その中での強さの順位も同じです。相手のレンジは変わるため、相手に対する勝率は毎回計算します。相手別分類を使うRiverは従来どおりです。</p>
<p>秒数は通常 → 再利用。マイナスが短縮。最初の学習では通常を先に、次は順序を逆にして、同じ実行ファイルで比較。2台ではなく1台のPC上で3人と4人の低優先度ジョブを並行実行したため、小差は負荷によって逆転し得ます。</p>
<p>各組でPF・HU・3人表・学習記録・採点EVを含む8ファイルと全席の評価を照合。8人Largeの所要時間を予測するものではありません。</p>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('public',type=Path)
    p.add_argument('cases',nargs='+',choices=('N3','N4','P3','P4'))
    a=p.parse_args()
    body=HEAD+''.join(panel(a.records,c) for c in a.cases)
    (a.public/'study132.html').write_text(body+'</html>',encoding='utf-8')
