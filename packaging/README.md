# solvers — No-Limit Hold'em solvers

English | [日本語](README.jp.md)

This archive includes the heads-up postflop solver (flop, turn, river) and the
Preflop solver for 2–9 players (cash and tournament ICM).

## Start

### Windows

Double-click `start-gui.cmd`. The GUI opens in your browser.

If Windows shows a warning, choose **More info** → **Run anyway**. Alternatively,
right-click the downloaded zip → **Properties** → tick **Unblock**, then extract it again.

If it doesn't start, or stops right away with an error, use the `-compat` zip.
That build is for older CPUs without AVX2.

### macOS

Open **Terminal**, type `cd ` (with a space after `cd`), drag this folder onto the
Terminal window, and press Enter. Then run these two lines. The GUI opens in your browser.

```sh
xattr -dr com.apple.quarantine .
sh start-gui.sh
```

The first line lifts macOS Gatekeeper's block on unsigned apps for this folder only.

### Linux

Run `sh start-gui.sh` in this folder. If it doesn't start, use the `-compat`
build. It is for older CPUs without AVX2.

## Solve in the GUI

1. In **Setup**, describe the spot. For a first try, you can keep the example
   that is already filled in. **Validation** on the right shows how much memory
   the solve needs.
2. Press **Solve** at the top right.
3. Watch the progress in **Runs** and wait until the solve finishes.
4. Open **Results** to see the strategy and EVs.

The page starts with heads-up postflop. For Preflop, choose **Preflop** at the
top of **Setup**; `3max_smoke` in **Load template** is a small first try. The
first Preflop solve builds tables, which takes several minutes.

For postflop, the profile panel supports locks, incentives and frequency targets. Results
offers **Lock & re-solve**; Setup can freeze upstream to a saved run.

Keep the terminal window that opened at startup open while you use the GUI;
closing it stops the solver. Your results stay in `runs/` inside this folder.

## Solve preflop from the command line

From the extracted folder, use the included short-stack, three-player example.
On Windows, replace `./solvers` with `.\solvers.exe` in PowerShell.

```sh
./solvers validate examples/mw-preflop/3max_smoke.toml --resources
./solvers solve examples/mw-preflop/3max_smoke.toml --out runs/preflop
./solvers browse runs/preflop/solution.mwsol
```

Use a new output directory if `runs/preflop` already exists. The first solve
can take time to build local showdown tables. Trees with postflop decisions
also need strength tables (EHS²). Subsequent solves reuse the tables from your
user cache; reserve disk space there or set `SOLVERS_CACHE_DIR` to a writable
directory with space. The tables are generated locally, not shipped in this
archive. This example checks that the solver runs; it does not certify
strategy quality.

Use `solvers derive --help` to see how to create a heads-up postflop input from
a saved preflop run and a selected line and flop.

## More

For the CLI and more, see the
[user guide](https://github.com/HIRO15254/solvers/blob/main/docs/user-guide.jp.md) (Japanese).

## License

MIT OR Apache-2.0, at your option. Third-party notices are in
`THIRD-PARTY-LICENSES.txt`.
