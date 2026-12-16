# Stage B of the N4 size bracket on this PC: solve every task of INPUT on its flops with bench/aws/p1_run.py,
# under a memory budget measured at the start. Rerunning the same command continues: p1_run.py skips a flop whose
# result carries the same input fingerprint. Stop with Ctrl+C (the solve in progress is lost, finished flops stay).
# usage: pwsh -NoProfile -File run_stage_b.ps1 -InputDir DIR -OutDir DIR [-Threads 4] [-Jobs 2] [-Solvers PATH] [-CheckOnly]
#
# Budget (2^30 bytes): the smallest of 70% of the free physical memory, the commit available minus 1.5 (free commit
# plus what the page files may still grow by), and half of the installed memory. p1_run.py admits a solve with 1.15
# times its `solvers validate --resources` estimate plus 0.5, and several at once only while they fit the budget.
# Because p1_run.py lets a solve larger than the whole budget run alone, this script first validates every task on
# every flop and refuses to start when one does not fit. It also refuses when another solver or cargo process runs.
# -CheckOnly measures the budget, lists what every solve needs, says whether the run would be admitted, and exits
# without solving. Log: OUT\stage-b.log (appended).
param(
    [Parameter(Mandatory)][string]$InputDir,
    [Parameter(Mandatory)][string]$OutDir,
    [int]$Threads = 4,
    [int]$Jobs = 2,
    [string]$Solvers = 'E:\solvers-data\p2-verify\target\release\solvers.exe',
    [string]$Python = 'python',
    [switch]$CheckOnly
)
$ErrorActionPreference = 'Stop'
$runner = Join-Path $PSScriptRoot '..\..\..\p2-abstraction-2026-11\bench\aws\p1_run.py'
New-Item -ItemType Directory -Force $OutDir | Out-Null
$log = Join-Path $OutDir 'stage-b.log'
function Note([string]$text) { "$(Get-Date -Format s) $text" | Tee-Object -FilePath $log -Append }

$busy = @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -match '^(solvers|cargo|rustc|trunk_solve|node_ev_cards)$' })
if ($busy.Count) { Note "refused: another solver or cargo process is running ($($busy.ProcessName -join ', '))"; if (!$CheckOnly) { exit 2 } }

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
$os = Get-CimInstance Win32_OperatingSystem
$free = $os.FreePhysicalMemory / 1MB
$commit = $os.FreeVirtualMemory / 1MB + $room
$installed = $os.TotalVisibleMemorySize / 1MB
$budget = [math]::Round([math]::Min([math]::Min(0.7 * $free, $commit - 1.5), 0.5 * $installed), 2)
Note ("free physical {0:N1}, commit available {1:N1} (page file room {2:N1}), installed {3:N1}: budget {4} GiB" -f $free, $commit, $room, $installed, $budget)

# Every task on every flop must fit the budget alone.
$tmp = Join-Path $OutDir '.validate.toml'
$worst = 0.0; $misfits = @()
foreach ($task in (Import-Csv -Delimiter "`t" (Join-Path $InputDir 'tasks.tsv'))) {
    $text = Get-Content -Raw (Join-Path $InputDir "configs\$($task.NAME).toml")
    foreach ($row in (Get-Content (Join-Path $InputDir $task.FLOPSFILE) | Where-Object { $_.Trim() })) {
        $flop = ($row.Trim() -split '\s+')[0..2] -join ' '
        [IO.File]::WriteAllText($tmp, ($text -replace '(?m)^board\s*=\s*"Ks 7h 2d"\s*$', "board = `"$flop`""))
        $report = & $Solvers validate $tmp --resources --format json | ConvertFrom-Json
        if ($LASTEXITCODE -ne 0) { Note "refused: validate failed for $($task.NAME) on $flop"; exit 2 }
        $need = 1.15 * $report.resources.memoryEstimateBytes / 1GB + 0.5
        if ($need -gt $worst) { $worst = $need }
        if ($CheckOnly) { Note ("{0,-12} {1}  nodes {2,8}  needs {3,5:N1} GiB" -f $task.NAME, $flop, $report.resources.nodes, $need) }
        if ($need -gt $budget) { $misfits += ("{0} {1} ({2:N1})" -f $task.NAME, $flop, $need) }
    }
}
Remove-Item $tmp -ErrorAction SilentlyContinue
if ($misfits.Count) {
    Note ("refused: {0} solve(s) need more than the budget of {1} GiB: {2}" -f $misfits.Count, $budget, ($misfits -join '; '))
    exit 2
}
if ($CheckOnly) { Note ("check only: largest solve needs {0:N1} GiB of the budget of {1} GiB; the run would be admitted" -f $worst, $budget); exit 0 }
Note ("largest solve needs {0:N1} GiB; starting p1_run.py with threads={1} jobs={2}" -f $worst, $Threads, $Jobs)

# Ask Windows not to sleep on its idle timer while this runs.
$state = Add-Type -PassThru -Name Awake -Namespace N4 -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint flags);'
[void]$state::SetThreadExecutionState([uint32]'0x80000001')
$started = Get-Date
& $Python $runner $InputDir $OutDir --solvers $Solvers --threads $Threads --jobs $Jobs --memory-budget-gib $budget 2>&1 |
    ForEach-Object { "$(Get-Date -Format s) $_" } | Tee-Object -FilePath $log -Append
$code = $LASTEXITCODE
[void]$state::SetThreadExecutionState([uint32]'0x80000000')
Note ("p1_run.py ended with exit code {0} after {1:N0} minutes" -f $code, ((Get-Date) - $started).TotalMinutes)
exit $code
