decision nodes: 178, (node, class) rows: 30082, coverage: 99.94% of the decisions in the dump (620.8 of 621.2 decisions per 100 hands; dump min_reach 1e-06)
leaf error (% of the flop pot): {'srp': 1.21, '3bet': 2.53, '4bet': 2.13, '5bet': 0.77}

|group|decisions /100 hands|gap p10|p25|p50|p75|p90|share gap<0.01|<0.05|<0.2 bb|s_seed (bb)|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|open|305.0|0.0235|0.0612|0.1352|0.2340|0.4557|4.2%|21.0%|65.4%|0.2112|
|vs open|244.6|0.0344|0.0981|0.2884|0.5712|2.0580|3.0%|14.4%|41.3%|0.7644|
|vs 3bet|60.7|0.0699|0.2641|0.9866|4.8862|6.7635|1.8%|8.1%|20.7%|1.9448|
|vs 4bet+|10.5|0.0226|0.2251|1.1490|6.4461|13.4255|4.9%|13.5%|23.6%|1.3868|
|all|620.8|0.0298|0.0811|0.1941|0.4562|1.9407|3.5%|17.0%|50.8%|0.8090|

### observed between the two solutions

|group|A's two best swap in B|B's argmax differs|regret of A's best action by B's EVs (bb/100)|
|---|---:|---:|---:|
|open|0.61%|0.61%|0.0095|
|vs open|1.32%|1.32%|0.1437|
|vs 3bet|2.15%|2.18%|0.0728|
|vs 4bet+|6.16%|7.06%|0.0515|
|all|1.13%|1.15%|0.2774|

### s = s_seed

|group|share P(flip)>0.1|share P(flip)>0.3|mean s (bb)|expected loss (bb/100)|
|---|---:|---:|---:|---:|
|open|80.0%|42.8%|0.2112|10.8775|
|vs open|79.8%|63.5%|0.7644|41.0378|
|vs 3bet|68.3%|50.8%|1.9448|21.8782|
|vs 4bet+|56.0%|42.7%|1.3868|2.2830|
|all|78.4%|51.7%|0.6186|76.0764|

上位20（w × loss）

|line|class|best / second|w (/100 hands)|gap (bb)|s (bb)|P(flip)|loss (bb/100)|
|---|---|---|---:|---:|---:|---:|---:|
|(root)|Q9o|fold / raise|0.9050|0.0036|0.2112|0.493|0.07462|
|(root)|A8o|fold / raise|0.9050|0.0160|0.2112|0.470|0.06923|
|(root)|A9o|raise / fold|0.9050|0.0170|0.2112|0.468|0.06880|
|(root)|K9o|raise / fold|0.9050|0.0179|0.2112|0.466|0.06841|
|(root)|QTo|raise / fold|0.9050|0.0206|0.2112|0.461|0.06729|
|(root)|K8o|fold / raise|0.9050|0.0221|0.2112|0.458|0.06666|
|(root)|A7o|fold / raise|0.9050|0.0335|0.2112|0.437|0.06207|
|(root)|K7o|fold / raise|0.9050|0.0350|0.2112|0.434|0.06147|
|(root)|KTo|raise / fold|0.9050|0.0362|0.2112|0.432|0.06101|
|(root)|JTo|fold / raise|0.9050|0.0390|0.2112|0.427|0.05990|
|(root)|A5o|fold / raise|0.9050|0.0410|0.2112|0.423|0.05914|
|(root)|A6o|fold / raise|0.9050|0.0416|0.2112|0.422|0.05892|
|(root)|Q8o|fold / raise|0.9050|0.0429|0.2112|0.419|0.05840|
|fold|JTo|raise / fold|0.7249|0.0081|0.2112|0.485|0.05818|
|fold|J9o|raise / fold|0.7194|0.0074|0.2112|0.486|0.05799|
|fold|A8o|fold / raise|0.7264|0.0099|0.2112|0.481|0.05768|
|(root)|ATo|raise / fold|0.9050|0.0489|0.2112|0.408|0.05616|
|(root)|K6o|fold / raise|0.9050|0.0499|0.2112|0.407|0.05579|
|fold|Q9o|raise / fold|0.7220|0.0163|0.2112|0.469|0.05514|
|(root)|J9o|fold / raise|0.9050|0.0532|0.2112|0.401|0.05459|

### s = s_seed_bin

|group|share P(flip)>0.1|share P(flip)>0.3|mean s (bb)|expected loss (bb/100)|
|---|---:|---:|---:|---:|
|open|6.0%|0.5%|0.0892|1.5102|
|vs open|11.3%|1.8%|0.0878|0.8950|
|vs 3bet|5.7%|2.5%|0.1066|0.0191|
|vs 4bet+|16.5%|5.0%|0.3007|0.0092|
|all|8.2%|1.3%|0.0939|2.4336|

上位20（w × loss）

|line|class|best / second|w (/100 hands)|gap (bb)|s (bb)|P(flip)|loss (bb/100)|
|---|---|---|---:|---:|---:|---:|---:|
|fold|T6o|fold / raise|0.7156|1.1377|1.4709|0.220|0.13257|
|fold|AKo|raise / fold|0.7395|1.2487|1.4709|0.198|0.11986|
|fold|92o|fold / raise|0.7078|1.2900|1.4709|0.190|0.10904|
|fold|94o|fold / raise|0.7086|1.3225|1.4709|0.184|0.10487|
|fold|42o|fold / raise|0.7035|1.3303|1.4709|0.183|0.10310|
|(root)|94o|fold / raise|0.9050|1.5295|1.4709|0.149|0.10276|
|(root)|62o|fold / raise|0.9050|1.6353|1.4709|0.133|0.08925|
|fold|62o|fold / raise|0.7051|1.4619|1.4709|0.160|0.08743|
|(root)|72o|fold / raise|0.9050|1.7163|1.4709|0.122|0.07991|
|fold|72o|fold / raise|0.7055|1.5388|1.4709|0.148|0.07913|
|fold|JJ|raise / fold|0.3626|1.0767|1.4709|0.232|0.07217|
|fold/fold|AKo|raise / raise:all-in|0.5782|1.7095|1.4709|0.123|0.05154|
|fold/fold/fold/fold|AKo|raise / raise:all-in|0.2527|1.1560|1.4709|0.216|0.04581|
|fold/fold|AQs|raise / fold|0.1912|1.0432|1.4709|0.239|0.03957|
|(root)|AKs|raise / fold|0.3017|1.5719|1.4709|0.143|0.03239|
|(root)|QQ|raise / fold|0.4525|2.0807|1.4709|0.079|0.02364|
|fold/fold/fold|KQs|raise / fold|0.1374|1.3095|1.4709|0.187|0.02066|
|fold|AKs|raise / fold|0.2465|1.9152|1.4709|0.096|0.01644|
|fold/fold/fold/fold|KQs|raise / raise:all-in|0.0792|1.0915|1.4709|0.229|0.01550|
|fold/fold/fold|AKo|raise / raise:all-in|0.4265|2.3280|1.4709|0.057|0.01519|

### s = s_leaf_ind

|group|share P(flip)>0.1|share P(flip)>0.3|mean s (bb)|expected loss (bb/100)|
|---|---:|---:|---:|---:|
|open|8.9%|3.9%|0.0249|0.1837|
|vs open|21.5%|10.8%|0.0694|1.1922|
|vs 3bet|20.1%|10.8%|0.1556|0.8067|
|vs 4bet+|21.4%|11.8%|0.2458|0.3253|
|all|15.2%|7.4%|0.0589|2.5079|

上位20（w × loss）

|line|class|best / second|w (/100 hands)|gap (bb)|s (bb)|P(flip)|loss (bb/100)|
|---|---|---|---:|---:|---:|---:|---:|
|(root)|33|fold / raise|0.4525|0.0115|0.1267|0.464|0.02036|
|fold/fold/fold/raise/raise/fold|AJo|call / raise|0.0569|0.0426|0.6338|0.473|0.01320|
|fold/fold/fold/raise/raise/fold|AQo|raise / call|0.0573|0.0870|0.6303|0.445|0.01204|
|raise|33|raise / fold|0.1012|0.0014|0.2793|0.498|0.01121|
|raise/fold/fold/fold/raise/fold|AKo|call / raise|0.0483|0.0112|0.5523|0.492|0.01036|
|fold/raise|33|raise / fold|0.0924|0.0104|0.2827|0.485|0.00994|
|raise|77|raise / fold|0.0987|0.0118|0.2621|0.482|0.00975|
|fold/fold/fold/raise/fold/raise|AJo|fold / call|0.0472|0.1050|0.6369|0.434|0.00969|
|(root)|44|fold / raise|0.4525|0.1085|0.1522|0.238|0.00963|
|fold|33|fold / raise|0.3513|0.0200|0.0898|0.412|0.00938|
|fold/fold/raise/raise/fold/fold|AQo|call / raise|0.0658|0.0653|0.4327|0.440|0.00933|
|fold/fold/raise|66|raise / fold|0.0808|0.0238|0.3131|0.470|0.00916|
|fold/fold/fold/raise/fold|KQo|raise / call|0.1494|0.0371|0.1966|0.425|0.00915|
|fold/fold/fold/raise/fold/raise|KJo|fold / call|0.0464|0.1294|0.6369|0.420|0.00903|
|raise/fold|33|raise / fold|0.0919|0.0231|0.2729|0.466|0.00898|
|fold/fold/fold/fold/raise|AJo|raise / call|0.1077|0.0224|0.2349|0.462|0.00894|
|raise/fold/fold|66|fold / raise|0.0816|0.0171|0.2887|0.476|0.00872|
|fold/raise|77|raise / fold|0.0904|0.0247|0.2679|0.463|0.00859|
|(root)|66|raise / fold|0.4525|0.0488|0.0961|0.306|0.00850|
|fold/fold/fold/fold/raise/raise|QTo|call / fold|0.0432|0.0111|0.4807|0.491|0.00805|

### s = s_leaf_cor

|group|share P(flip)>0.1|share P(flip)>0.3|mean s (bb)|expected loss (bb/100)|
|---|---:|---:|---:|---:|
|open|8.9%|3.9%|0.0249|0.1837|
|vs open|18.2%|8.0%|0.0618|0.7953|
|vs 3bet|19.4%|10.1%|0.1450|0.6763|
|vs 4bet+|21.4%|11.8%|0.2445|0.3208|
|all|13.8%|6.3%|0.0549|1.9761|

上位20（w × loss）

|line|class|best / second|w (/100 hands)|gap (bb)|s (bb)|P(flip)|loss (bb/100)|
|---|---|---|---:|---:|---:|---:|---:|
|(root)|33|fold / raise|0.4525|0.0115|0.1267|0.464|0.02036|
|raise|33|raise / fold|0.1012|0.0014|0.2793|0.498|0.01121|
|fold/raise|33|raise / fold|0.0924|0.0104|0.2827|0.485|0.00994|
|raise|77|raise / fold|0.0987|0.0118|0.2621|0.482|0.00975|
|fold/fold/fold/raise/fold/raise|AJo|fold / call|0.0472|0.1050|0.6369|0.434|0.00969|
|(root)|44|fold / raise|0.4525|0.1085|0.1522|0.238|0.00963|
|fold|33|fold / raise|0.3513|0.0200|0.0898|0.412|0.00938|
|fold/fold/raise|66|raise / fold|0.0808|0.0238|0.3131|0.470|0.00916|
|fold/fold/fold/raise/fold/raise|KJo|fold / call|0.0464|0.1294|0.6369|0.420|0.00903|
|raise/fold|33|raise / fold|0.0919|0.0231|0.2729|0.466|0.00898|
|raise/fold/fold|66|fold / raise|0.0816|0.0171|0.2887|0.476|0.00872|
|fold/raise|77|raise / fold|0.0904|0.0247|0.2679|0.463|0.00859|
|(root)|66|raise / fold|0.4525|0.0488|0.0961|0.306|0.00850|
|fold/fold/fold/fold/raise/raise|QTo|call / fold|0.0432|0.0111|0.4807|0.491|0.00805|
|fold/fold/fold/fold/raise/raise|KJo|call / raise:all-in|0.0441|0.0220|0.4807|0.482|0.00799|
|raise/fold/fold|99|raise / fold|0.0800|0.0339|0.2890|0.453|0.00792|
|fold/fold/fold/raise/raise/fold|AJo|call / raise|0.0569|0.0426|0.3992|0.457|0.00790|
|fold/raise/fold|33|fold / raise|0.0821|0.0391|0.2850|0.445|0.00782|
|fold/fold/fold/raise/raise/fold/raise|KQo|call / fold|0.0226|0.2054|1.0725|0.424|0.00753|
|fold/raise|66|raise / fold|0.0910|0.0703|0.2833|0.402|0.00740|

### expected loss (bb/100) by gap bin, all groups

|gap (bb)|decisions /100 hands|s_seed|s_seed_bin|s_leaf_ind|s_leaf_cor|
|---|---:|---:|---:|---:|---:|
|0–0.02|41.4|8.5474|0.0385|0.5484|0.4496|
|0.02–0.05|64.2|10.9348|0.0071|0.5280|0.3991|
|0.05–0.1|85.0|12.3507|0.0027|0.4581|0.3302|
|0.1–0.2|124.9|15.5617|0.0009|0.4274|0.3389|
|0.2–0.5|159.7|18.9087|0.0012|0.4322|0.3580|
|0.5–1|44.6|6.6776|0.9329|0.0962|0.0838|
|1–3|71.4|3.0294|1.4502|0.0176|0.0164|
|3–|29.6|0.0661|0.0000|0.0000|0.0000|

### calibration of s_seed (A against B)

|predicted P(flip) bin|decisions /100 hands|mean predicted|A's two best swap in B|B's argmax differs|
|---|---:|---:|---:|---:|
|0.00–0.02|94.9|0.3%|0.0%|0.0%|
|0.02–0.05|17.2|3.4%|0.0%|0.0%|
|0.05–0.10|22.1|7.7%|0.0%|0.0%|
|0.10–0.20|65.8|15.0%|0.0%|0.0%|
|0.20–0.30|99.6|25.2%|0.0%|0.0%|
|0.30–0.40|130.5|34.9%|0.0%|0.0%|
|0.40–0.50|190.5|45.6%|3.7%|3.7%|
|0.00–0.50|620.8|27.4%|1.1%|1.2%|

### calibration of s_seed_bin (A against B)

|predicted P(flip) bin|decisions /100 hands|mean predicted|A's two best swap in B|B's argmax differs|
|---|---:|---:|---:|---:|
|0.00–0.02|542.2|0.0%|0.1%|0.1%|
|0.02–0.05|14.5|3.3%|2.9%|2.9%|
|0.05–0.10|12.9|7.0%|4.2%|4.2%|
|0.10–0.20|35.5|15.0%|2.7%|2.7%|
|0.20–0.30|7.6|24.3%|20.9%|21.8%|
|0.30–0.40|3.6|34.3%|21.3%|21.6%|
|0.40–0.50|4.5|45.0%|45.9%|46.4%|
|0.00–0.50|620.8|1.9%|1.1%|1.2%|

### s_seed_bin (bb) by group and gap bin

|group|gap < 0.02|gap < 0.05|gap < 0.1|gap < 0.2|gap < 0.5|gap < 1|gap < 3|gap ≥ 3|
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|open|0.0049|0.0041|0.0056|0.0091|0.0406|0.3528|1.4709|0.0384|
|vs open|0.0084|0.0106|0.0109|0.0193|0.0520|0.5463|0.0795|0.0528|
|vs 3bet|0.0255|0.0270|0.0344|0.0492|0.0776|0.1049|0.1630|0.1335|
|vs 4bet+|0.0168|0.0413|0.0606|0.0769|0.1331|0.1325|0.2337|0.6038|
