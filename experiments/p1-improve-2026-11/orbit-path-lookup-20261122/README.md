# Direct literal post-deal policy lookup

Experiment only. `transfer.rs query-sol` answers a member history from the stock full `.sol` index and one stored action block. No source/member tree builds, terminal tables, full strategy decode, regrets, river re-solve, or member training. `query-sol-audit` remains the older full-tree single-query oracle; `query-sol-path-audit` compares all live rows on a bounded physical tree and independently replays the queried policy. Native checkpoint queries are unchanged.

## Admitted inputs and returned policy

- Self-contained cash P1 inputs, no profile or derived ranges, inline tree with only the previously admitted `spr`/`donk` conditions, explicit f32 storage, and fixed iteration stop. Source metadata and embedded config must agree; full `.sol` only. The normalized inputs may differ in public board and run/stop operations only. Both full pre-blocking range vectors must match bitwise, and a suit permutation preserving every weight must map the source board to the literal member board (flop unordered, later cards ordered).
- Parse bets/raises with the stock history tokenizer and amount matcher. For a literal card `c`, first map it to `p⁻¹(c)` using the accumulated source-to-member gauge `p`. Form the stock orbit using the source's **board-blocked** ranges and current source board. Join its representative with the actual artifact's indexed chance labels, checking the complete label set for collisions/omissions. Check the selected stock edge's weight and both seats' full singleton masks or merged sparse transitions. If the local stock gauge `q` takes the representative to `p⁻¹(c)`, advance on that edge and use `p ∘ q`. Check both new board prefixes under the composed permutation. Reject board collisions, opaque deal IDs, all-in/terminal paths without a decision, an incorrect actor, and blocked or absent private support.
- Map the concrete hand back with the final gauge and use the acting seat's stock compact index. Decode and validate the selected strategy block via stock `.sol` (including stored chunk integrity), then normalize the column in stock f64 action order. The probabilities are a behavioral distribution, not a reach probability, native checkpoint row, or independently trained policy. The JSON records both board roots, literal and source histories, concrete source combo, both gauges, actor, ordered menu, representation and iteration counts. The direct path checks traversed support, not every strategy chunk or off-path transition; keep the exhaustive audit separate for such claims. Stock index initialization still reads the whole compact index.

```sh
Q=runs/p1-round2-orbit-path/local-final/current/transfer
D=runs/p1-round2-orbit-transfer/mono-150-f32
"$Q" query-sol "$D/1.toml" "$D/0/solution.sol" 'xx[2s]xx[4d]' QcQd 0
cat > runs/path-requests.json <<'JSON'
[
  {"history":"xx[2s]xx[4d]","combo":"QcQd","seat":0},
  {"history":"xx[5s]x","combo":"AdAh","seat":1},
  {"history":"xx[2c]xx[5d]","combo":"QcQd","seat":0},
  {"history":"xx[2s]xx[4d]","combo":"QcQd","seat":0}
]
JSON
"$Q" query-sol-batch "$D/1.toml" "$D/0/solution.sol" runs/path-requests.json
```

Seat `0` is OOP and `1` is IP. The single-query optional argument asserts the actor; a batch requires it in each row. One invocation binds a single member TOML to one verified indexed artifact and retains the same open policy store across requests. `answers` preserves input order and the envelope records both paths. Each history, board, gauge and private row starts from that binding independently. A rejected row fails the entire batch without partial stdout. The stock reader's chunk cache can also be reused; no per-member policy is generated.

## Reproduce on Linux

From the repository root with Python ≥3.11, Rust compatible with the stock archive and a C linker. If a matching clean release Cargo JSON log already exists, use it instead of building again. Do not rerun existing 150-iteration solves: the test uses the same saved `.sol` for both methods. The previous helper is lifted verbatim from `62e0cbb4`, not simulated by the new implementation.

```sh
E=experiments/p1-improve-2026-11/orbit-path-lookup-20261122
P=experiments/p1-improve-2026-11/orbit-profile-transfer-20261122
S=runs/p1-round2-orbit-transfer
K="$PWD/runs/p1-path-linux-stock"
BASE=4d15a79a628056db579bec0f926b005070a9b4da
mkdir -p "$K/source"
git archive "$BASE" | tar -x -C "$K/source"
(cd "$K/source" && cargo build --locked --release -p cli --message-format=json-render-diagnostics) > "$K/cargo-stock.jsonl"
python -B "$E/verify.py" \
  --cargo-log "$K/cargo-stock.jsonl" --training-runs "$S" \
  --scratch runs/p1-path-linux-check --out runs/p1-path-linux.json
```

For archive-only hosts, extract the prior helper on a checkout with `git show "62e0cbb4:$P/transfer.rs" > prior-transfer.rs` and copy it byte-for-byte with the candidate source. Add `--previous-source /path/to/prior-transfer.rs` to the `verify.py` invocation. Both acquisition modes require Git blob SHA-1 `ecaa5a914a70ef6aa4042bb5389c7ca38ec896a3`; the supplied-source mode runs no Git command. The Windows results below were collected before adding this optional acquisition path.

`$S` needs `mono-150-f32`, `rainbow-150-f32`, and `unmerged-12-f32`, each with `0.toml`, `1.toml`, `0/solution.sol`; copy those from retained runs when available. For an otherwise empty workspace, generate **only missing representatives** (no member solves) before invoking `verify.py`:

```sh
PYTHONPATH="$P" python -B - "$S" "$K" <<'PY'
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
from run import texts, write

saved, stock = map(Path, sys.argv[1:])
inputs = SimpleNamespace(public_config=stock / 'source/examples/hu-postflop/flop_4bp.toml')
for kind, iterations in [('mono', 150), ('rainbow', 150), ('unmerged', 12)]:
    d = saved / f'{kind}-{iterations}-f32'
    if (d / '0/solution.sol').is_file():
        continue
    d.mkdir(parents=True, exist_ok=True)
    for i, raw in enumerate(texts(inputs, kind, iterations, 'f32')):
        p = d / f'{i}.toml'
        if not p.exists():
            write(p, raw)
    subprocess.run([stock / 'source/target/release/solvers', 'solve', d / '0.toml', '--out', d / '0'], check=True)
PY
```

The driver links both helpers using the same archived `.rlib`s; creates the small default-ISO fixture, an asymmetric equal-range rejection and (only if not supplied) a genuine stock no-rivers fixture under scratch; audits the small default-ISO and stock `iso_merging=false` fixtures; compares all reported literal answers to the pre-change JSON; and checks interleaved/reversed batch orders and fail-closed cases. It records input and executable hashes, first process-isolated single timings, and paired same-request wall samples for new isolated processes vs one open batch. No OS page-cache flushing, no acceptance timing, and no workspace-wide checks.

## Observed Windows evidence

[Raw results and per-answer provenance](results-windows.json), Intel Core i7-10700KF, Rust 1.97.0, one query thread. Neither saved 150-iteration 4-bet representative was retrained. Every listed answer matched the old helper's full JSON on the same immutable `.sol`. Both orderings of each same-open batch matched isolated answers, and all 20 rejection cases returned no stdout.

| Independent physical audit | Decisions | Live private rows | Bit-exact probabilities | Queried-policy EV / BR drift, both seats |
|---|---:|---:|---:|---:|
| Small monotone, default ISO | 179,832 | 2,314,872 | 4,641,560 | 0 BB |
| Small rainbow, stock `iso_merging = false` | 14,410 | 430,885 | 431,015 | 0 BB |

The oracle decodes the full stock policy, lifts it onto a separately built physical source, then transfers it to a separately built physical member and evaluates the frozen policy. The tested lookup fills a different fresh unlocked physical solver with its returned live probabilities; both stock scorers report zero iterations. The saved audit includes separate EV/BR and fused EV/gain for both seats. For the monotone case `xx[2s]xx[4d]`, the gauges are `[2,0,1,3]` at root, `[2,3,0,1]` after literal `2s`, and `[2,3,1,0]` after literal `4d`; the indexed history is `xx[2d]xx[4h]`. The interleaved `xx[2c]` reaches the same turn chart with the root gauge unchanged. The batch also checks a literal turn raise, a `bb` alias for the same raise, and a raise/call followed by a river.

| Saved representative | First single river query, old / direct | Four direct requests, isolated / same open |
|---|---:|---:|
| Monotone 150 f32, `xx[2s]xx[4d]`, `QcQd` | 1,274 / 39.4 ms | 127.5 / 32.5 ms |
| Rainbow 150 f32, `xx[2s]xx[4c]`, `QcQd` | 2,058 / 58.9 ms | 214.3 / 52.7 ms |

First single times are process-isolated pairs, not page-cache-cold measurements. Four-query times are medians of three paired batches (same requests and member, alternating arm order), including CLI launch and JSON processing. These local measurements support keeping batch mode; Linux execution and AWS acceptance timing are not claimed here.

## Isolated Linux acceptance

The [physical-tree verification](aws-audit.json) agreed with Windows on all **5,072,575** action probabilities, both players' EV and best-response values (zero drift on those fixtures), and 20 fail-closed cases. The preserved 150-iteration source files were copied unchanged; no Linux retraining was used to create another answer. The pre-registered previous helper at `5e7bad4695` and the baseline at `62e0cbb4` have the same Git blob `ecaa5a914a70ef6aa4042bb5389c7ca38ec896a3`.

| Same member and saved representative, one query thread | Previous wall | Direct wall | Previous → direct peak RSS |
|---|---:|---:|---:|
| Rainbow, literal river after two deals | 1.916 s | 45.8 ms | 412.4 → 49.9 MiB |
| Monotone, literal river after two deals | 1.190 s | 21.7 ms | 250.2 → 20.1 MiB |
| Rainbow, four mixed requests in order | 7.703 s | 48.0 ms | 412.5 → 49.8 MiB |
| Monotone, four mixed requests in order | 4.718 s | 22.1 ms | 250.2 → 20.0 MiB |

Independent medians from five alternating pairs on a single `c6a.8xlarge`. A single includes the new process, opening the `.sol`, and returning the answer. For four requests the previous method used four serial processes; the candidate opened the file once. Every complete answer was compared, including actor, menu, literal and representative histories and combo. A warm-up preceded the pairs; these are **not** disk-cache-cold times or faster CFR iterations. [Pairwise measurements and input hashes](../wave3-20261122/path-pairs.json). After running `verify.py`, reproduce with:

```sh
python3 -B experiments/p1-improve-2026-11/wave3-20261122/paired_queries.py \
  "$AUDIT_JSON" "$SAVED_INPUTS" "$AUDIT_SCRATCH/previous/transfer" \
  "$AUDIT_SCRATCH/current/transfer" "$NEW_RESULT_JSON"
```

### Cost of an entire hand chart

The [preregistered follow-on](../wave3-20261122/protocol.md) measured a workload absent from the four-question panel: opening an artifact and returning **every live hand** for one or four literal rivers. On Windows, the full first monotone chart (43 hands) took 30.2 ms versus 28.8 ms for one hand; the rainbow chart (36 hands) took 51.4 ms versus 50.3 ms. The paired full-chart/single medians were 1.049 and 1.030. Four complete charts returned 170 and 144 different hand/history answers in 33.9 and 58.1 ms, including the full per-hand JSON. Overlapping answers agreed in every arm; the single-hand anchor matched the earlier artifact audit. Do not prioritize an extra same-history cache for these narrow, single-open charts. This does not measure much wider ranges, repeated unrelated interactive processes, or the OS disk-cache-cold path.

[Windows measurements](../wave3-20261122/chart-windows.json). Run `chart_cost.py` from the same `wave3-20261122` directory with `AUDIT_JSON SAVED_INPUTS CHECKED_HELPER NEW_RESULT_JSON`. Use the **exact** executable recorded by that audit. An earlier intermediate binary was refused by the SHA-256 guard before timing.
