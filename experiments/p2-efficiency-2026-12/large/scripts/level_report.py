"""Publish complete measurement panels only; preserve seeds within each pair."""
from argparse import ArgumentParser
import json
from pathlib import Path

from level_index import load, NAMES
from triple_pass import paired, times


def build(records, out):
    bins = load(records / 'size-sample.json')['bins']
    walks = {}
    for tag in ('public', 'standard'):
        path = records / f'level-index-{tag}.json'
        if path.is_file():
            rec = load(path)
            walks[tag] = {name: dict(v, detail=[dict(z=r['z'], seed=r['seed'], nodes=r['nodes'], **times([r]))
                                                 for r in paired(rec['samples'], NAMES.index(name)+1)])
                          for name, v in rec['arms'].items()}
    games = {}
    for c in ('R3', 'R4'):
        path = records / f'level-clock-{c}.json'
        if path.is_file():
            result = load(path)
            if not (out.parent / f'range199-{c}.html').is_file():
                raise ValueError('missing range viewer')
            games[c] = dict(clock=[t['runs'] for t in result['training']], budget=result['budget'],
                            steps=result['steps'], boards=result['bank']['eval_boards'],
                            pairs={k:[{key:r[key] for key in ('conv','held','absolute','signed','bias','draw','learner')}
                                      for r in rows] for k,rows in result['paired'].items()})
    payload = dict(walks=walks, games=games, bins=[[b['cap']//2+1, b['cap'], b['sites']] for b in bins])
    html = PAGE.replace('DATA_HERE', json.dumps(payload, allow_nan=False, separators=(',',':')))
    out.write_text(html, encoding='utf-8')


PAGE = '''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>同じ分類のまま反復を増やせるか</title><style>
body{font:15px/1.6 system-ui,sans-serif;margin:20px auto;padding:0 16px;max-width:1040px;color:#17344a}a,summary{color:#076b78}h1{font-size:1.38em}h2{font-size:1.13em;margin:1.4em 0 .6em}label,a{margin-right:14px}select{font:inherit;color:inherit}summary{cursor:pointer}p{margin:.65em 0}.bar{background:#edf7f3;border-left:4px solid #1e916e;padding:10px}.sc{overflow:auto}table{width:100%;white-space:nowrap;border-collapse:collapse;text-align:right;font-variant-numeric:tabular-nums}th,td{padding:6px 9px;border-bottom:1px solid #ccdce2}th{background:#e9f2f7}td:first-child,th:first-child{text-align:left}.good{color:#086548}.bad{color:#a24428}small{display:block;margin:.6em 0;line-height:1.65;color:#466272}
</style><nav><a href="index.html">進捗</a><a href="study196.html">8人の収束と混合EV</a><a href="solution-large.html">公開レンジ</a></nav>
<h1>勝率の分類を変えず、同じ時間でもう1回進めるか</h1>
<p>戦略や学習枚数は変えず、計算した勝率を段階に直す処理だけを比較。4段階なら、25・50・75%のうち何個を超えたか（同値を含む）で決まります。2段階は50%だけが境界です。</p>
<h2>8人Largeの一部を抽出：HUの走査時間</h2>
<label>到達率 <select id="profile"></select></label><label>方式 <select id="method"><option value="quarters">境界と直接比較</option><option value="signed">符号付き32ビット</option><option value="percentiles">符号付き＋分位も変更</option></select></label>
<p id="head" class="bar"></p><div class="sc"><table><thead><tr><th>HUのノード数</th><th>該当地点数</th><th>対照</th><th>変更</th><th>時間差</th></tr></thead><tbody id="strata"></tbody></table></div>
<small>2,697地点から規模別に各2地点、配り2組×32枚で順逆を入れ替え。表の秒は各区分の実測を地点数で加重した推計で、求解全体の経過時間ではありません。配りの準備・PF学習・評価等を除外。各地点のHUは8枚で準備し直し、保存解からはPFの到達率を使用。全方式で手別価値と更新後の増分がビット一致。</small>
<details><summary>抽出した20組の実測（順逆合計）</summary><div class="sc"><table><thead><tr><th>地点</th><th>ノード数</th><th>配り</th><th>対照 ms</th><th>変更 ms</th><th>時間差</th></tr></thead><tbody id="detail"></tbody></table></div></details>
<h2>別の木を実際に学習：境界と直接比較</h2>
<p id="pending">独立評価が完了した条件から順次表示します。</p><section id="solver" hidden>
<label>木 <select id="game"></select></label><label>学習 <select id="who"><option value="all">平均</option><option value="0">A</option><option value="1">B</option></select></label><label>採点 <select id="draw"><option value="all">平均</option><option value="0">配り1</option><option value="1">配り2</option></select></label><a id="grid">時間枠のレンジを比較</a>
<p class="bar" id="summary"></p>
<div class="sc"><table><thead><tr><th>計算</th><th>到達回数</th><th>NC / 席</th><th>Held / 席</th><th>固定絶対差</th><th>符号付き</th><th>席別偏り</th></tr></thead><tbody id="price"></tbody></table></div>
<small id="terms"></small>
<div class="sc"><table><thead><tr><th>学習</th><th>対照 秒</th><th>直接比較 秒</th><th>同反復の時間差</th><th>起動・採点込みの差</th></tr></thead><tbody id="seconds"></tbody></table></div>
<small>時間枠は最終passの学習だけ。上は枠内に終わった反復のPFを別学習のHU・3人表で比較。下は時間枠を超えて同一反復まで完走した場合。入力・初期戦略、PF・HU・3人表、学習記録、各手の評価と全席の指標を既存の対照にも照合しています。追加反復は必ずしも全指標を改善しません。</small></section>
<script>
const D=DATA_HERE, q=k=>document.getElementById(k), fmt=(n,d=5)=>n.toFixed(d), diff=v=>`<span class="${v<0?'good':v>0?'bad':''}">${v>0?'+':''}${fmt(v,2)}%</span>`, row=xs=>'<tr>'+xs.map(x=>`<td>${x}</td>`).join('')+'</tr>', avg=vs=>vs.reduce((s,x)=>s+x,0)/vs.length;
for(const k of Object.keys(D.walks))q('profile').add(new Option(k==='public'?'公開解':'標準設定の解',k));
for(const k of Object.keys(D.games))q('game').add(new Option(k==='R3'?'3人60bb':'4人120bb',k));
function walk(){const r=D.walks[q('profile').value][q('method').value];q('head').textContent=`20組中${r.quicker}組で短縮。地点数で加重した時間差 ${fmt(r.weighted.delta,2)}%、実測合計の差 ${fmt(r.raw.delta,2)}%。`;q('strata').innerHTML=r.strata.map((x,i)=>row([`${D.bins[i][0]}〜${D.bins[i][1]}`,D.bins[i][2],fmt(x.base_ns/1e9,3)+'秒',fmt(x.reuse_ns/1e9,3)+'秒',diff(x.delta)])).join('');q('detail').innerHTML=r.detail.map(x=>row([x.z,x.nodes,x.seed,fmt(x.base_ns/1e6,3),fmt(x.reuse_ns/1e6,3),diff(x.delta)])).join('')}
function game(){const c=q('game').value,r=D.games[c];if(!r)return;q('pending').hidden=true;q('solver').hidden=false;q('grid').href=`range199-${c}.html`;const selected=(k,i)=>q(k).value==='all'||+q(k).value===i;const m=['packed','index'], names=['対照','直接比較'];q('price').innerHTML=m.map((k,j)=>{const a=r.pairs[k].filter((x,i)=>selected('who',x.learner)&&selected('draw',i%2));return row([names[j],r.clock.filter((_,i)=>selected('who',i)).map(t=>t[k].step).join(' / '),...['conv','held','absolute','signed','bias'].map(h=>fmt(avg(a.map(x=>x[h]))))])}).join('');const delta=(x,k)=>100*(x.index[k]/x.packed[k]-1);q('seconds').innerHTML=r.clock.map((t,i)=>selected('who',i)?row([i?'B':'A',...m.map(k=>fmt(t[k].final,3)),diff(delta(t,'final')),diff(delta(t,'wall'))]):'').join('');q('summary').textContent=`上段は${r.budget}秒枠の独立評価（bb）。下段は同じ${r.steps}回まで続けた実時間。`;q('terms').textContent=`学習32枚、別の継続先で各${r.boards}枚×2組。採点側でOpen率10〜90%の手を固定し、コンボ数×Open率×Fold率で加重。席別偏りは各席の符号付き平均の絶対値を加重。A・Bの到達回数は個別に表示。`}
for(const x of ['profile','method'])q(x).onchange=walk;for(const x of ['game','who','draw'])q(x).onchange=game;walk();game();
</script></html>'''


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('records', type=Path)
    p.add_argument('page', type=Path)
    a = p.parse_args()
    build(a.records, a.page)
