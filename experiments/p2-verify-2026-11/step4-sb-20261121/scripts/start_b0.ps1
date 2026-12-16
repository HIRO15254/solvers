# Local-only: run launch_b0.sh with a request to Windows not to sleep on its idle timer while the launcher lives.
# usage: pwsh -NoProfile -File start_b0.ps1 -Name NAME -Hours H -Types "c7a.8xlarge" -Options FILE.env -Stage DIR -OutRoot DIR [-Zones "us-east-2c"] [-DryRun]
# The launcher stays in the foreground until the job is done or the deadline passes. The end of each launcher
# is appended to OutRoot\launchers.log.
param(
    [Parameter(Mandatory)][string]$Name,
    [Parameter(Mandatory)][int]$Hours,
    [Parameter(Mandatory)][string]$Types,
    [Parameter(Mandatory)][string]$Options,
    [Parameter(Mandatory)][string]$Stage,
    [Parameter(Mandatory)][string]$OutRoot,
    [string]$Zones = '',
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
$power = Add-Type -Name Power -Namespace CloudStart -PassThru -MemberDefinition `
    '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint esFlags);'
[void]$power::SetThreadExecutionState([uint32]2147483649)
$sh = ($PSScriptRoot -replace '\\', '/') + '/launch_b0.sh'
$o = $Options -replace '\\', '/'
$s = $Stage -replace '\\', '/'
$r = $OutRoot -replace '\\', '/'
$dry = if ($DryRun) { '1' } else { '0' }
& 'C:\Program Files\Git\usr\bin\bash.exe' -lc "ZONES='$Zones' DRY_RUN=$dry bash '$sh' '$Name' '$Hours' '$Types' '$o' '$s' '$r'"
$code = $LASTEXITCODE
[void]$power::SetThreadExecutionState([uint32]2147483648)
New-Item -ItemType Directory -Force $OutRoot | Out-Null
"{0:yyyy-MM-ddTHH:mm:ss} launcher of {1} ended with exit code {2}" -f (Get-Date), $Name, $code | Add-Content (Join-Path $OutRoot 'launchers.log')
exit $code
