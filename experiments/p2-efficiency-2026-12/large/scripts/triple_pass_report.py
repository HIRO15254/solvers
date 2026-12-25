"""Read the archived subgame comparisons; never change any strategy file."""
from argparse import ArgumentParser
import json
from pathlib import Path
from triple_pass import load,paired,times


def render(records):
    data={}
    for tag,label in [('public','公開解の到達量'),('standard','通常解の到達量')]:
        r=load(records/f'triple-pass-{tag}.json')
        data[label]=dict(arms=list(r['arms'].values()),cases=[dict(
            z=x['z'],n=x['nodes'],s=x['seed'],hits=x['triple'],
            t=[times(paired([x],m))['delta'] for m in (1,2,3)])
            for x in sorted(r['samples'],key=lambda x:(x['nodes'],x['z'],x['seed']))])
    return '''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>8人｜3択の計算をまとめる</title><style>
body{background:#0e1726;color:#e5ecfb;font:15px/1.6 system-ui;max-width:980px;margin:auto;padding:2vw}h1{font-size:clamp(22px,4vw,31px)}a,.fast{color:#7ce1c6}select{color:inherit;background:#1e2b43;font:inherit;padding:.3em}
table{font-variant-numeric:tabular-nums;border-collapse:collapse;width:100%;white-space:nowrap}td,th{padding:.4em .8em;border-bottom:1px solid #34425c;text-align:right}td:first-child,th:first-child{text-align:left}th{color:#a9beda}.slow{color:#ffb58f}section{overflow:auto}small{color:#b4c5de}a{margin-right:1em}
</style><a href="./">進捗</a><a href="solution-large.html">公開レンジ</a><a href="study143.html">今回の対照版</a>
<h1>8人Large｜3択の計算をまとめる</h1><p>PF 24,764判断はそのまま。到達量の異なる2つの保存解を入力に、同じHU部分木を計測。いずれも両席の根の値と後悔・平均の加算が全20組でビット一致。</p>
<label>入力　<select id="profile"></select></label><p>対照は勝敗順＋同時精算版。<span class="fast">負は時間短縮</span>、<span class="slow">正は延長</span>。地点数で重み付けし、抽出地点・配りを替えた4組でも比較。</p>
<section><table><thead><tr><th>3択での変更</th><th>加重時間差</th><th>短縮した組</th><th>地点①・配りA</th><th>①・B</th><th>②・A</th><th>②・B</th></tr></thead><tbody id="top"></tbody></table></section>
<h2>地点別の内訳</h2><small>到達は2番目と3番目を同時に用意、更新は3行動を一度に読み出す。適用数は相手の到達／自分の到達／自分の更新。各行は32ボード、各方式を往復2回。</small>
<section><table><thead><tr><th>地点</th><th>ノード数</th><th>配り</th><th>適用数</th><th>到達</th><th>更新</th><th>両方</th></tr></thead><tbody id="detail"></tbody></table></section>
<p>2,697地点を5階層に分けて各2地点。選んだ10地点は両方の入力で共通で、異なるゲームの再現試験ではない。HUの走査時間だけを測定。全体の求解時間やNashConvの改善を意味しない。</p>
<script>const data=PAYLOAD,sel=document.querySelector('#profile');for(const name of Object.keys(data))sel.add(new Option(name,name));
const change=x=>`<td class="${x<0?'fast':'slow'}">${x>0?'+':''}${x.toFixed(2)}%</td>`;
function show(){const d=data[sel.value];document.querySelector('#top').innerHTML=d.arms.map((a,i)=>`<tr><td>${['到達','更新','両方'][i]}</td>${change(a.weighted.delta)}<td>${a.quicker} / 20</td>${a.panels.flat().map(t=>change(t.delta)).join('')}</tr>`).join('');document.querySelector('#detail').innerHTML=d.cases.map(x=>`<tr><td>${x.z}</td><td>${x.n}</td><td>${x.s}</td><td>${x.hits.join(' / ')}</td>${x.t.map(change).join('')}</tr>`).join('')}
sel.onchange=show;show()</script></html>'''.replace('PAYLOAD',json.dumps(data,ensure_ascii=False))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(render(a.records),encoding='utf8')
