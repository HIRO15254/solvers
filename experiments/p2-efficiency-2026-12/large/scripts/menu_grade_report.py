"""Publish only completed observations from the multi-size HU training runs."""
from argparse import ArgumentParser
from pathlib import Path
import json

from menu_grade import SEEDS,MODES,DRAWS,checksum,load


def data(records,public):
    results={}
    for c in SEEDS:
        training=[]
        hashes=[]
        for g in 'ab':
            path=records/f'menu-train-{c}-{g}.json'
            link=f'study181-{c}-{g}.html'
            if not (public/link).exists() or not path.exists():
                continue
            t=load(path)
            training.append(dict(t,link=link))
            hashes.append(checksum(path))
        if not training:
            continue
        result=dict(training=training)
        score=records/f'menu-grade-{c}.json'
        if score.is_file():
            d=load(score)
            if d['training']!=hashes or d['draw']!=DRAWS[c] or set(d['paired'])!=set(MODES):
                raise ValueError('different training PFs')
            result.update(paired=d['paired'],seed=d['seed'],draw=d['draw'],boards=d['bank']['eval_boards'])
            prior=records/f'menu-baseline-{c}.json'
            if prior.exists():
                b=load(prior)
                paths=[records/f'split-native-{c}-{g}.json' for g in 'ab']
                if b['source']!=checksum(score) or b['training']!=[checksum(p) for p in paths]:
                    raise ValueError('different baseline')
                result['paired']['single']=b['rows']
                result['old']=[load(p)['extra'] for p in paths]
                bb=records/f'menu-bb-{c}.json'
                if bb.exists():
                    trace=load(bb)
                    if trace['source']!=[checksum(prior),checksum(score)]:
                        raise ValueError('different BB trace')
                    swap=load(records/f'menu-bb-swap-{c}.json')
                    if swap['source']!=checksum(bb):
                        raise ValueError('different BB swap')
                    for entry,updated in zip(trace['cases'],swap['cases'],strict=True):
                        for row,new in zip(entry['paths'],updated['paths'],strict=True):
                            if row['path']!=new['path']:
                                raise ValueError('different BB first decisions')
                            for k in ('draws','means'):
                                row[k].update(new[k])
                    result['bb']=trace['cases']
        results[c]=result
    if not results:
        raise ValueError('no completed training')
    return results


def render(records,public):
    panels=data(records,public)
    return '''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>複数サイズでの二期間補正</title>
<style>body{font:15px/1.6 system-ui;color:#173749;max-width:1110px;margin:auto;padding:15px}h1{font-size:1.5rem}h2{font-size:1.13rem}a{margin-right:1em;color:#196083}div{overflow:auto}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;white-space:nowrap}select{font:inherit;color:#153a51;padding:4px;margin:0 1em 0 0}th,td{text-align:right;padding:5px 8px;border-bottom:1px solid #d4dfea}th{background:#ebf3f7}th:first-child,td:first-child{text-align:left}.win{color:#086044}.loss{color:#af431d}small{color:#415a73}</style>
<a href="./">進捗と公開解</a><a href="study163.html">単一サイズでの学習</a><a href="study178.html">採点だけ複数サイズ</a><a href="study180.html">配りによる振れ</a>
<h1>複数サイズで学習しても二期間補正は有効か</h1>
<p>2人でフロップに進むと、50%かオールイン、初回レイズは50%・100%かオールイン。3人・4人の小さい木で学習側にもこの選択を使います。8人のPFと公開解は変更していません。</p>
<label>条件 <select id="game"></select></label><span id="status"></span>
<h2>PFの出力にかかる追加時間（ミリ秒）と比較レンジ</h2>
<div><table><thead><tr><th>学習・実レンジ</th><th>分割点</th><th>序盤を記録</th><th>補正</th><th>保存</th><th>合計</th><th>追加1回</th><th>所要時間比</th></tr></thead><tbody id="cost"></tbody></table></div>
<small>合計は序盤の記録＋補正＋保存。通常の追加1回との比較で、全体の短縮率ではありません。補正はPFだけの出力で、HUの追加更新や再開用の状態は得られません。</small>
<section id="scores" hidden><h2>別に学習した継続先での比較（bb）</h2>
<label>固定手 <select id="cohort"><option value="fixed">従来と同じ第三の学習</option><option value="cross">もう一方の複数サイズ学習</option></select></label>
<label>配り <select id="draw"></select></label><label>表示 <select id="metric"><option value="all">補正 − 追加1回</option><option value="original">補正 − 追加前</option><option value="raw">実測値</option></select></label>
<p id="note"></p>
<div><table><thead><tr><th>学習・戦略</th><th>固定手数</th><th>NC/席</th><th>Held/席</th><th>固定絶対差</th><th>席別偏り</th><th>Open−Fold</th></tr></thead><tbody id="quality"></tbody></table></div>
<h2>固定した各席での内訳</h2><div><table><thead><tr><th>学習・席</th><th>手数</th><th>比較元の絶対差</th><th>補正後</th><th>比較元のOpen−Fold</th><th>補正後</th></tr></thead><tbody id="detail"></tbody></table></div>
<p>NCはNashConv、Heldは標本を分けた逸脱推定です。固定手は別学習でOpenが10〜90%の手、重みはコンボ数×Open率×Fold率。固定絶対差は各手で絶対値を取った平均、席別偏りは席ごとの平均の絶対値を加重したものです。実測値表示の内訳は追加1回との比較です。</p></section>
<section id="baseline" hidden><h2>補正なしで、学習側のHUだけを変更するとどうなるか</h2>
<p>複数サイズでの学習 − 単一サイズでの学習。反復数・採点・上の固定手・配りを揃えています。時間比は別の実行で計測した最後の1反復の比で、同時間での比較ではありません。</p>
<div><table><thead><tr><th>比較元の実レンジ</th><th>時間比</th><th>NC/席の差</th><th>Held/席の差</th><th>絶対差の変化</th><th>偏りの変化</th><th>BBの逸脱変化</th></tr></thead><tbody id="prior"></tbody></table></div></section>
<section id="trace" hidden><h2>BBの逸脱が増えた経路（bb）</h2>
<p>BBが最初に判断する状況で集計。本人分は相手を単一側・複数側に固定してBBの戦略だけを入れ替え、両方向を再採点した平均です。元の行動価格を固定した初期推定から訂正しました。別組は最適応答を選んだ配りと異なる組で評価した逸脱の変化です。BBの再行動も含みます。</p>
<div><table><thead><tr><th>学習・BBまでの行動</th><th>単一</th><th>複数</th><th>逸脱増減</th><th>本人分</th><th>他席分</th><th>別組</th></tr></thead><tbody id="paths"></tbody></table></div></section>
<script>const db=PAYLOAD,$=id=>document.getElementById(id),seats=['BTN','SB','BB','CO'],labels={original:'追加前',all:'追加1回',first:'補正'},cells=xs=>xs.map(x=>`<td>${x}</td>`).join(''),f=x=>x.toFixed(6),avg=xs=>xs.reduce((a,b)=>a+b,0)/xs.length;
function init(){const d=db[$('game').value];$('cost').innerHTML=d.training.map(t=>`<tr><td><a href="${t.link}">${t.seed}：4戦略を開く</a></td><td>${t.cut} / ${t.end}</td>${cells([t.capture,t.compute,t.save,t.cost,t.extra].map(x=>(1000*x).toFixed(3)))}<td>${(100*t.cost/t.extra).toFixed(2)}%</td></tr>`).join('');$('scores').hidden=!d.paired;$('baseline').hidden=!d.old;$('status').innerText=d.paired?`採点側の学習 ${d.seed}、${d.boards}ボード×2組`:'学習済みのレンジのみ。独立採点は未集計です。';if(!d.paired)return;$('draw').replaceChildren(new Option('2組平均','0'),new Option(d.draw,d.draw),new Option(d.draw+1,d.draw+1));show()}
function show(){const d=db[$('game').value],m=$('metric').value,raw=m==='raw',base=raw?'all':m,draw=+$('draw').value,sel=r=>$('cohort').value==='cross'?r.cross:r;
$('note').innerText=raw?'上から追加前・追加1回・補正。':'負なら改善、正なら悪化。右端の符号付き価格は増減のみで判定しません。';let out='',details='';
$('prior').replaceChildren();
$('trace').hidden=!d.bb;
if(d.bb)$('paths').innerHTML=d.bb.map((x,i)=>x.paths.map(p=>{const values=['single','multi','delta','own','others','across'].map(k=>draw?p.draws[k][draw-d.draw]:p.means[k]);const path=p.path[0]==='fold'?'SB Open':p.path[1]==='fold'?'BTN Open・SB Fold':p.path[1].startsWith('call')?'BTN Open・SB Call':'BTN Open・SB 3bet';return `<tr><td>${d.training[i].seed} ${path}</td>${cells(values.map(f))}</tr>`}).join('')).join('');
for(const [i,t] of d.training.entries()){
 const rows=key=>d.paired[key].filter(r=>r.learner===i&&(!draw||draw===r.draw)),nums=key=>['conv','held','absolute','bias','signed'].map((k,j)=>avg(rows(key).map(r=>(j<2?r:sel(r))[k]))),seat=sel(rows('first')[0]).seat;
 if(d.old){const old=nums('single'),bb=k=>avg(rows(k).map(r=>r.gains['2']));$('prior').insertAdjacentHTML('beforeend',`<tr><td><a href="study163-${$('game').value}-${'ab'[i]}.html">${t.seed}：単一</a></td><td>${(t.extra/d.old[i]).toFixed(2)}倍</td>${cells(nums('all').slice(0,4).map((x,j)=>f(x-old[j])))}<td>${f(bb('all')-bb('single'))}</td></tr>`)}
 for(const key of raw?['original','all','first']:['first']){const b=nums(base);out+=`<tr><td>${t.seed} ${raw?labels[key]:'差'}</td><td>${Object.values(seat).reduce((a,s)=>a+s.classes.length,0)}</td>`+nums(key).map((x,j)=>{const y=raw?x:x-b[j];return `<td class="${raw||j===4||!y?'':y<0?'win':'loss'}">${f(y)}</td>`}).join('')+'</tr>'}
 for(const [s,info] of Object.entries(seat))details+=`<tr><td>${t.seed} ${seats[s]}</td><td>${info.classes.length}</td>${cells(['absolute','signed'].flatMap(k=>[base,'first'].map(key=>f(avg(rows(key).map(r=>sel(r).seat[s][k]))))))}</tr>`}
$('quality').innerHTML=out;$('detail').innerHTML=details}
for(const k of Object.keys(db))$('game').add(new Option(k==='N3'?'3人60bb':'4人120bb Ante',k));$('game').onchange=init;for(const k of ['cohort','draw','metric'])$(k).onchange=show;init()</script></html>'''.replace('PAYLOAD',json.dumps(panels,allow_nan=False))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(render(a.records,a.out.parent),encoding='utf8')
