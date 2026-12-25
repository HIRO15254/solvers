"""Self-contained dashboard for paired RFI experiments. No recomputation of the solver."""
from argparse import ArgumentParser
from math import fsum
from pathlib import Path
from statistics import mean
import json

from audit_prices import load, COMBOS


def average(scores,group):
    pts=[s['cohorts'][group] for s in scores]
    ret={k:mean(x[k] for x in pts) for k in ('absolute','signed','loss','positive','near','mixed','n')}
    for k in ('conv','held','allLoss','worst'):
        ret[k]=mean(x[k] for x in scores)
    ret['gains']=[mean(x['gains'][j] for x in scores) for j in range(3)]
    return ret


def panels(records):
    arms=load(records/'audit-prices-arms.json')
    rows=arms['records']
    curve=records/'audit-prices-curve.json'
    if curve.is_file():
        extra=load(curve)
        if extra['cohorts']!=arms['cohorts'] or extra['bank']['sha256']!=arms['bank']['sha256']:
            raise ValueError('changed independent continuation or selector')
        rows.extend(extra['records'])
    out=[]
    for r in rows:
        own=r['native']
        for group in arms['cohorts']:
            ref=next(x for x in rows if x['mode']=='standard' and x['seed']==r['seed'] and x['variant']==r['variant'] and x['name'].endswith('standard'))
            delta=fsum(w*abs(x-y) for w,x,y in zip(COMBOS,r['p'],ref['p'],strict=True))/1326
            freq=fsum(w*p for w,p in zip(COMBOS,r['p'],strict=True))/1326
            v=dict(group=group,mode=r['mode'],seed=r['seed'],step=r['step'],seconds=r['seconds'],peak=r['peak'],
                   variant=r['variant'],tv=delta,open=freq,common=average(r['independent'],group))
            if own:
                v['own']=average(own['all-all'],group)
                v['window']=own['window']
                v['trace']=[own['fullStats'][group],own['tailStats'][group]]+[
                    average(own[k],group) for k in ('recent-recent','all-recent','recent-all','all-all')]
            out.append(v)
    return out


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>精度監査｜固定混合手の比較</title><style>body{font:15px/1.55 system-ui,sans-serif;max-width:1290px;margin:20px auto;padding:0 15px;color:#17364a}a{color:#066e7f;margin-right:16px}h1{font-size:1.4em}h2{font-size:1.12em;margin-top:22px}strong{color:#086e65}select{padding:5px;color:inherit;font-size:inherit;margin:4px 14px 4px 0}small{color:#43637a}table{width:100%;white-space:nowrap;border-collapse:collapse;font:14px/1.45 system-ui;font-variant-numeric:tabular-nums}td,th{text-align:right;border-bottom:1px solid #dce5e9;padding:6px}th{background:#e6f0f4}td:first-child,th:first-child{text-align:left;position:sticky;left:0;background:#edf3f5}tr:nth-child(5) td{border-top:2px solid #79a1ae}.wrap{overflow:auto}.call{padding:12px;background:#eaf5f0;border-left:4px solid #2e917e}.neg{color:#875311}.pos{color:#006f72}</style>
<nav><a href="audit201.html">計算状況</a><a href="audit201-22031.html">学習Aの4レンジ</a><a href="audit201-22032.html">学習Bの4レンジ</a><a href="study200.html">8人公開解の診断</a></nav>
<h1>初回の3人表・浅い地点の差額推定を分けて比較</h1>
<p class="call"><strong>初回だけを変更すると、64回で2学習とも自前のNCが改善。併用では逆に悪化。</strong> 共通の継続先では標準の誤差が大きく、どれを変更しても改善しました。3人の短期検査であって、8人の長期解の優劣ではありません。</p>
<label>比較 <select id="view"><option value="own">64回・自前の継続先</option><option value="common">64回・共通の継続先</option><option value="clock">8秒・共通の継続先</option></select></label>
<label>独立に固定した混合帯 <select id="band"><option value="10">10–90%</option><option value="25">25–75%</option><option value="40">40–60%</option></select></label><strong id="count"></strong>
<p id="about"></p><div id="scores" class="wrap"></div>
<small>Δ = Open EV − Fold EV（bb）。混合数は固定標本のうち採点対象でも10–90%の数。損失 = max(Δ, 0) − Open率 × Δ。純粋化した手で |Δ| が大きくても、正しい側を選べば損失は小さくなります。各指標は2組の採点値の平均です。</small>
<h2>席別の逸脱利得と戦略変化</h2><div id="seats" class="wrap"></div><small>最大席は採点ごとの最大値の平均。Open変化はBTN全169手のOpen確率の標準との差の絶対値をコンボ加重した値。時間は最終passのみ。MiBは実行時のプロセスピークで、8秒地点だけのピークではありません。Heldは分割標本の推定値で負にもなります。</small>
<h2>学習中の価格と、平均戦略を使って測り直した価格</h2><p>64回終了時の符号付きΔ。直近は後半32回。右4列は同じボードで、PF平均／HU平均の対象区間を変えた値です。3人表は固定。学習中と再評価では配りも異なります。</p><div id="trace" class="wrap"></div>
<div id="long"></div><p><small>学習A・Bは22031・22032。手と重みは別学習22039の256回目のBTNから、コンボ数 × p(1−p) で固定。自前の継続先では82130・82131、共通の継続先では82230・82231を各16枚使用。共通採点は別戦略に移した際の検査で、真の均衡EVではありません。学習中は8枚、3人表は1・8・16回目の更新、以降固定。3人150bbの簡略Postflopです。</small></p>
<script>const data=DATA, names={standard:'標準',initial:'初回のみ',shallow:'浅い差額のみ',combined:'併用'},$=id=>document.getElementById(id),fmt=x=>x.toFixed(4),pct=x=>(100*x).toFixed(1)+'%',signed=x=>`<span class="${x<0?'neg':'pos'}">${x>0?'+':''}${fmt(x)}</span>`,label=r=>(r.seed===22031?'A':'B')+'・'+names[r.mode];
function table(head,body){return '<table><thead><tr>'+head.split(' ').map(v=>`<th>${v}</th>`).join('')+'</tr></thead><tbody>'+body.map(a=>'<tr>'+a.map(v=>`<td>${v}</td>`).join('')+'</tr>').join('')+'</tbody></table>'}
function draw(){const view=$('view').value,group=$('band').value,clock=view==='clock',src=view==='own'?'own':'common',all=data.filter(r=>r.group===group),rows=all.filter(r=>clock?r.variant==='clock':r.step===64);$('count').textContent=rows[0].common.n+'手';$('about').textContent=clock?'最終passで8秒を超える直前のPFを採点。第一pass・採点・保存は8秒に含みません。':view==='own'?'各PFと一緒に学習したHU・3人表を使用。':'HU・3人表を別学習の同じものに置換し、全条件を共通ボードで採点。';
$('scores').innerHTML=table('学習・条件 回 NC/席 Held/席 |Δ| 平均Δ Open優位 混合数 損失 169手損失',rows.map(r=>{const x=r[src];return [label(r),r.step,fmt(x.conv),fmt(x.held),fmt(x.absolute),signed(x.signed),pct(x.positive),x.mixed,fmt(x.loss),fmt(x.allLoss)]}));
$('seats').innerHTML=table('学習・条件 BTN SB BB 最大席 Open率 Open変化 秒 MiB',rows.map(r=>[label(r),...r[src].gains.map(fmt),fmt(r[src].worst),pct(r.open),pct(r.tv),r.seconds.toFixed(2),r.peak==null?'未記録':Math.round(r.peak/2**20)]));
$('trace').innerHTML=table('学習・条件 学習全体 学習直近 直近／直近 全体／直近 直近／全体 全体／全体',all.filter(r=>r.step===64).map(r=>[label(r),...r.trace.map(x=>signed(x.signed))]));
const seq=all.filter(r=>r.mode==='standard'&&r.variant==='all').sort((a,b)=>a.seed-b.seed||a.step-b.step);if(seq.length>2)$('long').innerHTML='<h2>標準の長期収束：自前 vs 共通</h2><div class="wrap">'+table('学習 回 自前NC/席 共通NC/席 自前|Δ| 共通|Δ| 自前Δ 共通Δ 自前損失 共通損失',seq.map(r=>[label(r),r.step,...['conv','absolute','signed','loss'].flatMap(k=>[r.own,r.common].map(x=>k==='signed'?signed(x[k]):fmt(x[k]))) ]))+'</div>'}
$('view').onchange=draw;$('band').onchange=draw;draw()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    rows=panels(a.records)
    body=PAGE.replace('DATA',json.dumps(rows,allow_nan=False,separators=(',',':')))
    temp=a.output.with_suffix('.tmp')
    temp.write_text(body,encoding='utf8')
    temp.replace(a.output)
    print(len(rows),a.output)
