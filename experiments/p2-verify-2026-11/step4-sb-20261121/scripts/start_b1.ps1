# Run launch_b1.sh with a request to Windows not to sleep on its idle timer while the launcher lives (the launcher
# polls the instance from this PC; a sleeping PC would stop the deadline and the downloads).
# usage: pwsh -NoProfile -File start_b1.ps1 -Name NAME -Hours H -Types "c7a.8xlarge" -Spec SPEC_DIR -OutRoot OUT_ROOT
#                [-MaxMinutes N] [-Zones "us-east-2c"] [-Inputs DIR] [-CheckOnly]
#   SPEC_DIR  a stage folder of make_b1_specs.py;  OUT_ROOT  e.g. E:\solvers-data\p2-verify\step4\b1\cloud
# The result goes to OUT_ROOT\NAME; a line per ended launcher is appended to OUT_ROOT\launchers.log.
param(
    [Parameter(Mandatory)][string]$Name,
    [Parameter(Mandatory)][int]$Hours,
    [Parameter(Mandatory)][string]$Types,
    [Parameter(Mandatory)][string]$Spec,
    [Parameter(Mandatory)][string]$OutRoot,
    [int]$MaxMinutes = 0,
    [string]$Zones = '',
    [string]$Inputs = '',
    [switch]$CheckOnly
)
$ErrorActionPreference = 'Stop'
function ConvertTo-BashPath([string]$p) {
    $full = [System.IO.Path]::GetFullPath($p)
    return '/' + $full.Substring(0, 1).ToLower() + $full.Substring(2).Replace('\', '/')
}
$script = ConvertTo-BashPath (Join-Path $PSScriptRoot 'launch_b1.sh')
$specB = ConvertTo-BashPath $Spec
New-Item -ItemType Directory -Force $OutRoot | Out-Null
$rootB = ConvertTo-BashPath $OutRoot
$max = if ($MaxMinutes -gt 0) { "'$MaxMinutes'" } else { '' }
$env_ = "ZONES='$Zones'"
if ($Inputs) { $env_ += " INPUTS='$(ConvertTo-BashPath $Inputs)'" }
if ($CheckOnly) { $env_ += ' CHECK_ONLY=1' }
$power = Add-Type -Name Power -Namespace CloudStart -PassThru -MemberDefinition `
    '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint esFlags);'
[void]$power::SetThreadExecutionState([uint32]2147483649)   # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
& 'C:\Program Files\Git\usr\bin\bash.exe' -lc "$env_ bash '$script' '$Name' '$Hours' '$Types' '$specB' '$rootB' $max"
$code = $LASTEXITCODE
[void]$power::SetThreadExecutionState([uint32]2147483648)   # ES_CONTINUOUS: release
"{0:yyyy-MM-ddTHH:mm:ss} launcher of {1} ended with exit code {2}" -f (Get-Date), $Name, $code | Add-Content (Join-Path $OutRoot 'launchers.log')
exit $code
