# Write the result tables of this experiment into ..\results from the run outputs (no solver is started).
# usage: make_results.ps1
. "$PSScriptRoot\n6_env.ps1"
$res = Join-Path (Split-Path $PSScriptRoot) 'results'
New-Item -ItemType Directory -Force $res | Out-Null
function Table([string]$File, [string[]]$Command) {
    $exe, $rest = $Command
    & $exe @rest | Set-Content "$res\$File" -Encoding utf8
    "wrote $File"
}
foreach ($it in '2000', '1000') {
    Table "l0-$it.md" @('python', "$PSScriptRoot\l0_distance.py", "$SnapA\it00$it.profile.json", "$SnapB\it00$it.profile.json")
}
$ev = "$Runs\eval"
Table 'l1-storeA-2000.md' @('python', "$PSScriptRoot\crossplay_table.py", $ev, '--a', 'A2000', '--b', 'B2000', '--prefix', 'L1-storeA-2000-', '--noise', 'A2000-es1')
Table 'l1-storeA-2000-evalseed1.md' @('python', "$PSScriptRoot\crossplay_table.py", $ev, '--a', 'A2000-es1', '--b', 'B2000', '--prefix', 'L1es1-storeA-2000-')
if (Test-Path "$ev\L1-storeB-2000-none.json") {
    Table 'l1-storeB-2000.md' @('python', "$PSScriptRoot\crossplay_table.py", $ev, '--a', 'A2000', '--b', 'B2000', '--prefix', 'L1-storeB-2000-', '--none', 'L1-storeB-2000-none')
}
if (Test-Path "$ev\L1-storeA-1000-all.json") {
    Table 'l1-storeA-1000.md' @('python', "$PSScriptRoot\crossplay_table.py", $ev, '--a', 'A1000', '--b', 'B1000', '--prefix', 'L1-storeA-1000-')
}
if (Test-Path "$ev\L2-500-none.json") {
    Table 'l2-500.md' @('python', "$PSScriptRoot\crossplay_table.py", $ev, '--a', 'A2000', '--b', 'B2000', '--prefix', 'L2-500-', '--none', 'L2-500-none')
}
if (Test-Path "$ev\L2sd1-500-none.json") {
    # The same fixed profile (A's) with another seed of the leaf solve: the floor of an L2 comparison.
    Table 'l2-500-solveseed1.md' @('python', "$PSScriptRoot\crossplay_table.py", $ev, '--a', 'L2-500-none', '--b', 'L2-500-all', '--prefix', 'L2sd1-500-', '--noise', 'L2sd1-500-none', '--noise-label', 'leafを解くseedの違い')
}
if (Test-Path "$ev\L3-2000-BB.json") {
    Table 'l3-2000.md' @('python', "$PSScriptRoot\crossplay_table.py", $ev, '--a', 'A2000', '--b', 'B2000', '--prefix', 'L3-2000-')
}
$d = "$Runs\ev"
# The tree's bet sizes are local-only, so the tables name actions without amounts.
Table 'decision-A2000.md' @('python', "$PSScriptRoot\decision_error.py", "$d\A2000.json", '--other', "$d\B2000.json", '--min-reach', '1e-4', '--hide-sizes')
Table 'decision-B2000.md' @('python', "$PSScriptRoot\decision_error.py", "$d\B2000.json", '--other', "$d\A2000.json", '--min-reach', '1e-4', '--hide-sizes')
Table 'decision-A2000-leaf-olh.md' @('python', "$PSScriptRoot\decision_error.py", "$d\A2000.json", '--other', "$d\B2000.json", '--min-reach', '1e-4', '--hide-sizes', '--leaf-error', 'srp=1.21,3bet=2.53,4bet=2.13,5bet=0.77')
Table 'decision-A2000-lines36.md' @('python', "$PSScriptRoot\decision_error.py", "$d\A2000.json", '--other', "$d\B2000.json", '--hide-sizes', '--lines', "$Wt\experiments\p2-method-2026-10\gtow-fixed\results\replan\all36-lines.txt")
# Times and memory peaks of every run.
$rows = foreach ($f in Get-ChildItem "$Runs\eval\*.time", "$Runs\ev\*.time", "$Runs\l2\*.time", "$Runs\l3\*.time", "$Runs\template\*.time" -ErrorAction SilentlyContinue) {
    $kv = @{}; Get-Content $f | ForEach-Object { $k, $v = $_ -split '=', 2; $kv[$k] = $v }
    '|{0}|{1}|{2:N2}|{3:N2}|{4}|' -f $f.BaseName, $kv.wall_seconds, ($kv.peak_working_set_bytes / 1GB), ($kv.peak_private_bytes / 1GB), $kv.exit_code
}
@('|run|wall (s)|peak working set (GB)|peak private (GB)|exit|', '|---|---:|---:|---:|---:|') + $rows | Set-Content "$res\runs.md" -Encoding utf8
'wrote runs.md'
