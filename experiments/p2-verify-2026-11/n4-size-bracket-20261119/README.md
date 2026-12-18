# Bracketing a multi-size tree by two one-sided trees

Status 2026-11-21: sizes, nesting and timing, the first local command (nine flops on the PC) and
the SRP run (BTN open・BB call on Spot, 16 flops) are done. The second local command was not run: the bracket is
not used for the SRP band, because it does not measure the class-level gap. The numbers of the SRP run are kept
outside the repository. The entry of the campaign is [../README.md](../README.md); the summary (in Japanese) is
[../summary.md](../summary.md).

## What is tested

In a two-player zero-sum game, giving a player more options never lowers that player's value. With v(a, b) the
value of the out-of-position player (OOP) at the flop root when OOP has bet menu a and the in-position player
(IP) has bet menu b, "1" the one-size menu and "m" a menu that contains it:

    v(1,m) <= v(m,m) <= v(m,1)        and        v(1,m) <= v(1,1) <= v(m,1)

Three solves, (1,1), (1,m) and (m,1), therefore bound |v(m,m) - v(1,1)| without solving (m,m). The questions:
whether the bracket holds on our HU Postflop solver solves and how wide it is next to the true difference, how far that
range-level difference is from the class-level size gap of the KPI, and, only if the bracket is usable,
what it says for the SRP band.

## Setup

- Condition: `conditions/K1-norake.toml`, the 100bb cash table without `[economics.rake]` (with rake the payoffs do not sum to a
  constant). Ranges: the class profile of the 6-max Cash Preflop Symmetric 100bb Product solution (the HU Postflop solver task input `p1o-K1`, read only).
- Lines: the test line is BTN open・BB 3bet・BTN call (flop pot 23 BB, the 3bet line with the largest
  reach times pot among the four with HU Postflop solver answers) on the 32 flops of the shared 3bet band sample; the SRP line
  is BTN open・BB call (pot 5.5 BB) on the 16 flops of the SRP band sample.
  The action lines with sizes are in the local-only `E:\solvers-data\p2-verify\n4\line-paths.json`, which `make_configs.py --line-paths` reads by default.
- Menus: `menus.py`. (1,1) is the committed `raise` menu (bet 50% or all-in, raise 50%, 100% or all-in, two
  aggressions per street). "m" adds the bets 33% and 75%; the `n4f-` menus add them on the flop only; the
  `n42` menus are the two-size fallback (33% and 50%; 33% moved the KPI more than 75% when deciding recommendations for each resource level).
- Solve: HU Postflop solver (`solvers solve`), target `0.1%pot` (stop when NashConv / 2 <= 0.1% of the pot), storage written
  explicitly, `max_time` 10 minutes (local comparison: 20 minutes for the (m,m) tree).
- Interval of a solved tree: the summary export gives the two best-response gains separately (`expl_oop`,
  `expl_ip`; `nash_conv` is their sum, in BB like the EV values), so the game value lies in
  [ev_oop - expl_ip, ev_oop + expl_oop].

Scripts (`scripts/`): `make_configs.py` writes the configs and a `tasks.tsv` for `bench/aws/p1_run.py`;
`resources.py` tabulates size and memory with `solvers validate --resources`; `nesting.py` compares built
trees; `time_one.ps1` times one solve under the memory rules; `run_stage_b.ps1` runs a task set with a memory
budget measured at the start; `bracket.py` aggregates the local comparison. Outputs are local:
`E:\solvers-data\p2-verify\n4\`.

## Sizes, nesting and timing

### Sizes

`solvers validate --resources`, one flop of each kind per line. Each cell: nodes, then the memory estimate of a
solve in GiB with f32 storage / with i16-f32avg storage. In a menu name `ab`, a is OOP's bet menu and b IP's.

Test line BTN open・BB 3bet・BTN call (flops 2c 7c Tc, 4c Td Qc, 2c 4d 5h, 9c Jd Jh):

|menu|monotone|two-tone|rainbow|paired|
|---|---:|---:|---:|---:|
|`n4-11`|0.30M, 0.9 / 0.9|0.64M, 1.8 / 1.5|1.05M, 3.0 / 2.3|0.66M, 1.8 / 1.5|
|`n4f-m1`|0.45M, 1.3 / 1.1|0.95M, 2.5 / 2.0|1.56M, 4.2 / 3.3|0.98M, 2.5 / 2.0|
|`n4f-1m`|0.45M, 1.3 / 1.1|0.95M, 2.5 / 2.0|1.56M, 4.2 / 3.3|0.98M, 2.5 / 2.0|
|`n4f-mm`|0.59M, 1.7 / 1.4|1.25M, 3.2 / 2.5|2.06M, 5.5 / 4.2|1.30M, 3.2 / 2.6|
|`n4-m1`|0.92M, 2.6 / 2.1|1.95M, 5.2 / 4.0|3.21M, 8.9 / 6.8|2.02M, 5.2 / 4.0|
|`n4-1m`|0.92M, 2.6 / 2.1|1.95M, 5.1 / 3.9|3.21M, 8.9 / 6.8|2.02M, 5.2 / 4.0|
|`n4-mm`|2.11M, 5.8 / 4.5|4.46M, 11.8 / 9.0|7.33M, 20.4 / 15.5|4.60M, 11.8 / 9.0|
|`n42f-m1`|0.40M, 1.2 / 1.1|0.85M, 2.3 / 1.9|1.40M, 3.9 / 3.0|0.88M, 2.3 / 1.9|
|`n42f-1m`|0.40M, 1.2 / 1.1|0.85M, 2.3 / 1.9|1.40M, 3.9 / 3.0|0.88M, 2.3 / 1.9|
|`n42f-mm`|0.50M, 1.5 / 1.2|1.06M, 2.8 / 2.2|1.75M, 4.8 / 3.7|1.10M, 2.8 / 2.2|
|`n42-m1`|0.66M, 1.9 / 1.6|1.39M, 3.7 / 2.9|2.28M, 6.4 / 4.9|1.43M, 3.7 / 2.9|
|`n42-1m`|0.66M, 1.9 / 1.6|1.39M, 3.7 / 2.9|2.28M, 6.3 / 4.8|1.43M, 3.7 / 2.9|
|`n42-mm`|1.22M, 3.4 / 2.6|2.57M, 6.8 / 5.2|4.22M, 11.8 / 9.0|2.65M, 6.8 / 5.2|

SRP line BTN open・BB call (flops 3c Qc Ac, 3c Jd Kd, 2c 5d Th, 5c 5d Jh):

|menu|monotone|two-tone|rainbow|paired|
|---|---:|---:|---:|---:|
|`n4-11`|0.79M, 4.6 / 3.5|1.68M, 9.5 / 7.2|2.76M, 15.7 / 11.9|1.73M, 9.8 / 7.5|
|`n4f-m1`|1.38M, 7.7 / 5.9|2.91M, 16.2 / 12.3|4.79M, 26.9 / 20.4|3.01M, 16.8 / 12.7|
|`n4f-1m`|1.38M, 7.7 / 5.9|2.91M, 16.2 / 12.3|4.79M, 26.9 / 20.4|3.01M, 16.8 / 12.7|
|`n4f-mm`|1.96M, 10.9 / 8.3|4.15M, 22.9 / 17.3|6.83M, 38.2 / 28.9|4.29M, 23.8 / 18.0|
|`n4-m1`|3.76M, 21.0 / 15.9|7.94M, 44.4 / 33.5|13.07M, 74.3 / 56.0|8.21M, 46.2 / 34.9|
|`n4-1m`|3.76M, 21.5 / 16.3|7.94M, 45.5 / 34.4|13.07M, 76.1 / 57.4|8.21M, 47.4 / 35.7|
|`n4-mm`|10.39M, 59.0 / 44.6|21.99M, 125.6 / 94.7|36.17M, 210.2 / 158.5|22.71M, 130.6 / 98.5|
|`n42f-m1`|1.11M, 6.3 / 4.8|2.35M, 13.1 / 9.9|3.86M, 21.8 / 16.5|2.43M, 13.6 / 10.3|
|`n42f-1m`|1.11M, 6.3 / 4.8|2.35M, 13.1 / 9.9|3.86M, 21.8 / 16.5|2.43M, 13.6 / 10.3|
|`n42f-mm`|1.43M, 8.0 / 6.1|3.02M, 16.8 / 12.7|4.96M, 27.9 / 21.1|3.12M, 17.4 / 13.2|
|`n42-m1`|2.11M, 11.8 / 9.0|4.45M, 24.9 / 18.8|7.32M, 41.5 / 31.4|4.60M, 25.9 / 19.6|
|`n42-1m`|2.11M, 12.1 / 9.1|4.45M, 25.4 / 19.2|7.32M, 42.4 / 32.0|4.60M, 26.4 / 20.0|
|`n42-mm`|4.50M, 25.6 / 19.3|9.52M, 54.2 / 40.9|15.67M, 90.6 / 68.4|9.84M, 56.4 / 42.5|

### Nesting and zero-sum

- Nesting, on built trees (`nesting.py`, test line, flop 2c 7c Tc, every turn and river card): every action
  node of the smaller tree exists in the larger tree under the same history with the same actor, street and
  pot, and every action of it is there with a child of the same history and kind. Checked pairs, all nested:
  `n4-11` in each of the six larger three-size trees; `n4f-m1` in `n4-m1` and `n4f-mm`; `n4f-1m` in `n4-1m`
  and `n4f-mm`; `n4f-mm` in `n4-mm`; `n4-m1` and `n4-1m` in `n4-mm`. Action nodes on that flop: 112,000
  (1,1), 165,532 flop-only one-sided, 219,064 flop-only both, 337,948 one-sided, 764,616 both.
- Zero-sum: in each of the ten solves below `ev_oop + ev_ip` equals the pot of 23 BB within 0.000001.

### Timing

This PC (8 cores), 4 threads, one solve at a time, target 0.1% of the pot, cap 10 minutes. "Peak" is the
sampled peak of the private bytes, next to the estimate of `validate --resources`.

|flop|menu|storage|nodes|iterations|time|target reached|NashConv, % of pot|peak (estimate), GiB|ev_oop|interval|
|---|---|---|---:|---:|---:|---|---:|---:|---:|---|
|2c 7c Tc|`n4-11`|f32|0.30M|260|62 s|yes|0.20|0.84 (0.95)|12.1207|[12.1010, 12.1467]|
|2c 7c Tc|`n4-m1`|f32|0.92M|350|229 s|yes|0.20|2.53 (2.62)|12.2155|[12.1990, 12.2448]|
|2c 7c Tc|`n4-1m`|f32|0.92M|513|341 s|yes|0.20|2.51 (2.60)|12.0587|[12.0339, 12.0792]|
|2c 7c Tc|`n4-mm`|f32|2.11M|425|628 s|no (cap)|1.34|5.77 (5.84)|12.1425|[12.0163, 12.3241]|
|4c Td Qc|`n4-11`|f32|0.64M|201|91 s|yes|0.20|1.67 (1.76)|12.6290|[12.6074, 12.6524]|
|4c Td Qc|`n4-m1`|f32|1.95M|320|414 s|yes|0.20|5.11 (5.18)|12.6955|[12.6801, 12.7254]|
|4c Td Qc|`n4-1m`|f32|1.95M|471|602 s|no (cap)|0.20|5.08 (5.14)|12.5794|[12.5602, 12.6069]|
|4c Td Qc|`n42-mm`|f32|2.57M|337|560 s|yes|0.19|6.73 (6.80)|12.6185|[12.6010, 12.6451]|
|4c Td Qc|`n42-mm`|i16-f32avg|2.57M|340|570 s|yes|0.19|5.13 (5.20)|12.6184|[12.6014, 12.6450]|
|2c 4d 5h|`n42-mm`|i16-f32avg|4.22M|225|633 s|no (cap)|0.37|8.88 (8.96)|11.8848|[11.8523, 11.9373]|

- One iteration costs about 0.7 microseconds per node at 4 threads. The one-size tree needs 200 to 260
  iterations, (m,1) 320 to 350, (1,m) 470 to 510, the two-size (m,m) about 340.
- The three-size (m,m) tree did not reach the target in 10 minutes even on the smallest flop: its NashConv
  fell to 0.49% of the pot at iteration 300, jumped to 2.5% at 350 and was at 1.34% at the cap.
- i16-f32avg costs the same time and iterations as f32, gives the same value (12.6184 against 12.6185) and
  needs a quarter less memory.
- The three-size (m,m) tree on a rainbow flop (20.4 GiB with f32, 15.5 with i16-f32avg) is above half of this
  PC's installed memory (31.9 GiB), so it cannot run here under the memory rules; 11 of the 32 flops of the
  test line are rainbow. The two-size trees fit on all 32 flops with i16-f32avg.
- The inequalities hold on both flops where three trees were solved to the target (2c 7c Tc and 4c Td Qc):
  the (1,m) interval lies below the (1,1) interval, which lies below the (m,1) interval.

## Local comparison

Settings fixed after the size, nesting and timing measurements: test line BTN open・BB 3bet・BTN call; two sizes (33% and 50%) on the m side, because the three-size
(m,m) tree does not fit this PC on rainbow flops; i16-f32avg for all four trees of a flop; time cap 20 minutes
for (m,m) and 10 minutes for the other three, so that the truth is known more narrowly than the bound it is
compared with. The first command takes the first 8 flops of the sample file and the sample's one monotone flop
(4 two-tone, 3 rainbow, 1 paired, 1 monotone), 36 solves; the rest of the 32 is a second command that is run
only if the first result asks for it (same configs and output folder, so it skips what is finished):

```text
python scripts/make_configs.py P1_INPUT E:\solvers-data\p2-verify\n4\b-first --lines L06 --menus n4-11,n42-m1,n42-1m,n42-mm --storage i16-f32avg --max-time-for n42-mm=20m --flops 8 --with-monotone
python scripts/make_configs.py P1_INPUT E:\solvers-data\p2-verify\n4\b-all --lines L06 --menus n4-11,n42-m1,n42-1m,n42-mm --storage i16-f32avg --max-time-for n42-mm=20m
pwsh -NoProfile -File scripts\run_stage_b.ps1 -InputDir E:\solvers-data\p2-verify\n4\b-first -OutDir E:\solvers-data\p2-verify\n4\stage-b
python scripts/bracket.py E:\solvers-data\p2-verify\n4\stage-b --line L06 --pot 23 --flops E:\solvers-data\p2-verify\n4\b-first\flops-3bet.txt
```

`run_stage_b.ps1 -CheckOnly` lists what every solve needs and whether the run would be admitted, without
solving. Measured with nothing else open: budget 12.4 GiB, largest solve ((m,m) on a rainbow flop) 11.1 GiB,
so the three rainbow (m,m) solves run alone and the others two at a time.

`bracket.py` reads the result files and the solver logs: the four intervals, the four validity lines, the bound from
the intervals and from the point values, the difference ev(m,m) - ev(1,1) with its interval, the bound against the absolute difference (against the
half-width of the difference's interval where that interval contains zero), and the class-level gap of each seat. The
interval uses the two best-response gains of the last `iter=` line of the log (`expl_p0` is OOP), because the
result files of `p1_run.py` keep only their sum.

Flop weights: the band sample is the systematic draw of `bench_flops.py` with probability proportional to the
raw flop count over the 1755 suit classes (checked: `select_lines.sample(population(), 32, 0)` gives the file),
so every drawn flop weighs 1/32 and the line means are plain means over the 32. The file is ordered by flop
group, so its first rows are not such a draw: the nine flops of the first command show each kind of flop, and
their mean is only the mean of those nine.

### First command, 2026-11-21

Run on the PC from 07:43 to 10:02 JST (139 minutes, two solves at a time where the memory admission allowed it;
budget at the start 12.53 GiB). Exit code 0, 36 result files, no failed solve, no time cap hit, nothing rerun.
Outputs: `E:\solvers-data\p2-verify\n4\stage-b\` (`stage-b.log`, the result files, `bracket-1.txt`,
`bracket-1.json`). The second command was not run.

Values of the OOP player at the flop root. Intervals in BB; bounds, differences and gaps in % of pot.

| flop | kind | (1,1) | (m,1) | (1,m) | (m,m) | caps |
|---|---|---|---|---|---|---|
| 4c Td Qc | two-tone | 12.6289 [12.6074, 12.6525] | 12.6355 [12.6173, 12.6624] | 12.6116 [12.5897, 12.6350] | 12.6184 [12.6014, 12.6450] | - |
| 3c Jd Kc | two-tone | 13.3234 [13.3027, 13.3477] | 13.3362 [13.3191, 13.3644] | 13.3154 [13.2975, 13.3369] | 13.3267 [13.3102, 13.3532] | - |
| 2c 4d 5h | rainbow | 11.9245 [11.8993, 11.9450] | 11.9324 [11.9108, 11.9567] | 11.8786 [11.8582, 11.9037] | 11.8885 [11.8726, 11.9177] | - |
| 2c 4d Jh | rainbow | 13.2001 [13.1751, 13.2207] | 13.2113 [13.1908, 13.2364] | 13.1593 [13.1398, 13.1851] | 13.1737 [13.1522, 13.1980] | - |
| 4c 7d Ah | rainbow | 10.8347 [10.8120, 10.8574] | 10.8544 [10.8317, 10.8770] | 10.8207 [10.7991, 10.8391] | 10.8313 [10.8115, 10.8564] | - |
| 3c 4d Kc | two-tone | 12.4051 [12.3850, 12.4300] | 12.4342 [12.4153, 12.4609] | 12.3831 [12.3653, 12.4111] | 12.4049 [12.3876, 12.4332] | - |
| 5c Qc Ad | two-tone | 11.0012 [10.9769, 11.0223] | 11.0111 [10.9897, 11.0355] | 10.9874 [10.9628, 11.0076] | 10.9962 [10.9787, 11.0243] | - |
| 9c Jd Jh | paired | 13.0184 [13.0024, 13.0471] | 13.0375 [13.0225, 13.0682] | 12.9768 [12.9629, 13.0080] | 12.9935 [12.9764, 13.0216] | - |
| 2c 7c Tc | monotone | 12.1207 [12.1012, 12.1466] | 12.1966 [12.1772, 12.2229] | 12.0769 [12.0553, 12.1010] | 12.1630 [12.1430, 12.1885] | - |

caps: trees that stopped at the time cap, with their NashConv in % of pot.

| flop | kind | valid | bound | point bound | difference [interval] | against | bound / that | point bound / that | class gap BB | class gap BTN |
|---|---|---|---|---|---|---|---|---|---|---|
| 4c Td Qc | two-tone | yes | 0.27 | 0.08 | -0.05 [-0.22, +0.16] | half-width 0.19 | 1.4 | 0.4 | 0.33 | 0.38 |
| 3c Jd Kc | two-tone | yes | 0.27 | 0.06 | +0.01 [-0.16, +0.22] | half-width 0.19 | 1.4 | 0.3 | 0.27 | 0.59 |
| 2c 4d 5h | rainbow | yes | 0.38 | 0.20 | -0.16 [-0.32, +0.08] | half-width 0.20 | 1.9 | 1.0 | 1.01 | 0.91 |
| 2c 4d Jh | rainbow | yes | 0.35 | 0.18 | -0.11 [-0.30, +0.10] | half-width 0.20 | 1.8 | 0.9 | 0.95 | 0.32 |
| 4c 7d Ah | rainbow | yes | 0.28 | 0.09 | -0.01 [-0.20, +0.19] | half-width 0.20 | 1.4 | 0.4 | 1.07 | 1.15 |
| 3c 4d Kc | two-tone | yes | 0.33 | 0.13 | -0.00 [-0.18, +0.21] | half-width 0.20 | 1.7 | 0.6 | 1.00 | 0.69 |
| 5c Qc Ad | two-tone | yes | 0.26 | 0.06 | -0.02 [-0.19, +0.21] | half-width 0.20 | 1.3 | 0.3 | 0.16 | 0.22 |
| 9c Jd Jh | paired | yes | 0.37 | 0.18 | -0.11 [-0.31, +0.08] | half-width 0.20 | 1.9 | 0.9 | 1.32 | 0.61 |
| 2c 7c Tc | monotone | yes | 0.53 | 0.33 | +0.18 [-0.02, +0.38] | half-width 0.20 | 2.7 | 1.7 | 1.42 | 1.19 |

| flops | n | bound | point bound | absolute difference | difference half-interval | class gap BB | class gap BTN | bound > 5 x scale | invalid |
|---|---|---|---|---|---|---|---|---|---|
| all | 9 | 0.34 | 0.14 | 0.07 | 0.20 | 0.84 | 0.67 | 0 | 0 |
| monotone | 1 | 0.53 | 0.33 | 0.18 | 0.20 | 1.42 | 1.19 | 0 | 0 |
| paired | 1 | 0.37 | 0.18 | 0.11 | 0.20 | 1.32 | 0.61 | 0 | 0 |
| rainbow | 3 | 0.34 | 0.15 | 0.10 | 0.20 | 1.01 | 0.79 | 0 | 0 |
| two-tone | 4 | 0.28 | 0.08 | 0.02 | 0.19 | 0.44 | 0.47 | 0 | 0 |

Means give each listed flop the same weight.

The four validity lines hold on all nine flops, and the point values alone are in the same order:
(1,m) <= (m,m) <= (m,1) and (1,m) <= (1,1) <= (m,1).

Accuracy and time of the solves (target reached everywhere; the sum of the solve times is 198 minutes):

| tree | iterations | NashConv, % of pot | minutes per solve | minutes, nine flops |
|---|---|---|---|---|
| (1,1) `n4-11` | 200 to 386 | 0.195 to 0.199 | 1.0 to 2.8 | 17.5 |
| (m,1) `n42-m1` | 230 to 448 | 0.196 to 0.200 | 2.7 to 6.8 | 43.5 |
| (1,m) `n42-1m` | 231 to 453 | 0.171 to 0.199 | 2.5 to 6.8 | 45.2 |
| (m,m) `n42-mm` | 315 to 606 | 0.187 to 0.199 | 8.2 to 13.1 | 91.8 |

Against the reading fixed before the run (facts only):

- Validity: no violated line.
- Bracket width: the interval of the difference contains zero on all nine flops, so the bound is compared with the half-width of that interval.
  The bound is 1.3 to 2.7 times the half-width (0.3 to 1.7 times with the bound from the point values). No flop is above five.
- Size of the bound: from the intervals, below 0.5% of pot on eight flops and 0.53% on the monotone flop; from the point
  values, below 0.5% on all nine. The mean bound is 0.34% from the intervals and 0.14% from the point values, so
  about 0.20% of the interval bound is solver error.
- Class-level gap: the class-level gap between (1,1) and (m,m) has mean 0.84% of pot for the BB and 0.67% for the BTN,
  against an absolute difference of 0.07% (half-width 0.20%). It is several times that difference: a narrow bracket here does not mean a small
  gap at the class level.
- The means are means over these nine flops, not over the band sample.

### Solver error in the class-level gap, 2026-11-21

The (1,1) tree was solved again on two of the nine flops to target `0.05%pot` (same settings: no rake,
`i16-f32avg`, 4 threads) and compared class by class with its `0.1%pot` solve of the first command
([`scripts/class_gap.py`](scripts/class_gap.py), the same weights as the class-level gap above; % of pot):

| flop | kind | NashConv 0.1% solve | NashConv 0.05% solve | iterations | class gap BB | class gap BTN | (1,1) to (m,m): BB | BTN |
|---|---|---:|---:|---|---:|---:|---:|---:|
| 4c Td Qc | two-tone | 0.196 | 0.098 | 200, 282 | 0.04 | 0.07 | 0.33 | 0.38 |
| 2c 7c Tc | monotone | 0.198 | 0.100 | 260, 371 | 0.04 | 0.17 | 1.42 | 1.19 |

Between the two solves of the same tree the class-level gap is 0.04 to 0.17% of pot, about a tenth of the gap
between the (1,1) and the (m,m) tree on the same flops. The range mean moves by less than 0.005% of pot.
Outputs: `E:\solvers-data\p2-verify\n4\class-gap\`.

## SRP run

The job of the Spot run is [`scripts/job_stage_c.sh`](scripts/job_stage_c.sh): several `p1_run.py` input bundles
solved one after another on one instance, with a self-shutdown; a relaunch after a reclaim skips the flops whose
results were already downloaded. The multi-size menu of the SRP line comes from GTO Wizard, so the inputs, the
answers and every number computed from them are kept outside the repository.

### Run, 2026-11-21

The BTN open・BB call SRP line of 6-max Cash Preflop Symmetric 100bb Product was solved on 16 flops for three trees (the one-size tree of the condition, the
multi-size tree and the one-size 50% tree): 48 solves, target `0.1%pot`, storage `i16-f32avg`, AWS us-east-2,
Spot only. All 48 solves reached the target and none stopped at a time cap; NashConv is 0.19 to 0.20% of pot
(sum of the two seats). Cost about 2.53 USD (approved cap 5 USD). Afterwards no instance, volume, launch
template or open Spot request was left; the SRP run used no S3 storage.

Findings, without the numbers:

- The hand-grouping error of BTN open・BB call is the same against the recorded one-size answers and against the re-solved ones,
  although 15 of the 16 recorded answers had stopped at their time cap.
- The KPI of the SRP line (flop approximation against the multi-size answer) is about as large as its size gap (one-size answer
  against multi-size answer), and smaller than the recorded KPI of the 3bet and 4bet bands.
- On the SRP line too, the one-size 50% tree is closer to the multi-size answer than the one-size tree of the
  condition.

Numbers and the per-flop table: `E:\solvers-data\p2-verify\n4\stage-c\eval\report-final.md`. One copy of the
report is `2026-11-21-step3-n4-stage-c.md` under `.cache\p2-verify-handoff\reports\` of the main worktree. The
cost record is `E:\solvers-data\p2-verify\n4\stage-c\cloud\budget.md`.
