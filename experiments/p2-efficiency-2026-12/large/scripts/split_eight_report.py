"""Make the 8-max frozen-opponent comparison from the verified receipt."""
from argparse import ArgumentParser
import json
from pathlib import Path


PAGE = '''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>8人 Large｜本人だけが二期間補正した場合</title>
<style>
body{margin:auto;max-width:940px;padding:20px;font:15px/1.65 system-ui;color:#172c39;background:#fafbfc}a{color:#065999}h1{font-size:23px;margin:9px 0}h2{font-size:18px;margin:16px 0 4px}p{margin:6px 0}section{overflow:auto}table{border-collapse:collapse;font-variant-numeric:tabular-nums;width:100%;white-space:nowrap}th,td{padding:4px 10px;border-bottom:1px solid #d4dce3;text-align:right}th:first-child,td:first-child{text-align:left}thead,tr.on{background:#e4eef8}tr:last-child{font-weight:600}.pos{color:#006450}.neg{color:#af3617}select{font-size:15px;padding:5px;border-radius:4px}label{margin:0 14px 0 0}strong{color:#053e6c}small{display:block;color:#455665}aside{padding:7px 12px;border-left:4px solid #c48026;background:#fffaee;margin:8px 0}
</style><main><a href="/">進捗へ</a>　<a href="solution-large.html" target="_blank" rel="noopener">公開解の全レンジとEV</a>
<h1>8人 Large｜自分だけが補正したとき、得をするか</h1>
<p>150bb、1/1/1、Open 3bb。最終パス1,000回を350回で区切り、各席の最初の判断では行動別の総コンボ数を保つ。24,764判断・全169手を使用。</p>
<aside><b>金額は補正前からの増減（bb/100配札）。プラスが改善。</b> 相手7人・Postflop・評価用の到達補正を固定。各席を別々に変更した試算で、全員変更後のNashConvでも、観測勝率でもない。</aside>
<section><table id="summary"><thead><tr><th>補正する戦略</th><th>相手の解</th><th>本人の初手</th><th>再行動</th><th>合計</th><th>改善席</th></tr></thead><tbody></tbody></table></section>
<h2>選択した組の内訳</h2>
<label>本人 <select id="own"><option value="public">公開解</option><option value="standard">当初設定</option></select></label>
<label>相手 <select id="bank"><option value="public">公開解</option><option value="standard">当初設定</option></select></label>
<a id="viewer" target="_blank" rel="noopener">補正前後の実レンジを比較</a>
<p id="info"></p>
<section><table id="seat"><thead><tr><th>自席</th><th>初めての手番</th><th>2度目以降</th><th>合計</th></tr></thead><tbody></tbody></table></section>
<small>初めての手番には、前の席が既にレイズした場面も含む。再行動の寄与は、本人が変更後の戦略でそこまで到達する確率を使う。</small>
<h2>変更する範囲を分けると</h2><p id="stage"></p>
<small>未レイズ時だけの変更と、レイズ後だけの変更を別々に計算。両方変えた場合には、最初に参加した手の構成が変わる影響も含まれる。数値は8席平均。</small>
<h2>解釈の限界</h2><p id="limit"></p><p>同じ入力の2つの解であり、新しい独立評価用のボードや独立学習seedではない。補正後の固定混合手のEV、符号、Held、NashConvは未測定。元の公開解とPF Treeはそのまま。</p></main>
<script>
const data=__DATA__,labels={public:'公開解',standard:'当初設定'},el=k=>document.getElementById(k),fmt=n=>(n>0?'+':'')+(100*n).toFixed(5),cell=n=>`<td class="${n<0?'neg':'pos'}">${fmt(n)}</td>`;
function display(){const a=el('own').value,b=el('bank').value,m=data.source[a],bank=data.banks[b],p=bank.pairs[a];let rows='';
for(const x of Object.keys(labels))for(const y of Object.keys(labels)){const s=data.banks[y].pairs[x];rows+=`<tr class="${x===a&&y===b?'on':''}"><td>${labels[x]}</td><td>${labels[y]}</td>${cell(s.first)}${cell(s.later)}${cell(s.mean)}<td>${s.positive} / 8</td></tr>`}
el('summary').tBodies[0].innerHTML=rows;
el('viewer').href=`study171-${a}.html`;
el('info').textContent=`平均移動量（到達の概算で加重）${(100*m.combined).toFixed(4)}%。初手の総量を保った判断は${m.initial}か所。`;
el('seat').tBodies[0].innerHTML=[3,4,5,6,7,0,1,2].map(i=>`<tr><td>${bank.seats[i]}</td>${cell(p.first_seat[i])}${cell(p.seat[i]-p.first_seat[i])}${cell(p.seat[i])}</tr>`).join('')+`<tr><td>8席平均</td>${cell(p.first)}${cell(p.later)}${cell(p.mean)}</tr>`;
el('stage').textContent=`未レイズ時のみ ${fmt(p.unopened)} ／ レイズ後のみ ${fmt(p.after_raise)} ／ 両方変えた相互作用 ${fmt(p.interaction)} bb/100配札。`;
el('limit').textContent=`相手に選んだ${labels[b]}の元のNashConvは${bank.control_nc.toFixed(6)}、Heldは${bank.control_held.toFixed(6)} bb/席。保存EVから復元した最適応答の利得は全席で元の記録に1e−8 bb以内で一致。`;}
for(const x of document.querySelectorAll('select'))x.onchange=display;display();
</script></html>'''


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    a = p.parse_args()
    data = json.loads((a.records/'split-eight.json').read_bytes())
    a.out.write_text(PAGE.replace('__DATA__',json.dumps(data,allow_nan=False)),encoding='utf8')
