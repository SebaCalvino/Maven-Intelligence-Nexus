$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$title = $env:MAVEN_DESKTOP_SESSION_TITLE
if ([string]::IsNullOrWhiteSpace($title)) { exit 1 }
$condition = New-Object System.Windows.Automation.PropertyCondition(
    [System.Windows.Automation.AutomationElement]::NameProperty, $title)
$scope = [System.Windows.Automation.TreeScope]::Descendants
$until = [DateTime]::UtcNow.AddSeconds(15)
$invoked = $false
while ([DateTime]::UtcNow -lt $until) {
    $buttons = @()
    foreach ($proc in (Get-Process -Name $env:MAVEN_SESSION_APP -ErrorAction SilentlyContinue)) {
        if (!$proc.MainWindowHandle) { continue }
        $window = [System.Windows.Automation.AutomationElement]::FromHandle($proc.MainWindowHandle)
        if ($proc.MainWindowTitle -ceq $title) { $window.SetFocus(); exit 0 }
        foreach ($element in $window.FindAll($scope, $condition)) {
            $kind = $element.Current.ControlType.ProgrammaticName
            if (!$element.Current.IsOffscreen -and $element.Current.LocalizedControlType -in @('heading','encabezado')) { $window.SetFocus(); exit 0 }
            if ($element.Current.IsOffscreen -or !$element.Current.IsEnabled) { continue }
            if ($kind -in @('ControlType.Button','ControlType.ListItem','ControlType.Hyperlink','ControlType.TreeItem')) {
                $buttons += $element
            }
        }
    }
    if ($env:MAVEN_SESSION_PROBE -eq "1") { exit 1 }
    # When the app was opened by thread ID, verify without selecting a same-title sidebar item.
    if ($env:MAVEN_SESSION_PROBE -ne "2" -and !$invoked -and $buttons.Count -eq 1) {
        $pattern = $null
        if ($buttons[0].TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$pattern)) {
            $pattern.Invoke()
            $invoked = $true
        } elseif ($buttons[0].TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$pattern)) {
            $pattern.Select()
            $invoked = $true
        }
    }
    Start-Sleep -Milliseconds 300
}
exit 1
