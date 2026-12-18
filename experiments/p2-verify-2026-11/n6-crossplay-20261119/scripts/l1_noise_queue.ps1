# Paired evaluation noise of the L1 rows: the same mixed profiles under A's store with a second evaluation seed.
# usage: l1_noise_queue.ps1 [-Sets all,BB,UTG-CO-SB]   (A2000-es1 is the S = none row, made by l1_queue.ps1)
param([string[]]$Sets = @('all', 'BB', 'UTG-CO-SB'))
. "$PSScriptRoot\n6_env.ps1"
foreach ($s in $Sets) {
    Eval "L1es1-storeA-2000-$s" "$Runs\profiles\2000\$s.profile.json" "$Runs\stores\A2000.postflop.bin" @('--l1-eval-seed', '1')
}
