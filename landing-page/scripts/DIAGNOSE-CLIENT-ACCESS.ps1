# Run on INFRA-ICS01 first, then run the CLIENT commands printed at the end on a desktop PC.
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\DIAGNOSE-CLIENT-ACCESS.ps1
$ErrorActionPreference = "Continue"
Import-Module WebAdministration -ErrorAction SilentlyContinue

Write-Host "=== SERVER diagnose ==="
Write-Host "Computer: $env:COMPUTERNAME"
Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
  ForEach-Object { Write-Host "IP: $($_.IPAddress)" }

foreach ($h in @("ics-reports.mci.ir", "infra-ics01")) {
  try {
    $r = Resolve-DnsName $h -Type A -ErrorAction Stop | Where-Object { $_.IPAddress } | Select-Object -ExpandProperty IPAddress -Unique
    Write-Host "DNS $h -> $($r -join ', ')"
  } catch {
    Write-Host "DNS $h FAIL"
  }
}

foreach ($port in @(80, 443, 8000, 3001, 8090)) {
  $listen = @(Get-NetTCPConnection -LocalPort $port -State Listen -EA SilentlyContinue)
  $addrs = @($listen | Select-Object -ExpandProperty LocalAddress -Unique)
  Write-Host ("PORT {0}: count={1} addrs={2}" -f $port, $listen.Count, ($addrs -join ','))
}

Write-Host ""
Write-Host "IIS HTTPS bindings:"
Get-WebBinding | Where-Object { $_.protocol -eq 'https' } | ForEach-Object {
  Write-Host ("  {0} {1}" -f $_.ItemXPath, $_.bindingInformation)
}

Write-Host ""
Write-Host "sslcert:"
netsh http show sslcert | Select-String -Pattern "Hostname|IP:port|Certificate Hash|Error" | ForEach-Object { Write-Host "  $_" }

Write-Host ""
Write-Host "Firewall 443 rules:"
Get-NetFirewallRule -Direction Inbound -Enabled True -EA SilentlyContinue |
  Where-Object { $_.DisplayName -match '443|HTTPS|ICS|World Wide Web|IIS' } |
  ForEach-Object { Write-Host ("  {0} action={1} profile={2}" -f $_.DisplayName, $_.Action, $_.Profile) }

Write-Host ""
Write-Host "Local HTTPS probe:"
try {
  [System.Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }
  $req = [System.Net.HttpWebRequest]::Create("https://127.0.0.1/login")
  $req.Host = "ics-reports.mci.ir"
  $req.Timeout = 5000
  $resp = $req.GetResponse()
  Write-Host ("  https://ics-reports.mci.ir/login via 127.0.0.1 -> {0}" -f [int]$resp.StatusCode)
  $resp.Close()
} catch {
  $ex = $_.Exception
  if ($ex -is [System.Net.WebException] -and $ex.Response) {
    Write-Host ("  -> {0}" -f [int]$ex.Response.StatusCode)
    $ex.Response.Close()
  } else {
    Write-Host ("  FAIL {0}" -f $ex.Message)
  }
}

$ip = @(Get-NetIPAddress -AddressFamily IPv4 -EA SilentlyContinue |
  Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
  Select-Object -ExpandProperty IPAddress -First 1)
if (-not $ip) { $ip = "10.19.159.81" }

Write-Host ""
Write-Host "=== RUN ON CLIENT PC (copy/paste) ==="
Write-Host "nslookup ics-reports.mci.ir"
Write-Host "nslookup infra-ics01"
Write-Host "Test-NetConnection $ip -Port 443"
Write-Host "Test-NetConnection $ip -Port 80"
Write-Host "Test-NetConnection infra-ics01 -Port 443"
Write-Host "# Browser: https://infra-ics01/login  AND  https://ics-reports.mci.ir/login"
Write-Host "# infra OK + ics-reports REFUSED => DNS/VIP/firewall hostname policy"
Write-Host "# BOTH refuse :443 => network ACL client VLAN -> server"
