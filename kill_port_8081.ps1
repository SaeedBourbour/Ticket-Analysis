# Free TCP 8081 for mcatalog. Run as Administrator.
# TIME_WAIT rows (PID 0) do NOT block bind - only LISTENING matters.

$ErrorActionPreference = "Continue"
$Port = 8081

function Get-PortListenRows {
    param([int]$Port)
    # Only LISTENING / bound server sockets block a new bind.
    netstat -ano | Select-String ":$Port\s" | Where-Object {
        $s = $_.ToString()
        $s -match '\sLISTENING\s' -or $s -match '\sLISTEN\s'
    }
}

Write-Host "=== LISTENING on port $Port (these block bind) ===" -ForegroundColor Cyan
$listenRows = @(Get-PortListenRows -Port $Port)
if ($listenRows.Count -eq 0) {
    Write-Host "None. (TIME_WAIT leftovers are OK and are ignored.)" -ForegroundColor Green
} else {
    $listenRows | ForEach-Object { Write-Host $_ }
}

$pids = @()
foreach ($line in $listenRows) {
    $parts = ($line.ToString() -split '\s+') | Where-Object { $_ -ne '' }
    if ($parts.Count -ge 5 -and $parts[-1] -match '^\d+$') {
        $pids += [int]$parts[-1]
    }
}
$pids = $pids | Select-Object -Unique | Where-Object { $_ -gt 0 }

$hasHttpSys = $false
foreach ($procId in $pids) {
    if ($procId -eq 4) { $hasHttpSys = $true }
}

if ($hasHttpSys) {
    Write-Host ""
    Write-Host "=== http.sys / IIS owns port $Port (PID 4) - removing bindings ===" -ForegroundColor Yellow
    try {
        Import-Module WebAdministration -ErrorAction Stop
        $bindings = Get-WebBinding | Where-Object {
            $_.bindingInformation -match ":${Port}:" -or $_.bindingInformation -match ":${Port}$"
        }
        if (-not $bindings) {
            Write-Host "No binding matched port $Port - listing all bindings:"
            Get-WebBinding | Format-Table -AutoSize
        }
        foreach ($b in $bindings) {
            $siteName = ($b.ItemXPath -replace ".*@name='([^']+)'.*", '$1')
            Write-Host "Removing binding from site $siteName : $($b.protocol) $($b.bindingInformation)"
            try {
                Remove-WebBinding -Name $siteName -Protocol $b.protocol -BindingInformation $b.bindingInformation -ErrorAction Stop
            } catch {
                Write-Host "Remove-WebBinding failed: $($_.Exception.Message)"
            }
        }
        foreach ($name in @('Default Web Site', 'Landing', 'ICS-Portal', 'ICS Portal', 'NewApp')) {
            try {
                $site = Get-Website -Name $name -ErrorAction SilentlyContinue
                if ($site) {
                    Get-WebBinding -Name $name | Where-Object { $_.bindingInformation -match "$Port" } | ForEach-Object {
                        Write-Host "Remove binding on $name : $($_.bindingInformation)"
                        Remove-WebBinding -Name $name -BindingInformation $_.bindingInformation -Protocol $_.protocol
                    }
                }
            } catch {}
        }
        Write-Host "Recycling app pools..."
        Get-ChildItem IIS:\AppPools -ErrorAction SilentlyContinue | ForEach-Object {
            try { Restart-WebAppPool $_.Name } catch {}
        }
    } catch {
        Write-Host "IIS module error: $($_.Exception.Message)"
        Write-Host "Open IIS Manager, remove site binding *:${Port}, then re-run this script."
    }
}

foreach ($procId in $pids) {
    if ($procId -eq 4) { continue }
    try {
        $p = Get-Process -Id $procId -ErrorAction Stop
        Write-Host "Killing PID $procId ($($p.ProcessName)) ..." -ForegroundColor Red
        Stop-Process -Id $procId -Force -ErrorAction Stop
        Write-Host "  killed."
    } catch {
        Write-Host "Could not kill PID $procId : $($_.Exception.Message)"
    }
}

Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -match 'serve\.py|waitress|ServiceManager' } |
    ForEach-Object {
        $clip = $_.CommandLine
        if ($clip.Length -gt 120) { $clip = $clip.Substring(0, 120) }
        Write-Host "Killing leftover Python PID $($_.ProcessId) :: $clip"
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }

Start-Sleep -Seconds 1
Write-Host ""
Write-Host "=== LISTENING on port $Port after cleanup ===" -ForegroundColor Cyan
$still = @(Get-PortListenRows -Port $Port)
if ($still.Count -gt 0) {
    $still | ForEach-Object { Write-Host $_ }
    Write-Host ""
    Write-Host "STILL LISTENING. If PID is 4, delete IIS binding for port $Port then: iisreset" -ForegroundColor Red
    Write-Host "Also check: netsh interface ipv4 show excludedportrange protocol=tcp"
    exit 1
}

Write-Host "OK - nothing LISTENING on port $Port. Safe to start mcatalog." -ForegroundColor Green
$tw = @(netstat -ano | Select-String ":$Port\s" | Select-String "TIME_WAIT")
if ($tw.Count -gt 0) {
    Write-Host "Note: $($tw.Count) TIME_WAIT row(s) ignored (do not block bind)." -ForegroundColor DarkGray
}
exit 0