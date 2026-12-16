# L3 cross-play at 2000 iterations: the seats of SET play B's Preflop and B's Postflop strategies, the others A's.
# The store of each SET is A's store with the Postflop decisions of those seats taken from B (example l1_store_swap).
# usage: l3_queue.ps1 [-Sets UTG,HJ,CO,BTN,SB,BB,UTG-CO-SB]
param([string[]]$Sets = @('UTG', 'HJ', 'CO', 'BTN', 'SB', 'BB', 'UTG-CO-SB'))
. "$PSScriptRoot\n6_env.ps1"
$index = @{ BTN = 0; SB = 1; BB = 2; UTG = 3; HJ = 4; CO = 5 }
$dir = "$Runs\l3"
$swap = @('--config', $Tree, '--ehs2-cache', $Ehs32, '--l1-relative', "8x2:$Ehs128", '--l1-relative-prior', '10',
    '--l1-flop-groups', $Groups, '--l1-hand', 'draws', '--a', "$Runs\stores\A2000.postflop.bin", '--b', "$Runs\stores\B2000.postflop.bin")
# Check of the tool: with every seat taken from B the output must be B's store, byte for byte.
$check = "$dir\check-all.postflop.bin"
& $Timed -Name 'check-all' -OutDir $dir -ExpectedPeakGB 3 -Exe "$Bin\l1_store_swap.exe" -Rest ($swap + @('--seats', '0,1,2,3,4,5', '--output', $check))
if ((Get-FileHash $check).Hash -ne (Get-FileHash "$Runs\stores\B2000.postflop.bin").Hash) { throw 'l1_store_swap with all seats does not reproduce B' }
Remove-Item $check
'check-all: the store with all seats from B equals B'
foreach ($s in $Sets) {
    $mixed = "$dir\store-$s.postflop.bin"
    if (!(Test-Path $mixed)) {
        $seats = ($s -split '-' | ForEach-Object { $index[$_] }) -join ','
        & $Timed -Name "store-$s" -OutDir $dir -ExpectedPeakGB 3 -Exe "$Bin\l1_store_swap.exe" -Rest ($swap + @('--seats', $seats, '--output', $mixed))
    }
    Eval "L3-2000-$s" "$Runs\profiles\2000\$s.profile.json" $mixed
}
