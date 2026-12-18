# L1 cross-play at 2000 iterations: Preflop strategies swapped seat by seat, one Postflop store, evaluation only.
# usage: l1_queue.ps1 [-Store A|B] [-Iter 2000]   (run after swap_profile.py has written the mixed profiles)
param([string]$Store = 'A', [string]$Iter = '2000', [string[]]$Sets = @('all', 'UTG', 'HJ', 'CO', 'BTN', 'SB', 'BB',
    'not-UTG', 'not-HJ', 'not-CO', 'not-BTN', 'not-SB', 'not-BB', 'UTG-CO-SB'))
. "$PSScriptRoot\n6_env.ps1"
$tag = 'it00' + $Iter
$storeFile = "$Runs\stores\$Store$Iter.postflop.bin"
# The pure solutions under their own stores, and the evaluation noise (second evaluation seed).
Eval "A$Iter" "$SnapA\$tag.profile.json" "$Runs\stores\A$Iter.postflop.bin"
Eval "B$Iter" "$SnapB\$tag.profile.json" "$Runs\stores\B$Iter.postflop.bin"
if ($Store -eq 'A' -and $Iter -eq '2000') {
    Eval "A$Iter-es1" "$SnapA\$tag.profile.json" "$Runs\stores\A$Iter.postflop.bin" @('--l1-eval-seed', '1')
}
if ($Store -eq 'B') { Eval "L1-store$Store-$Iter-none" "$SnapA\$tag.profile.json" $storeFile }
foreach ($s in $Sets) {
    if ($Store -eq 'B' -and $s -eq 'all') { continue }   # B's Preflop under B's store is B itself
    Eval "L1-store$Store-$Iter-$s" "$Runs\profiles\$Iter\$s.profile.json" $storeFile
}
