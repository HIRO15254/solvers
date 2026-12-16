# Paths and common options of the N6 runs. Dot-source this file. Local-only inputs are read from the hind worktree.
$Hind    = 'C:\Users\PC_User\orca\workspaces\solvers\hind'
$Wt      = 'C:\Users\PC_User\solvers-wt\p2-verify-2026-11'
$Data    = 'E:\solvers-data\p2-verify'
$Bin     = "$Data\target\release\examples"
$Runs    = "$Data\runs\n6"
$Tree    = "$Hind\experiments\p2-method-2026-10\b4s-8h\b4s-gtow-raise5.toml"
$Groups  = "$Wt\experiments\p2-method-2026-10\gtow-fixed\subsets\k25-groups.txt"
$Ehs32   = "$env:LOCALAPPDATA\solvers\ehs2\v2-f32-t32-r32.postcard"
$Ehs128  = "$env:LOCALAPPDATA\solvers\ehs2\v2-f128-t128-r128.postcard"
$Tables  = "$Data\tables"
$SnapA   = "$Hind\.cache\p2-trunk\gtow-fixed\v2\e2\snap-traise5+p10+g25+hd"
$SnapB   = "$Hind\.cache\p2-trunk\gtow-fixed\v2\e2sd1\snap-traise5+p10+g25+hd+sd1"
$Timed   = "$PSScriptRoot\run_timed.ps1"
# The L1 options of the E2 solve (results/v2/aws-e2/*.time), without the solver-only ones.
$L1 = @('--config', $Tree, '--leaf-model', 'l1', '--ehs2-cache', $Ehs32, '--l1-relative', "8x2:$Ehs128",
        '--l1-relative-prior', '10', '--l1-flop-groups', $Groups, '--l1-hand', 'draws', '--tables-dir', $Tables)

# Evaluate a profile under a Postflop store: Eval NAME PROFILE POSTFLOP [extra args]
function Eval([string]$Name, [string]$Profile, [string]$Postflop, [string[]]$Extra = @(), [double]$PeakGB = 4) {
    $out = "$Runs\eval"
    if (Test-Path "$out\$Name.json") { "${Name}: already done"; return }
    & $Timed -Name $Name -OutDir $out -ExpectedPeakGB $PeakGB -Exe "$Bin\trunk_solve.exe" -Rest ($L1 + @(
        '--l1-eval-boards', '1024', '--evaluate-profile', $Profile, '--evaluate-postflop', $Postflop, '--output', "$out\$Name.json") + $Extra)
}

# (b): action EVs at every Preflop decision of one solution (example node_ev_all), same L1 options and boards.
function Dump([string]$Name, [string]$Profile, [string]$Postflop, [string]$Boards = '1024') {
    $out = "$Runs\ev"; if (Test-Path "$out\$Name.json") { "${Name}: already done"; return }
    & $Timed -Name $Name -OutDir $out -ExpectedPeakGB 4 -Exe "$Bin\node_ev_all.exe" -Rest @('--config', $Tree,
        '--ehs2-cache', $Ehs32, '--l1-relative', "8x2:$Ehs128", '--l1-relative-prior', '10', '--l1-flop-groups', $Groups,
        '--l1-hand', 'draws', '--tables-dir', $Tables, '--boards', $Boards, '--min-reach', '1e-6',
        '--profile', $Profile, '--postflop', $Postflop, '--output', "$out\$Name.json")
}
