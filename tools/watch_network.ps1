param([ValidateRange(1,3600)][int]$Seconds = 30)
$ErrorActionPreference = 'Stop'
# Read-only TCP metadata observer. This is not a firewall or TLS inspector.
# No command lines, environment, process memory, URLs or payloads are read.
$diagnosticDirectory = Join-Path (Split-Path $PSScriptRoot -Parent) 'diagnostics'
New-Item -ItemType Directory -Force -Path $diagnosticDirectory | Out-Null
$reportPath = Join-Path $diagnosticDirectory ('network-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.json')
$startedUtc = (Get-Date).ToUniversalTime()
$deadlineUtc = $startedUtc.AddSeconds($Seconds)
$observations = @{}
$samples = 0
try {
    while ((Get-Date).ToUniversalTime() -lt $deadlineUtc) {
        $observedProcesses = @(Get-Process GG-IPA-Private,GG-IPA-2FA,GG-IPA-2FA-Fix,gg-ipa-engine -ErrorAction SilentlyContinue)
        foreach ($observedProcess in $observedProcesses) {
            $tcpRows = @(Get-NetTCPConnection -OwningProcess $observedProcess.Id -ErrorAction SilentlyContinue |
                Where-Object State -EQ Established)
            foreach ($tcpRow in $tcpRows) {
                $observationKey = "$($observedProcess.Id)|$($tcpRow.RemoteAddress)|$($tcpRow.RemotePort)"
                $nowUtc = (Get-Date).ToUniversalTime().ToString('o')
                if (-not $observations.ContainsKey($observationKey)) {
                    $observations[$observationKey] = [ordered]@{
                        process = $observedProcess.ProcessName
                        pid = $observedProcess.Id
                        remote_ip = $tcpRow.RemoteAddress
                        remote_port = $tcpRow.RemotePort
                        first_seen_utc = $nowUtc
                        last_seen_utc = $nowUtc
                    }
                } else { $observations[$observationKey].last_seen_utc = $nowUtc }
            }
        }
        $samples += 1
        Start-Sleep -Seconds 1
    }
} finally {
    [ordered]@{
        schema = 1
        started_utc = $startedUtc.ToString('o')
        ended_utc = (Get-Date).ToUniversalTime().ToString('o')
        samples = $samples
        visibility = 'Established TCP metadata snapshots only; short-lived connections may be missed.'
        guarantees = 'No blocking, no TLS payload inspection, no proof of absence of exfiltration.'
        observations = @($observations.Values)
    } | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $reportPath -Encoding utf8
}
Write-Output "TCP metadata report: $reportPath"
Write-Output "Distinct connection tuples observed: $($observations.Count)"
