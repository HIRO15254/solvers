# solvers

English | [日本語](README.jp.md)

No-Limit Hold'em solvers for heads-up postflop (flop, turn, river) and
2–9 player preflop (cash and tournament ICM). Both solvers have a browser GUI
starting in v1.0.0.

## Quick start

Download the file for your OS from the
[Releases page](https://github.com/HIRO15254/solvers/releases), then follow the steps
below. You don't need to install Rust, Node.js or anything else.

### Windows

1. Download `solvers-<version>-x86_64-pc-windows-msvc.zip`.
2. Right-click the zip, open **Properties**, tick **Unblock** near the bottom, and press **OK**.
   If you skip this step, Windows shows a warning when the solver starts.
3. Right-click the zip and choose **Extract All**.
4. In the extracted folder, double-click `start-gui.cmd`. The GUI opens in your browser.

If it doesn't start, or stops right away with an error, start over with the
`-compat` zip. That build is for older CPUs without AVX2.

### macOS

1. Download the file for your Mac:
   - Apple Silicon (M1 or later): `solvers-<version>-aarch64-apple-darwin.tar.gz`
   - Intel: `solvers-<version>-x86_64-apple-darwin.tar.gz`
2. Double-click the downloaded file to extract it.
3. Open **Terminal**, type `cd ` (with a space after `cd`), drag the extracted folder
   onto the Terminal window, and press Enter.
4. Run these two lines. The GUI opens in your browser.

   ```sh
   xattr -dr com.apple.quarantine .
   sh start-gui.sh
   ```

   The first line lifts macOS Gatekeeper's block on unsigned apps for this folder only.

### Linux

```sh
tar -xzf solvers-<version>-x86_64-unknown-linux-gnu.tar.gz
cd solvers-<version>-x86_64-unknown-linux-gnu
sh start-gui.sh
```

If it doesn't start, use the `-compat` build. It is for older CPUs without AVX2.

### Solve in the GUI

1. In **Setup**, describe the spot. For a first try, you can keep the example
   that is already filled in. **Validation** on the right shows how much memory
   the solve needs.
2. Press **Solve** at the top right.
3. Watch the progress in **Runs** and wait until the solve finishes.
4. Open **Results** to see the strategy and EVs.

For heads-up Postflop, use the profile panel for locks, incentives and frequency targets;
**Lock & re-solve** in Results applies them to an existing solution. Setup can
also freeze upstream strategies to a saved run.

Keep the terminal window that opened at startup open while you use the GUI;
closing it stops the solver. Your results stay in `runs/` inside the extracted folder.

## More

- [User guide](docs/user-guide.jp.md) (Japanese): requirements, verifying downloads
  with `SHA256SUMS`, the CLI, and how to read results.
- From v1.0.0 the downloads contain both solvers; v0.2.1 and earlier contain
  only the heads-up postflop solver. The first preflop solve on a computer
  builds about 130 MB of lookup tables, which takes a few minutes on a
  16-core PC and 10 minutes or more on a computer with few cores; later
  solves reuse them. See the
  [Preflop walkthrough](docs/user-guide.jp.md#保存した解を見る) to validate a
  spot, solve it and browse the saved strategy from the CLI.
- Upgrading an older Postflop config? See the [changelog](CHANGELOG.md#unreleased)
  for settings to remove. Existing runs with supported formats still open and resume.
- For developers: [docs/README.md](docs/README.md) and the
  [development guide](docs/development.md).

## License

MIT OR Apache-2.0, at your option. Third-party components and their licenses
are listed in [LICENSE-POLICY.md](LICENSE-POLICY.md).
