# (b): dump the action EVs of both seeds. usage: ev_queue.ps1 [-Iter 2000]
param([string]$Iter = '2000')
. "$PSScriptRoot\n6_env.ps1"
Dump "A$Iter" "$SnapA\it00$Iter.profile.json" "$Runs\stores\A$Iter.postflop.bin"
Dump "B$Iter" "$SnapB\it00$Iter.profile.json" "$Runs\stores\B$Iter.postflop.bin"
