"""Numerical findings from completed measurements. Cohorts do not depend on evaluation draws."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean
from math import fsum
from html import escape
from audit_prices import metrics, freeze, subset, load, write, SEEDS, HORIZONS


LABEL={'standard':'標準','combined':'併用','initial':'初回だけ','shallow':'浅い差額だけ',
       'coarse':'2分類','fine':'16分類','levels':'4分類×4段階','refresh':'更新を64回目まで',
       'precision':'価値推定256配札','both':'更新延長＋256配札','both-shallow':'更新延長＋256配札＋浅い差額',
       'large':'Large型HU','detail':'HUに33%・100%も追加','half':'4枚','double':'16枚','quad':'32枚'}


def table(headers,rows):
    def cell(x):
        if isinstance(x,float):
            return f'{x:.5f}'
        return escape(str(x))
    return '<div class="scroll"><table><thead><tr>'+''.join(f'<th>{cell(x)}</th>' for x in headers.split())+'</tr></thead><tbody>'+''.join('<tr>'+''.join(f'<td>{cell(x)}</td>' for x in row)+'</tr>' for row in rows)+'</tbody></table></div>'


def stability(records):
    a=load(records/'audit-prices-arms.json')
    b=load(records/'audit-prices-curve.json')
    if a['cohorts']!=b['cohorts'] or a['bank']['sha256']!=b['bank']['sha256']:
        raise ValueError('changed selector or scoring strategy')
    data=[]
    for seed in SEEDS:
        trials={r['step']:r for r in a['records']+b['records'] if r['seed']==seed and r['mode']=='standard' and r['variant']=='all'}
        final=trials[512]['p']
        for threshold in (10,25,40):
            late=set.intersection(*(set(subset(trials[t]['p'],threshold)) for t in (128,256,512)))
            for t in HORIZONS:
                r=trials[t]
                own=r['native']['all-all']
                for label,group in [('late',freeze(final,sorted(late))),('current',freeze(r['p'],subset(r['p'],threshold))),
                                    ('fixed',a['cohorts'][str(threshold)])]:
                    result=dict(seed=seed,step=t,threshold=threshold,selector=label,hands=[a['classes'][i]for i,_ in group])
                    for key,src in [('native',own),('bank',r['independent'])]:
                        values=[metrics(x['ev'],r['p'],group) for x in src]
                        if group:
                            result[key]={k:mean(s[k] for s in values) for k in ('signed','absolute','loss','positive','near')}
                            result[key]['bothPositive']=sum(all(x['ev'][j]>0 for x in src) for j,_ in group)
                            result[key]['bothNegative']=sum(all(x['ev'][j]<0 for x in src) for j,_ in group)
                        else:
                            result[key]=None
                    data.append(result)
    return data


def display(records):
    data=load(records/'large-overlap.json')
    out=[]
    for j,label in [(1,'標準'),(3,'公開')]:
        for t in (10,25,40):
            rows=[r for r in data['hands'] if t/100<=r['p'][j]<=1-t/100]
            weights=[r['combos']*r['p'][j]*(1-r['p'][j]) for r in rows]
            v=[r['ev'][j]for r in rows]
            if not rows or any(abs(x)==.005 for x in v):
                raise ValueError('check tie-breaking or selection')
            def avg(f):
                return fsum(w*f(x) for w,x in zip(weights,v,strict=True))/fsum(weights)
            out.append([label,f'{t}–{100-t}%',len(v),sum(x>0 for x in v),sum(abs(x)<.005 for x in v),avg(abs),avg(float)])
    return out


def decisions(root):
    source=load(root/'large-overlap.json')
    endpoint=load(root/'audit-endpoint.json')
    shared=[source['hands'][i] for i in source['groups']['common']['keys']]
    rows=[]
    for seat in dict.fromkeys(v['seat'] for v in shared):
        hands=[v for v in shared if v['seat']==seat]
        rows.append([seat,len(hands),sum(v['ev'][1]>0 and v['ev'][3]>0 for v in hands),
                     *[mean(v['ev'][j] for v in hands) for j in (1,3)]])
    count=sum(x[2]for x in rows)
    html=[f'<h2>8人：共通{len(shared)}組のうち、両方でOpen優位は{count}組</h2>',
          '<p>両構成の500・1,000回すべてで10–90%の組に限定。各席のΔは1,000回の単純平均。標準と公開は同じ入力・第1パスを共有しており、独立した2回の実験とは数えません。</p>',
          table('席 共通数 両方で正 標準Δ 公開Δ',rows),
          '<p><a href="solution-std1000.html">標準8人レンジ</a><a href="solution-large.html">公開8人レンジ</a></p>']
    c=endpoint['counts']
    rows=sorted(endpoint['hands'],key=lambda r:r['last']-r['full'])
    html+=[f'<h2>直近2区間で混合を続けた{c["n"]}組：全期間のEVと直近の行動</h2>',
           f'<p>公開解の801–900回、901–1,000回、全期間のすべてで10–90%。全期間のΔは{c["positive"]}組で正、加重平均は{c["mean"]:+.5f}bb。直近100回のOpen率が全期間を下回るのは{c["below"]}組、直前100回を下回るのは{c["declining"]}組でした。</p>',
           '<p>RFIは本人の初手なので、累積戦略から反復数の二乗の重みで区間ごとのOpen率を復元できます。EVは1,000回の平均PFと平均HU等を採点した保存値です。直近の戦略同士のEVや学習中の更新方向を示すものではありません。</p>',
           '<details><summary>全組を直近と全期間のOpen率の差で並べる</summary>',
           table('席 手 801–900 901–1000 全期間 直近−全期間 全期間Δ',
                 [[r['seat'],r['hand'],*[f'{100*r[k]:.2f}%'for k in ('prior','last','full')],
                   f'{100*(r["last"]-r["full"]):+.2f}pt',r['gap']] for r in rows]),'</details>']
    return html


def challenges(root):
    html=['<h2 id="hold">3人の反証：同じPFを3種類の継続先で採点</h2>',
          '<p>11手と採点ボードを固定。①別学習の標準256回、②相手側seedの標準256回、③相手側seedで初回だけ変更し、3人表を64回まで更新・価値推定256配札。いずれも採点対象とは別学習。3人表に対する適応を測る負荷試験であり、真の均衡誤差ではありません。</p>']
    rows=[]
    for rec in load(root/'audit-holdouts.json'):
        by_step={v['step']:v for v in rec['cases'] if v['mode']=='standard'}
        by_arm={v['mode']:v for v in rec['cases'] if v['step']==64}
        label={'bank':'①','t256':'②','post-both':'③'}[rec['bank']]
        rows.append(['AB'[SEEDS.index(rec['seed'])]+label,*[by_step[t]['conv']for t in (128,512)],
                     *[by_step[t]['fixed']['10']['absolute']for t in (128,512)],
                     *[by_arm[k]['conv'] for k in ('standard','initial','shallow','combined')]])
    html+=[table('学習・先 NC128 NC512 |Δ|128 |Δ|512 標準64 初回64 浅い差額64 併用64',rows),
           '<p>NCはすべて1席あたり。右4列もNCです。6条件は学習2組を採点し直したもので、6独立試行ではありません。</p>']
    rows=[]
    for code,title in [('B','3人 100bb 通常'),('C','同・レーキなし'),('D','3人 40bb'),('N4','4人 120bb'),('G','6人 150bb')]:
        file=root/f'audit-transfer-{code}.json'
        if not file.exists():
            continue
        document=load(file)
        for learner in ('a','b'):
            pair=sorted([(c['mode'],p,c) for c,p in zip(document['cases'],document['profiles'],strict=True) if c['learner']==learner])
            if len(pair)!=2 or pair[0][2]['prefix']!=pair[1][2]['prefix']:
                raise ValueError('unmatched initial profiles')
            rows.append([title,learner,'一致' if pair[0][1]==pair[1][1] else '差あり',
                         *[mean(s[k]for s in c['scores']) for k in ('conv','absolute','signed') for _,_,c in pair]])
    html+=['<h2>違う木でも浅い地点の補正を外すべきか</h2>',
           '<p>各2列は初回だけ変更、初回＋浅い差額の順です。同じ行は第1パスとseedが同じ。行ごとに独立した継続先で採点し、10–90%の混合手はその継続先から選定。通常は0.5/1・Anteなし、他は1/1/1。異なる行どうしの差は単一パラメータの効果ではありません。</p>',
           table('条件 学習 PF 初回NC 併用NC 初回|Δ| 併用|Δ| 初回Δ 併用Δ',rows)]
    return html


def payments(root,label):
    rows=[]
    for r in load(root/'audit-rake.json'):
        blocks=[x['10']for x in r['blocks']]
        rows.append([label(r['case']),*[mean(x[k]for x in blocks) for k in ('free','impact','charged')],
                     *[mean(x['routes'][k]for x in blocks)for k in blocks[0]['routes']]])
    return ['<h2 id="rake">レーキを外すと同じOpenのEVはどうなるか</h2>',
            '<p>上と同じ11手・66終端。PF・HU・3人の行動と配りを固定したまま、精算時の徴収だけを除去。元の3人表と全終端の価格がバイト一致することを確認しました。右5列は各経路で本人のEVに入った徴収の影響。徴収なし＋影響＝通常です。</p>',
            table('条件 徴収なし 影響 通常 全員Fold HU 多人数 3bet 4bet以上',rows),
            '<small>これは通常のレーキを前提に学習した戦略での差です。レーキのない卓で再学習したときの違いではありません。</small>']


def cash(root):
    original=load(root/'audit-cash.json')
    large=load(root/'audit-cash-large.json')
    audit=load(root/'audit-settle.json')
    metric=large['summary']
    evidence=load(root/'audit-endpoint.json')['endpoints']['public']
    if (audit['input']!=original['inputs'] or original['summary']['line_mismatch'] or
            large['inputs']['hashes']['solution.mwsol']!=evidence['sha'] or
            audit['input']['run_toml']!=evidence['inputs']['run.toml']):
        raise ValueError('cash evidence does not belong to the selected Large game')
    title={'xx_flop_bet8_call':'xx → 8・Call','xx_flop_bet9_call':'xx → 9・Call',
           'xx_flop_bet_fold':'xx → Bet・Fold','srp_flop_bet_fold':'Open・Call → Bet・Fold',
           'srp_flop_jam_call':'Open・Call → Jam・Call'}
    rows=[]
    for name,text in title.items():
        pair=[r for r in audit['cases'] if r['name']==name]
        if [r['boards']for r in pair]!=[64,1024]:
            raise ValueError('missing evaluation case')
        rows.append([text,original['scenarios'][name]['gross'],pair[0]['rake'],
                     *[r[k]['residual'] for r in pair for k in ('fit','unfitted')]])
    return ['<h2>8人の精算：課金額と評価の誤差を分ける</h2>',
            f'<p>SBもBBもチェックなら3点から1点徴収。Openに全員がFoldなら0点。未コール分を返してから計算します。独立に再生したPFは{large["tree"]["decision_nodes"]:,}判断・{large["tree"]["terminals"]:,}終端。保存されたFold EVは{large["fold_values"]["rows"]:,}行で支払済み額の符号反転と一致しました。</p>',
            f'<p>実際のレンジから{large["deals"]:,}配札を抽出すると、Flopが成立した時点で確定する卓レーキは1配札あたり{metric["floor"]["with_removal"]:.5f}bb。切上げなしなら{metric["exact_5pct_no_rounding"]["with_removal"]:.5f}bb。全席の推定値の合計を反転した値は{metric["solver_minus_sum_of_values"]["value"]:.5f}bbです。Postflopの増額と推定誤差を含みます。</p>',
            '<p>次の5局面は全行動を固定。示すのは「全席の推定EV合計＋既知のレーキ」（bb）。理論上はゼロ。標準の採点と、クラス別の回帰補正だけを切った採点を同じボードで比較しました。</p>',
            table('Flopの強制線 Pot 徴収 標準64 回帰なし64 標準1024 回帰なし1024',rows),
            '<p>標準の合計のずれは最大で64枚の0.02581bbから1,024枚の0.00103bbへ縮小。回帰だけを外すと全ケースで絶対値は8×10⁻¹⁵bb未満です。個々の手の評価誤差がゼロとは限らず、8人のRFIの偏りを説明したわけではありません。</p>']


def rivers(root):
    rows=[]
    for r in load(root/'audit-river.json')['river']:
        rows.append([r['board'],*[s['conv']for s in r['rows']]])
    return ['<h2 id="river">非抽象の照合：Riverで全1,081コンボずつを解く</h2>',
            '<p>BTN 3、SB Fold、BB Callで8点。途中はチェック固定。RiverでBBチェック後、BTNはチェックか4点、BBはFoldかCall。レーキはいずれも1点。実際のPF戦略・SBのFold・カード重複を反映し、独立の線形計画法で求解。各分類の解をコンボ別に展開し、元のゲームで両者が改善できる額を合計しました。</p>',
            table('ボード 2分類 4分類 16分類 全コンボ',rows),
            '<small>この比較だけは相手レンジに対する勝率を等幅に分類。製品の分類器や8人のPostflop全体の誤差推定ではありません。</small>']


def page(root,results):
    read=lambda name:load(root/f'audit-{name}.json')
    title='混合手のEV差はどこから来るか'
    html=['''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>混合手の精度監査</title><style>body{font:15px/1.65 system-ui,sans-serif;margin:20px auto;max-width:1150px;padding:0 14px;color:#193448}h1{font-size:1.5em}h2{font-size:1.2em;margin:24px 0 6px;border-top:1px solid #cee0e5;padding-top:14px}a{color:#076c78;margin-right:14px}.scroll{overflow:auto}table{width:100%;white-space:nowrap;border-collapse:collapse;text-align:right;font:14px/1.6 system-ui;font-variant-numeric:tabular-nums}td,th{padding:4px 8px;border-bottom:1px solid #dbe6e8}th,td:first-child{background:#eef5f7}td:first-child,th:first-child{text-align:left;position:sticky;left:0}strong{color:#08665c}.intro{background:#ecf6f2;border-left:4px solid #177767;padding:12px}summary{cursor:pointer;color:#006070;padding:6px 0}small{color:#436070}</style><nav><a href="index.html">進捗</a><a href="audit201-results.html">4条件と実レンジ</a><a href="study200.html">8人共通の32手</a><a href="solution-large.html">Largeレンジ</a></nav>''',f'<h1>{title}</h1>',
          '<p class="intro"><strong>8人では未収束の兆候があり、単なる丸めでは説明できません。</strong> 3人の簡略木では、3人表を初期に固定して反復を増やすと、自前の表での逸脱は低下しても、別の表へ移した戦略が改善するとは限りません。8人で同じ原因と断定できる証拠はまだありません。</p>',
          '<h2>8人・1,000回：小数第2位でゼロになるか</h2><p>Δ = Open EV − Fold EV（bb）。各解の各混合帯を独立に抽出。件数は席×ハンドの組数、平均はコンボ数 × p(1−p) で加重。「0.00」は |Δ| &lt; 0.005 の場合です。</p>',
          table('設定 Open率 組数 Open優位 0.00 平均|Δ| 平均Δ',results['display']),
          '<p>GTOWでの「ほぼ0」はユーザー観察です。6人・1bb Ante・3xと8人の本卓では人数が異なり、SBとレーキ・端数規則の同一性も前提にできません。これは本卓を仮に小数第2位で表示した結果で、GTOWの内部精度の推定ではありません。</p>']
    html+=decisions(root)
    html.append('<p><a href="#late">長期レンジ</a><a href="#hold">継続先・他の木</a><a href="#rake">レーキ</a><a href="#river">非抽象の比較</a></p>')
    duel=read('duel')
    hu=[]
    for name,tree in duel['trees'].items():
        for row in tree['snapshots']:
            m=row['mixing_independent']['0.01']
            hu.append([name,row['iterations'],f"{row['independent']['nash_conv']:.3g}",m['mixed'],m['gap_max'],m['gap_reach_weighted_mean']])
    html+=['<h2>2人の照合：製品版と独立な線形計画法</h2><p>10bb、Flop以降は追加判断なし。製品の戦略を独立評価し、到達する混合手の最大行動差と到達加重平均を測定。混合基準は1%。このNCだけは2席合計です。</p>',table('木 回 NC 混合数 最大差 加重平均差',hu),
           '<h2>3人・標準：混合を続けている手だけを見る</h2><p>128・256・512回すべてで10–90%に残った手を512回の重みで固定。各16枚の2組で評価。正・負は両組が同じ符号の件数。手が少ないため、符号だけで一般化できません。</p>']
    html+=['<p id="late">32・64・128・256・512回の比較：<a href="audit201-long-22031.html">学習Aの実レンジ</a><a href="audit201-long-22032.html">学習Bの実レンジ</a></p>']
    for key,caption in [('late','持続混合'),('current','時点ごとの混合'),('fixed','別学習で選んだ11手')]:
        stable=[]
        for row in results['stable']:
            if row['selector']!=key or row['threshold']!=10:
                continue
            s=row['native'];z=row['bank']
            stable.append(['AB'[SEEDS.index(row['seed'])],row['step'],', '.join(row['hands']) if key=='late' else len(row['hands']),s['bothPositive'],s['bothNegative'],s['absolute'],s['signed'],s['loss'],z['absolute']])
        html+=['<details'+(' open' if key=='late' else '')+'><summary>'+caption+'</summary>',table('学習 回 対象 正 負 自前|Δ| 自前Δ 自前損失 共通|Δ|',stable),'</details>']
    def label(k):
        s,mode=k.split('-',1)
        return ('A' if s=='22031' else 'B')+'・'+LABEL[mode]
    html+=challenges(root)
    swaps=read('swaps')
    html+=['<h2>3人・64回：同じPFのまま、配り・HU・3人表を替える</h2><p>別学習で固定した11手。左から順に、自前の平均Δ、採点ボードのみ変更、そのボードで各継続先を置き換えた平均Δ。最後の2列は交換順を両通り計算した平均寄与（bb）。</p>',
           table('条件 元のΔ 別配り HUのみ 表のみ 両方 HU寄与 表寄与',[[label(x['name']),*[x['effects']['10']['signed'][k]for k in ('native','own','onlyHU','onlyThree','both','HU','three')]]for x in swaps]),
           '<p>簡略木の3人表は2フロップ・価値推定16配札、16回目で更新停止。Largeは128フロップ・4,000配札、1,000回目まで更新。別学習の表も真値ではありません。</p>',
           '<h2>同じボードでのOpen EVの内訳</h2><p>66終端を直接記録し、各手のOpen後の本人の行動確率で加重。3bet以上は後のFlop人数に関係なく、最終レイズの深さで分類。合計は上の「別配り」。レーキは既に含まれています。</p>']
    paths=[]
    for r in read('routes'):
        b=[x['10'] for x in r['blocks']]
        bounds=[mean(sum(t[k]for t in x['routes'].values())for x in b) for k in ('rakeLow','rakeHigh')]
        paths.append([label(r['case']),*[mean(x['routes'][k]['value']for x in b)for k in b[0]['routes']],mean(x['gap']for x in b),f'{bounds[0]:.3f}–{bounds[1]:.3f}'])
    html+=[table('条件 全員Fold HU 多人数 3bet 4bet以上 合計 卓レーキ範囲',paths),'<small>範囲は各経路の最小・最大徴収額を経路確率で加重したもの。本人の負担額ではありません。全169手の合計が保存精度（f32）で一致しました。</small>']
    html+=payments(root,label)
    html+=cash(root)
    html+=['<h2>PFと3人表を固定し、HUだけ後の時点に交換</h2><p>標準の64回目のPF。HUは同じ学習で更新が続いた128回・256回目に差し替えます。固定PF相手に追加で学習し直す実験とは異なります。採点16枚と64枚はそれぞれ2組。</p>']
    precision=[]
    for r in read('precision'):
        scores=r['scores']
        precision.append(['AB'[SEEDS.index(r['seed'])],r['huSteps'],r['boards'],*[mean(x[k] for x in scores)for k in ('conv','held','allLoss')],*[mean(x['cohorts']['10'][k]for x in scores)for k in ('absolute','signed')]])
    html+=[table('学習 HU反復 評価枚数 NC/席 Held/席 169手損失 |Δ| Δ',precision),'<h2>同一PFルールでPostflopの設定を変えた結果</h2><p>初回だけ変更した64回を起点にした2学習の平均。共通先での評価は、元の簡略HU・別学習の3人表への移植試験です。時間は別プロセスの影響を含むため速度の判定には使いません。</p>']
    arms=[dict(mode=r['mode'],native=r['native']['all-all'],common=r['independent'],seconds=r['seconds'])for r in read('prices-arms')['records'] if r['mode']=='initial' and r['native']]
    for lane in ('tables','boards','cards','menu'):
        if (root/f'audit-post-{lane}.json').exists():
            arms.extend(read('post-'+lane))
    lines=[]
    for mode in dict.fromkeys(r['mode']for r in arms):
        pair=[r for r in arms if r['mode']==mode]
        if len(pair)!=2:
            raise ValueError('partial pair')
        lines.append([LABEL[mode],*[mean(x['conv'] for r in pair for x in r[k])for k in ('native','common')],*[mean(x['cohorts']['10'][k] for r in pair for x in r['common'])for k in ('absolute','signed')],mean(x['allLoss']for r in pair for x in r['common']),round(mean(r['seconds'] for r in pair))])
    html.append(table('変更点 自前NC/席 共通NC/席 共通|Δ| 共通Δ 169手損失 秒',lines))
    html+=rivers(root)
    html+=['<h2>適用判定</h2><p><strong>公開1,000回を維持。PFの木は変更しません。</strong> 浅い地点の補正を外すと、4人では混合手の絶対差は改善しても両学習でNCが悪化。6人では両学習でNCも絶対差も悪化しました。設定の一律変更を支持する結果ではありません。</p>',
           '<p>同一の反復・実時間・別の継続先を分けて測定し、固定手の絶対差と符号、全手の損失、NCとHeldを照合します。8人の標準と公開の比較には同じ第1パスを使いました。今回、追加のAWS利用はありません。</p>']
    html.append('<h2>更新式・カード除去・数値計算</h2><ul><li>3〜5回の未割引後悔の差から、正負の割引と本人到達 × 反復数²の平均を再構成。8,112行で確率の最大差は5.89×10⁻¹⁵。</li><li>3人256回の圧縮前後でPFはバイト一致。価格を記録した16判断で学習中・採点2組の行動価格、全席評価が一致。</li><li>3人の実レンジを厳密配札と照合。Foldカード除去の一次近似で、全員Fold率の誤差の96〜98%を補正。勝率で代用したEVの平均残差は0.0003bb以下。実際のPostflop戦略に対する誤差上限ではありません。</li></ul></html>')
    return ''.join(html)


if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('records',type=Path)
    parser.add_argument('output',type=Path)
    a=parser.parse_args()
    results=dict(display=display(a.records),stable=stability(a.records))
    write(a.records/'audit-stability.json',results)
    text=page(a.records,results)
    temp=a.output.with_suffix('.tmp');temp.write_text(text,encoding='utf8');temp.replace(a.output)
    print('Published',a.output,len(results['stable']),text.count('<table>'))
