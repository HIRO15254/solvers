# 組の決め方の比べ直し：固定の組の選び直しと比べのjobと起動の経過

Preflop solver検証計画（2026-11）の組の決め方の比べ直し。正解の解き直し、固定の組の選び直し、128 boardの比べと手札だけの組を動かすscriptと、起動の経過を置く。固定の組の選び直しと比べは2026-11-22に済んだ。再現状態は`partial`（入力と記録の結果はlocal-onlyで、ここにはscriptだけを置く）。

組の決め方の比べ直しの問い、順番、先に決めた読み方は[計画](../plan.md#組の決め方の比べ直し)に、記録の棚卸し、正解の解き直し、固定の組の選び直し、128 boardの比べの結果は[まとめ](../summary.md)に、費用は[費用](../budget.md)にある。

## 状態

2026-11-22の午後の時点。

- 正解の解き直し（1 sizeの正解12本を目標0.1% potで解き直す）：済み（2026-11-21）。Spotの回収は0回で、約$1.43掛かった。
- 固定の組の選び直しの前の再現の段：済み。今のbuildの診断（6-max Cash Preflop Symmetric 100bb Product の UTG open・SB 3bet・UTG call と 6-max Tournament ICM Preflop Asymmetric Product の UTG open・HJ 3bet・UTG call、製品の組の決め方と固定の組、基準の段）は、記録とbyte単位で同じだった。約$0.29掛かった（scriptの誤りで学習の前に止まった起動1回を含む）。
- 固定の組の選び直し（候補を1因子ずつ、基準の段で学習する）：済み（2026-11-22 1時47分）。学習111本で、失敗もSpotの回収も無かった。約$1.23掛かった。
- 固定の組の自分の選択：SPRの低い5 line（6-max Cash Preflop Symmetric 100bb Product の UTG open・CO 3bet・UTG 4bet・CO call と HJ open・BB 3bet・HJ 4bet・BB call、6-max Cash Preflop Asymmetric Product の HJ open・BTN 3bet・HJ call、6-max Tournament ICM Preflop Asymmetric Product の UTG open・HJ 3bet・UTG call と UTG open・HJ 3bet・BTN 4bet・HJ call）は4 × 8・規則なし。ほかは今の設定のまま（16 × 4、prior 10）。
- 128 boardの比べ（選んだ設定を128 board、SPRの低い5 lineで学習する）：済み（2026-11-22 11時40分）。約$0.20掛かった。
- 128 boardの比べの8 × 4（基準の段で分かれなかったもう1つの候補を128 boardで学習する）：済み（2026-11-22 14時2分）。約$0.20掛かった。
- 手札だけの組の試し（6-max Tournament ICM Preflop Asymmetric Product の HJ open・BB call の基準の段）：済み（2026-11-22 12時0分）。手のまとめ方の誤差が製品の組の決め方より低く、先に決めた条件の外だった。約$0.04掛かった。
- 手札だけの組の4本（基準の段と128 board）：済み（2026-11-22 13時35分、判断「組の決め方の比べ直しの結果のまとめ方」）。`c7a.4xlarge`で約$0.31掛かった。
- どの起動も、失敗もSpotの回収も無かった。結果は[まとめ](../summary.md)の問い5にある。
- 固定の組の選び直しと比べの上限は$5（判断「固定の組の選び直しと比べの範囲と上限」）で、使ったのは約$3.70である。残りは使わない。
- cloudに動いているものは無い（2026-11-22 14時5分に、instance、volume、launch template、開いているSpot requestが0であることを確かめた）。

## 128 boardの比べの経過

2026-11-22に、利用者の決定で、128 boardの比べからは別のsessionが続けた（[判断「組の決め方の比べ直しの続きの持ち方」](../decisions.md#判断の記録)、起動は判断「128 boardの比べの起動」と判断「組の決め方の比べ直しの結果のまとめ方」）。

- 選び直した固定の組（SPRの低い5 lineで4 × 8・規則なし）を128 boardで学習し、新しい正解の手のまとめ方の誤差で採点した。参照は、固定の組の選び直しで作った基準の段の製品の組の決め方のstoreである。SPRの高い7 lineは今の設定のままなので学習せず、記録の128 boardの診断を正解の解き直しの新しい正解で採点したものを使った。
- 8 × 4も同じ5 lineで128 boardに学習した。選択を決め直すためではなく、基準の段で分からなかった4 × 8との差を確かめるためである。128 boardでは4 × 8のほうが良く、選択は変わらない。
- 手札だけの組：6-max Tournament ICM Preflop Asymmetric Product の HJ open・BB call の基準の段で1回試した（引数は`--l1-relative-prior 1e12 --l1-relative-opponent-levels none --l1-relative-low-spr-levels none`）。条件の外だったが、判断「組の決め方の比べ直しの結果のまとめ方」で4本（6-max Tournament ICM Preflop Asymmetric Product の HJ open・BB call、6-max Cash Preflop Asymmetric Product の HJ open・BTN 3bet・HJ call、6-max Cash Preflop Symmetric 100bb Product の UTG open・SB 3bet・UTG call と HJ open・BB call）の基準の段と128 boardを学習した。
- 採点は[`scripts/b2_score.py`](scripts/b2_score.py)で行った（`--choice l-4x8 --alt l-8x4`）。lineと段ごとに、製品の組の決め方、今の固定の組、選び直した固定の組、手札だけの組の手のまとめ方の誤差と、flopの対の差とSE、基準の段から128 boardへの崩れない基準を出す。12本全体の「選び直した固定の組」は、SPRの低い5 lineに4 × 8、残りに今の固定の組の診断を当てて作る。
- 6-max Tournament ICM Preflop Asymmetric Product の UTG open・HJ 3bet・BTN 4bet・HJ call は、目標に届いた56 flopを主にして採点し、64 flop全部の値を並べた（正解の解き直しで決めた扱い）。
- 起動の前に1回`-CheckOnly`を走らせたら、そのupload folderが残り、本番の起動をlauncherが断った（AWSは呼んでいない）。folderを消して起動し直した。`-CheckOnly`は別の名前で走らせるか、後でfolderを消す。
- 手札だけの組の4本は、6-max Cash Preflop Symmetric 100bb Product の HJ open・BB call の128 boardの学習（記録で4 threadの約4,300秒）が1本で時間を決めるので、16 coreの`c7a.4xlarge`で走らせた（67分）。

### 起動の前に

- cloudの起動には、利用者本人の文が要る。その文に、どの起動かと、いくらまでかが入っていること。2026-11-21には、本人の文の直後の起動だけがPCの権限の確認を通った。
- Spotだけを使う（判断「cloudで使う機械」）。基準の機械は`c7a.8xlarge`、us-east-2cである（2026-11-21は$0.423〜0.429/時、回収0回）。
- 起動の前に「使った額 + 次の見積り < 上限」を確かめる。超えるなら起動せずに利用者へ知らせる。
- 残ったprocess（launcherのシェル、aws、trunk_solve、cargo）が無いことと、us-east-2のinstance、volume、launch template、開いているSpot requestが0であることを確かめる。終わるたびにも確かめる。
- 設定fileとscriptの改行がLFであることを確かめる。2026-11-21に、CRLFのせいで、自分で消える設定が効かない起動が1回あった。
- 同じzoneで回収が2回続いたら止める。
- 16倍の段と全体の解は、行わない。組の決め方の比べ直しは固定の組の選び直しと比べの結果で閉じた（2026-11-28、判断「検証の進め方」。[判断の記録](../decisions.md#判断の記録)）。

### 起動の手順

以下、`S`はこのfolderの`scripts`、`H`は`E:\solvers-data\p2-verify\step4\b1`である。手順書は`H\README-b1.md`にある。

- specは生成済みである：`H\specs\b2-l-4x8`、`H\specs\b2-l-8x4`、`H\specs\sa-trial`、`H\specs\sa`（`python S\make_b1_specs.py --stage sa --out H\specs --exclude sa-d1@K6-L06 --machine-cores 16`）。
- 128 boardの比べが参照に使う製品の組の決め方のstoreは`H\cloud\step4-b1\final\keep`にある（39個、1.1 GB）。
- 起動は、`$env:SPOT_BLOCK_STREAK='2'`を置いてから`pwsh -NoProfile -File S\start_b1.ps1 -Name NAME -Hours H -Types TYPE -Zones "us-east-2c" -Spec H\specs\STAGE -OutRoot H\cloud -MaxMinutes N`で行う。128 boardの比べは`step4-b2`と`step4-b2-8x4`（`c7a.8xlarge`、60分）、手札だけの組の試しは`step4-sa-trial`（`c7a.2xlarge`、45分）、手札だけの組の4本は`step4-sa`（`c7a.4xlarge`、`-Hours 3`、150分）で起動した。
- launcherは、sessionが止まっても単独で終わるように、切り離して起動する。instanceは`MaxMinutes`で自分で止まる。
- 結果は`H\cloud\NAME\aws\results`に、storeは`H\cloud\NAME\final\keep`に入る。

### 用意していないもの

- `H\specs-check\`の例は古いCRLFのままで、起動には使えない。

## script

- [`scripts/stage_b0.py`](scripts/stage_b0.py)：正解の解き直しのbundle（task表、profile、config、flopの表）を作り、入力を検算する。
- [`scripts/launch_b0.sh`](scripts/launch_b0.sh)、[`scripts/start_b0.ps1`](scripts/start_b0.ps1)：正解の解き直しをSpotの1台で起動する（jobは`n4-size-bracket-20261119/scripts/job_stage_c.sh`をそのまま使う）。
- [`scripts/b0_estimate.py`](scripts/b0_estimate.py)：最初に終わったsolveから、残りの時間と費用を見積もる。
- [`scripts/b0_check.py`](scripts/b0_check.py)：1 flopを記録の設定で解いた答えを、記録の答えとclassごとに比べる。
- [`scripts/lines.tsv`](scripts/lines.tsv)、[`scripts/candidates.json`](scripts/candidates.json)：対象の12本のlineと記録の時間、固定の組の候補。
- [`scripts/make_b1_specs.py`](scripts/make_b1_specs.py)：段（`b1`、`b1c`、`b2`、`sa-trial`、`sa`、`repro`、`present-check`）ごとに、`matrix_run.py`のspec、stepの表、参照のstoreの一覧を作る。候補ごとに、製品の組の決め方の参照と固定の組のcommandがreachの指定のほかは同じであることを確かめる。
- [`scripts/matrix_keep.py`](scripts/matrix_keep.py)：`matrix_run.py`を書き換えずに、起動時に3か所だけ差し替えるwrapper（参照のstoreを残す、variantを一部のlineに限る、外から渡したstoreを使う）。
- [`scripts/matrix_dryrun.py`](scripts/matrix_dryrun.py)、[`scripts/matrix_compare.py`](scripts/matrix_compare.py)：solverを動かさずにcommandを組み立てるdry runと、記録のcommandとの比較。
- [`scripts/job_b1.sh`](scripts/job_b1.sh)：Spotの機械の上のjob。3条件を並べ、storeは回収の対象から外し、決めた分数で自分を止める。
- [`scripts/launch_b1.sh`](scripts/launch_b1.sh)、[`scripts/start_b1.ps1`](scripts/start_b1.ps1)：その起動。`CHECK_ONLY=1`でAWSを呼ぶ前に止まる。
- [`scripts/b1_estimate.py`](scripts/b1_estimate.py)：終わったstepの時間から、残りの時間と費用を見積もる。
- [`scripts/b0_rescore.py`](scripts/b0_rescore.py)：記録の診断を、古い正解と新しい正解の両方で採点する（正解の解き直し）。
- [`scripts/b1_score.py`](scripts/b1_score.py)：固定の組の選び直しの候補を新しい正解で採点し、今の固定の組との差をflopの対で出す。
- [`scripts/b2_score.py`](scripts/b2_score.py)：128 boardの比べと手札だけの組を新しい正解で採点する。128 boardと基準の段で、製品の組の決め方、今の固定の組、選び直した固定の組、手札だけの組を比べ、規則ごとの崩れない基準を出す。`--alt`で、128 boardに学習したほかの候補（8 × 4）を選択と比べる。計画のfileは`E:\solvers-data\p2-verify\step4\b2\score\plan-b2.json`にある。

scriptの引数は、各scriptの先頭にある。

## local-onlyのもの

`E:\solvers-data\p2-verify\step4\`：記録の棚卸しの集計、正解の解き直し前の記録、正解の解き直しのbundleと採点（`b0\REPORT-b0.md`、`b0\rescore\`）、固定の組の選び直しのspecと出力と採点（`b1\REPORT-b1.md`、`b1\score\final\b1-score.md`）、128 boardの比べと手札だけの組の出力（`b1\cloud\step4-b2\`、`step4-b2-8x4\`、`step4-sa-trial\`、`step4-sa\`）とまとめ（`b2\REPORT-b2.md`）と採点（`b2\score\final\b2-score.md`）、決めたことの控え（`decisions-20261121.md`）。記録の答えや、外部の解に由来するmenuで測った数値を含むので、commitしない。

引き継ぎ書（2026-11-22）は、主worktreeとこのworktreeの`.cache\p2-verify-handoff\HANDOVER-2026-11-22-p2-verify-step4.md`にある（git管理外）。正解の解き直し、固定の組の選び直し、128 boardの比べの報告の写しは、主worktreeの`.cache\p2-verify-handoff\reports\`にある（128 boardの比べは`2026-11-22-step4-b2-result.md`）。
