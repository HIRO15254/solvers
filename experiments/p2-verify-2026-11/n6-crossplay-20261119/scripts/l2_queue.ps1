# L2 cross-play: for each mixed Preflop profile, solve the L1 leaves again with the profile fixed
# (the stage-1 recipe of gtow-fixed/buckets.sh, default seeds), then evaluate the profile with that store.
# usage: l2_queue.ps1 [-Iterations 500] [-Sets none,all,BB,UTG-CO-SB] [-Seed 0]   (`none` is A's own profile, `all` is B's)
# -Seed N (N > 0) solves with --l1-seed N --seed N and names the runs L2sdN-...: the solve-seed noise of L2.
param([string]$Iterations = '500', [string[]]$Sets = @('none', 'all', 'BB', 'UTG-CO-SB'), [string]$Seed = '0')
. "$PSScriptRoot\n6_env.ps1"
$dir = "$Runs\l2"
foreach ($s in $Sets) {
    $fixed = if ($s -eq 'none') { "$SnapA\it002000.profile.json" } else { "$Runs\profiles\2000\$s.profile.json" }
    $run = if ($Seed -eq '0') { "L2-$Iterations-$s" } else { "L2sd$Seed-$Iterations-$s" }
    $seedArgs = if ($Seed -eq '0') { @() } else { @('--l1-seed', $Seed, '--seed', $Seed) }
    if (!(Test-Path "$dir\$run-solve.json")) {
        & $Timed -Name "$run-solve" -OutDir $dir -ExpectedPeakGB 4 -Exe "$Bin\trunk_solve.exe" -Rest ($L1 + $seedArgs + @(
            '--fixed-profile', $fixed, '--iterations', $Iterations, '--print-every', '100',
            '--output-postflop', "$dir\$run.postflop.bin", '--output', "$dir\$run-solve.json"))
    }
    Eval $run $fixed "$dir\$run.postflop.bin"
}
