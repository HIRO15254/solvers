# Run one solver command with the pre-run checks of the verification brief, a wall clock, a sampled memory peak
# and a watch on the commit that the machine can still give.
# usage: run_watched.ps1 -Name NAME -OutDir DIR -ExpectedPeakGB X -Exe PATH -StopFile PATH -Rest @(ARGS...)
#
# All amounts of memory, -ExpectedPeakGB included, are in units of 2^30 bytes.
# "Commit available" is the free commit plus what the page files may still grow by: their set maximum minus their
# present size, at most the free space of their drive. Nothing is added for page files that Windows manages itself.
# Before the start: free disk space, no other solver or cargo process, and the expected peak must be at most 70%
# of the free physical memory, at most the commit available and at most half of the installed memory.
# While it runs: the process's working set and private bytes are sampled every 250 ms, and every
# -CommitLogSeconds the free commit, the page files' room and the free physical memory are appended to
# DIR\NAME.commit.log. When the commit available is below -CommitFloorGB at two samples in a row, the stop file is
# created (the solver then stops after the current iteration and saves its state); if it is still running
# -KillAfterMinutes later, it is killed. Windows is asked not to sleep on its idle timer while this runs.
# Writes DIR\NAME.log (stdout), DIR\NAME.log.stderr and, at the end, DIR\NAME.time.
param(
    [Parameter(Mandatory)][string]$Name,
    [Parameter(Mandatory)][string]$OutDir,
    [Parameter(Mandatory)][double]$ExpectedPeakGB,
    [Parameter(Mandatory)][string]$Exe,
    [Parameter(Mandatory)][string]$StopFile,
    [double]$CommitFloorGB = 0.7,
    [int]$CommitLogSeconds = 60,
    [int]$KillAfterMinutes = 15,
    [double]$MinFreeDiskGB = 30,
    [string]$Drive = 'E',
    [Parameter(Mandatory)][string[]]$Rest
)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force $OutDir | Out-Null
$time = Join-Path $OutDir "$Name.time"
function Refuse([string]$why) {
    "refused=$why" | Set-Content $time
    throw $why
}
function PageFileRoom {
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
    return $room
}
$free = (Get-PSDrive $Drive).Free / 1GB
if ($free -lt $MinFreeDiskGB) { Refuse "free space on ${Drive}: is $([math]::Round($free,1)) GB, below $MinFreeDiskGB GB" }
$os = Get-CimInstance Win32_OperatingSystem
$availGB = $os.FreePhysicalMemory / 1MB
$commitGB = $os.FreeVirtualMemory / 1MB
$roomGB = PageFileRoom
$totalGB = $os.TotalVisibleMemorySize / 1MB
if ($ExpectedPeakGB -gt 0.7 * $availGB -or $ExpectedPeakGB -gt $commitGB + $roomGB -or $ExpectedPeakGB -gt 0.5 * $totalGB) {
    Refuse ("expected peak $ExpectedPeakGB GB exceeds 70% of the free physical memory ($([math]::Round($availGB,1)) GB), " +
        "the commit available ($([math]::Round($commitGB,1)) GB free + $([math]::Round($roomGB,1)) GB of page file room) " +
        "or half of the installed memory ($([math]::Round($totalGB,1)) GB)")
}
$busy = Get-Process | Where-Object { $_.ProcessName -match '^(cargo|rustc|solvers|solversd|trunk_solve|node_ev|l1_leaf_diag|p1_bench|l0_eval|l0_real)$' }
if ($busy) { Refuse "another solver or cargo process is running: $(($busy | ForEach-Object { $_.ProcessName + ':' + $_.Id }) -join ', ')" }
if (Test-Path $StopFile) { Remove-Item $StopFile }
$log = Join-Path $OutDir "$Name.log"
$commitLog = Join-Path $OutDir "$Name.commit.log"
"time free_commit_gb page_file_room_gb free_physical_gb working_set_gb private_gb" | Set-Content $commitLog
$argsList = foreach ($v in $Rest) {
    if ($v.Contains('"')) { throw 'argument contains a double quote' }
    '"' + ($v -replace '(\\+)$', '$1$1') + '"'
}
# A request of this thread that ends with the process (ES_CONTINUOUS | ES_SYSTEM_REQUIRED). No power setting is changed.
$power = Add-Type -Name Power -Namespace RunWatched -PassThru -MemberDefinition `
    '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint esFlags);'
[void]$power::SetThreadExecutionState([uint32]2147483649)
$watch = [Diagnostics.Stopwatch]::StartNew()
$p = Start-Process -FilePath $Exe -ArgumentList $argsList -PassThru -NoNewWindow -RedirectStandardOutput $log -RedirectStandardError "$log.stderr"
$peakWs = 0; $peakPriv = 0; $minCommit = $commitGB + $roomGB; $minFree = $commitGB; $low = 0; $stopped = ''; $stopAt = $null
$next = [DateTime]::Now.AddSeconds([math]::Min(10, $CommitLogSeconds))
while (!$p.HasExited) {
    $p.Refresh()
    if ($p.WorkingSet64 -gt $peakWs) { $peakWs = $p.WorkingSet64 }
    if ($p.PrivateMemorySize64 -gt $peakPriv) { $peakPriv = $p.PrivateMemorySize64 }
    if ([DateTime]::Now -ge $next) {
        $next = [DateTime]::Now.AddSeconds($CommitLogSeconds)
        $o = Get-CimInstance Win32_OperatingSystem
        $f = $o.FreeVirtualMemory / 1MB
        $r = PageFileRoom
        $c = $f + $r
        if ($c -lt $minCommit) { $minCommit = $c }
        if ($f -lt $minFree) { $minFree = $f }
        "{0:yyyy-MM-ddTHH:mm:ss} {1:N2} {2:N2} {3:N2} {4:N2} {5:N2}" -f [DateTime]::Now, $f, $r, ($o.FreePhysicalMemory / 1MB), ($p.WorkingSet64 / 1GB), ($p.PrivateMemorySize64 / 1GB) | Add-Content $commitLog
        if ($c -lt $CommitFloorGB) { $low++ } else { $low = 0 }
        if ($low -ge 2 -and !$stopped) {
            $stopped = "commit available below $CommitFloorGB GB at two samples in a row"
            'stop' | Set-Content $StopFile
            $stopAt = [DateTime]::Now
            "stop file written: $stopped" | Add-Content $commitLog
        }
        if ($stopAt -and ([DateTime]::Now - $stopAt).TotalMinutes -ge $KillAfterMinutes) {
            "killed: still running $KillAfterMinutes minutes after the stop file" | Add-Content $commitLog
            $stopped += '; killed'
            $p.Kill()
        }
    }
    Start-Sleep -Milliseconds 250
}
$p.WaitForExit(); $watch.Stop()
[void]$power::SetThreadExecutionState([uint32]2147483648)
@(
    "wall_seconds=$([math]::Round($watch.Elapsed.TotalSeconds, 1))"
    "peak_working_set_bytes=$peakWs"
    "peak_private_bytes=$peakPriv"
    "free_physical_gb_before=$([math]::Round($availGB, 2))"
    "free_commit_gb_before=$([math]::Round($commitGB, 2))"
    "page_file_room_gb_before=$([math]::Round($roomGB, 2))"
    "min_free_commit_gb=$([math]::Round($minFree, 2))"
    "min_commit_available_gb=$([math]::Round($minCommit, 2))"
    "free_disk_gb_before=$([math]::Round($free, 1))"
    "stopped_by_watch=$stopped"
    "exit_code=$($p.ExitCode)"
    "command=$Exe $($Rest -join ' ')"
) | Set-Content $time
"{0}: {1} s, peak working set {2:N2} GB, private {3:N2} GB, least commit available {4:N2} GB, exit {5}" -f $Name, [math]::Round($watch.Elapsed.TotalSeconds, 1), ($peakWs / 1GB), ($peakPriv / 1GB), $minCommit, $p.ExitCode
exit $p.ExitCode
