# Time one P1 solve of the N4 bracket on one flop: wall time, iterations to the target, sampled memory peak.
# usage: pwsh -NoProfile -File time_one.ps1 -InputDir DIR -OutDir DIR -Name L06-n4-mm -Flop "2c 7c Tc"
#            -EstimateGiB 5.84 [-Threads 4] [-Solvers PATH]
# The config is INPUT\configs\NAME.toml with the flop put in and the same two changes bench/aws/p1_run.py makes
# (no final checkpoint, no river strategies in the solution file). -EstimateGiB is the memory estimate of
# `solvers validate --resources` for this tree and flop; the run is admitted with 1.15 times that plus 0.5 GiB,
# under the rules of run_watched.ps1, and only if 1.5 GiB of the commit available stays free. After the solve the summary view
# is exported to OUT\NAME-FLOP.summary.csv (iterations, ev_oop, ev_ip, nash_conv, wall_secs).
param(
    [Parameter(Mandatory)][string]$InputDir,
    [Parameter(Mandatory)][string]$OutDir,
    [Parameter(Mandatory)][string]$Name,
    [Parameter(Mandatory)][string]$Flop,
    [Parameter(Mandatory)][double]$EstimateGiB,
    [int]$Threads = 4,
    [string]$Solvers = 'E:\solvers-data\p2-verify\target\release\solvers.exe'
)
$ErrorActionPreference = 'Stop'
$watched = Join-Path $PSScriptRoot '..\..\w-wizard-icm-20261119\scripts\run_watched.ps1'
$key = "$Name-" + ($Flop -replace ' ', '')
$run = Join-Path $OutDir $key
New-Item -ItemType Directory -Force $OutDir | Out-Null
if (Test-Path $run) { Remove-Item -Recurse -Force $run }
$text = Get-Content -Raw (Join-Path $InputDir "configs\$Name.toml")
$board = [regex]'(?m)^board\s*=\s*"Ks 7h 2d"\s*$'
if ($board.Matches($text).Count -ne 1) { throw 'config must contain the placeholder board' }
$text = $board.Replace($text, "board = `"$Flop`"")
$text = $text.Replace("[run]`n", "[run]`nfinal_checkpoint = false`n") + "`n[output]`nsolution_streets = `"no-rivers`"`n"
$config = Join-Path $OutDir "$key.toml"
[IO.File]::WriteAllText($config, $text)
$peak = [math]::Round(1.15 * $EstimateGiB + 0.5, 2)
$room = 0.0
if (!(Get-CimInstance Win32_ComputerSystem).AutomaticManagedPagefile) {
    $size = @{}
    Get-CimInstance Win32_PageFileUsage | ForEach-Object { $size[$_.Name.ToLower()] = $_.AllocatedBaseSize }
    foreach ($s in @(Get-CimInstance Win32_PageFileSetting)) {
        $file = $s.Name.ToLower()
        if ($s.MaximumSize -gt 0 -and $size.ContainsKey($file)) {
            $grow = [math]::Max(0.0, ($s.MaximumSize - $size[$file]) / 1024.0)
            $room += [math]::Min($grow, (Get-PSDrive $file.Substring(0, 1)).Free / 1GB)
        }
    }
}
$commit = (Get-CimInstance Win32_OperatingSystem).FreeVirtualMemory / 1MB + $room
if ($peak + 1.5 -gt $commit) { throw "expected peak $peak GiB would leave less than 1.5 GiB of the commit available ($([math]::Round($commit, 1)) GiB)" }
& $watched -Name $key -OutDir $OutDir -ExpectedPeakGB $peak -CommitFloorGB 1.5 -Exe $Solvers -StopFile (Join-Path $OutDir 'STOP') `
    -CommitLogSeconds 30 -KillAfterMinutes 2 -Rest @('solve', $config, '--out', $run, '--threads', "$Threads")
if ($LASTEXITCODE -ne 0) { throw "solve failed with exit code $LASTEXITCODE" }
& $Solvers export (Join-Path $run 'solution.sol') summary --format csv --output (Join-Path $OutDir "$key.summary.csv")
if ($LASTEXITCODE -ne 0) { throw "export failed with exit code $LASTEXITCODE" }
Get-Content (Join-Path $OutDir "$key.time")
Get-Content (Join-Path $OutDir "$key.summary.csv")
Remove-Item -Recurse -Force $run
