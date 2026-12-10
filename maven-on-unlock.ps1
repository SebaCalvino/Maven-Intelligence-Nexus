param(
    [switch]$Launch,
    [switch]$Demo,
    [switch]$AutoCall,
    [switch]$OnlyCall
)

$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$restore = Join-Path $PSScriptRoot 'restore_workspace.py'

function Restore-AfterUnlock {
    $options = @()
    if ($Launch -and !$Demo) { $options += '--launch' }
    if ($AutoCall) { $options += '--browser-call' }
    if ($OnlyCall) { $options += '--only-call' }
    & $python -B $restore @options
}

if ($Demo) {
    Restore-AfterUnlock
    exit $LASTEXITCODE
}

$eventName = 'Maven.WindowsSession'
Register-ObjectEvent -InputObject ([Microsoft.Win32.SystemEvents]) -EventName SessionSwitch -SourceIdentifier $eventName | Out-Null
try {
    Write-Host 'Maven Intelligence Nexus espera el próximo desbloqueo. Ctrl+C para salir.'
    while ($true) {
        $sessionEvent = Wait-Event -SourceIdentifier $eventName -Timeout 1
        if ($null -eq $sessionEvent) { continue }
        Remove-Event -EventIdentifier $sessionEvent.EventIdentifier
        if ($sessionEvent.SourceEventArgs.Reason -eq [Microsoft.Win32.SessionSwitchReason]::SessionUnlock) {
            Restore-AfterUnlock
        }
    }
} finally {
    Unregister-Event -SourceIdentifier $eventName -ErrorAction SilentlyContinue
}
