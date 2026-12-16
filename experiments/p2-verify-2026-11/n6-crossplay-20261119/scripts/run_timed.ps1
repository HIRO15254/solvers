# Run one solver command with the pre-run checks of the verification brief, a wall clock and a sampled memory peak.
# usage: run_timed.ps1 -Name NAME -OutDir DIR -ExpectedPeakGB X -Exe PATH -Rest @(ARGS...)
# Writes DIR\NAME.log (stdout), DIR\NAME.log.stderr and DIR\NAME.time (wall_seconds, peak_working_set_bytes,
# peak_private_bytes; both sampled every 250 ms, so short spikes can be missed).
param(
    [Parameter(Mandatory)][string]$Name,
    [Parameter(Mandatory)][string]$OutDir,
    [Parameter(Mandatory)][double]$ExpectedPeakGB,
    [Parameter(Mandatory)][string]$Exe,
    [double]$MinFreeDiskGB = 30,
    [string]$Drive = 'E',
    [Parameter(Mandatory)][string[]]$Rest
)
$ErrorActionPreference = 'Stop'
$free = (Get-PSDrive $Drive).Free / 1GB
if ($free -lt $MinFreeDiskGB) { throw "free space on ${Drive}: is $([math]::Round($free,1)) GB, below $MinFreeDiskGB GB" }
$os = Get-CimInstance Win32_OperatingSystem
$availGB = $os.FreePhysicalMemory / 1MB
$totalGB = $os.TotalVisibleMemorySize / 1MB
if ($ExpectedPeakGB -gt 0.7 * $availGB -or $ExpectedPeakGB -gt 0.5 * $totalGB) {
    throw "expected peak $ExpectedPeakGB GB exceeds 70% of available ($([math]::Round($availGB,1)) GB) or half of installed ($([math]::Round($totalGB,1)) GB)"
}
$busy = Get-Process | Where-Object { $_.ProcessName -match '^(cargo|rustc|solvers|solversd|trunk_solve|node_ev|l1_leaf_diag|p1_bench|l0_eval|l0_real)$' }
if ($busy) { throw "another solver or cargo process is running: $(($busy | ForEach-Object { $_.ProcessName + ':' + $_.Id }) -join ', ')" }
New-Item -ItemType Directory -Force $OutDir | Out-Null
$log = Join-Path $OutDir "$Name.log"
$argsList = foreach ($v in $Rest) {
    if ($v.Contains('"')) { throw 'argument contains a double quote' }
    '"' + ($v -replace '(\\+)$', '$1$1') + '"'
}
$watch = [Diagnostics.Stopwatch]::StartNew()
$p = Start-Process -FilePath $Exe -ArgumentList $argsList -PassThru -NoNewWindow -RedirectStandardOutput $log -RedirectStandardError "$log.stderr"
$peakWs = 0; $peakPriv = 0
while (!$p.HasExited) {
    $p.Refresh()
    if ($p.WorkingSet64 -gt $peakWs) { $peakWs = $p.WorkingSet64 }
    if ($p.PrivateMemorySize64 -gt $peakPriv) { $peakPriv = $p.PrivateMemorySize64 }
    Start-Sleep -Milliseconds 250
}
$p.WaitForExit(); $watch.Stop()
@(
    "wall_seconds=$([math]::Round($watch.Elapsed.TotalSeconds, 1))"
    "peak_working_set_bytes=$peakWs"
    "peak_private_bytes=$peakPriv"
    "available_memory_gb_before=$([math]::Round($availGB, 1))"
    "free_disk_gb_before=$([math]::Round($free, 1))"
    "exit_code=$($p.ExitCode)"
    "command=$Exe $($Rest -join ' ')"
) | Set-Content (Join-Path $OutDir "$Name.time")
"{0}: {1} s, peak working set {2:N2} GB, private {3:N2} GB, exit {4}" -f $Name, [math]::Round($watch.Elapsed.TotalSeconds, 1), ($peakWs / 1GB), ($peakPriv / 1GB), $p.ExitCode
exit $p.ExitCode
