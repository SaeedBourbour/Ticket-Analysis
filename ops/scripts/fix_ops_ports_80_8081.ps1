# Restore IIS :80 + :8081 reverse-proxy to Waitress :8090
# Network VIP 10.19.252.106 -> this server 10.19.159.81 is OK (firewall hide).
# Run AS ADMIN on the app server:
#   cd C:\NewProject\ServiceManager\ServiceManager
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\fix_ops_ports_80_8081.ps1

$ErrorActionPreference = "Stop"
$repo = "C:\NewProject\ServiceManager\ServiceManager"
Set-Location $repo

Write-Host "=== 0) IIS services ===" -ForegroundColor Cyan
Start-Service WAS -ErrorAction SilentlyContinue
Start-Service W3SVC -ErrorAction SilentlyContinue
Import-Module WebAdministration

Write-Host "=== 1) ARR Enable proxy ===" -ForegroundColor Cyan
try {
    Set-WebConfigurationProperty -PSPath "MACHINE/WEBROOT/APPHOST" `
        -Filter "system.webServer/proxy" -Name "enabled" -Value $true
    Write-Host "ARR proxy ON" -ForegroundColor Green
} catch {
    Write-Host "ARR enable failed: $($_.Exception.Message)" -ForegroundColor Yellow
    Write-Host "Install Application Request Routing if missing."
}

function Ensure-RewriteRules([string]$webConfigPath) {
    $dir = Split-Path $webConfigPath -Parent
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    if (Test-Path $webConfigPath) {
        Copy-Item $webConfigPath "$webConfigPath.bak_$(Get-Date -Format yyyyMMddHHmmss)" -Force
    }
    $xmlText = @"
<?xml version="1.0" encoding="utf-8"?>
<configuration>
  <system.webServer>
    <rewrite>
      <rules>
        <clear />
        <rule name="MCatalog_AppRoot" stopProcessing="true">
          <match url="^app/?$" />
          <action type="Rewrite" url="http://127.0.0.1:8090/app/services/" appendQueryString="true" />
        </rule>
        <rule name="MCatalog_AppProxy" stopProcessing="true">
          <match url="^app/(.*)" />
          <action type="Rewrite" url="http://127.0.0.1:8090/app/{R:1}" appendQueryString="true" />
        </rule>
      </rules>
    </rewrite>
    <httpErrors existingResponse="PassThrough" />
  </system.webServer>
</configuration>
"@
    $enc = New-Object System.Text.UTF8Encoding $true
    [System.IO.File]::WriteAllText($webConfigPath, $xmlText, $enc)
    Write-Host "Wrote $webConfigPath" -ForegroundColor Green
}

function Ensure-App8081SiteRules([string]$webConfigPath) {
    $dir = Split-Path $webConfigPath -Parent
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    if (Test-Path $webConfigPath) {
        Copy-Item $webConfigPath "$webConfigPath.bak_$(Get-Date -Format yyyyMMddHHmmss)" -Force
    }
    $xmlText = @"
<?xml version="1.0" encoding="utf-8"?>
<configuration>
  <system.webServer>
    <rewrite>
      <rules>
        <clear />
        <rule name="Root_To_App" stopProcessing="true">
          <match url="^$" />
          <action type="Rewrite" url="http://127.0.0.1:8090/app/services/" appendQueryString="true" />
        </rule>
        <rule name="App_Root" stopProcessing="true">
          <match url="^app/?$" />
          <action type="Rewrite" url="http://127.0.0.1:8090/app/services/" appendQueryString="true" />
        </rule>
        <rule name="App_Proxy" stopProcessing="true">
          <match url="^(.*)" />
          <action type="Rewrite" url="http://127.0.0.1:8090/{R:1}" appendQueryString="true" />
        </rule>
      </rules>
    </rewrite>
    <httpErrors existingResponse="PassThrough" />
  </system.webServer>
</configuration>
"@
    $enc = New-Object System.Text.UTF8Encoding $true
    [System.IO.File]::WriteAllText($webConfigPath, $xmlText, $enc)
    Write-Host "Wrote $webConfigPath" -ForegroundColor Green
}

Write-Host "=== 2) Default Web Site (:80) /app -> 8090 ===" -ForegroundColor Cyan
$site80 = Get-Website -Name "Default Web Site" -ErrorAction SilentlyContinue
if (-not $site80) { throw "Default Web Site not found" }
try { Start-Website -Name "Default Web Site" } catch { Write-Host $_.Exception.Message -ForegroundColor Yellow }
$phys80 = [Environment]::ExpandEnvironmentVariables($site80.physicalPath)
Write-Host "PhysicalPath :80 = $phys80"

# Merge /app rules into existing web.config without wiping portal rules if possible
$wc80 = Join-Path $phys80 "web.config"
if (Test-Path $wc80) {
    Copy-Item $wc80 "$wc80.bak_before_portfix_$(Get-Date -Format yyyyMMddHHmmss)" -Force
    [xml]$xml = Get-Content $wc80 -Raw
    $sws = $xml.SelectSingleNode("/configuration/system.webServer")
    if (-not $sws) {
        $cfg = $xml.SelectSingleNode("/configuration")
        if (-not $cfg) { throw "Invalid web.config at $wc80" }
        $sws = $xml.CreateElement("system.webServer")
        [void]$cfg.AppendChild($sws)
    }
    $rewrite = $sws.SelectSingleNode("rewrite")
    if (-not $rewrite) {
        $rewrite = $xml.CreateElement("rewrite")
        [void]$sws.AppendChild($rewrite)
    }
    $rules = $rewrite.SelectSingleNode("rules")
    if (-not $rules) {
        $rules = $xml.CreateElement("rules")
        [void]$rewrite.AppendChild($rules)
    }
    foreach ($name in @("MCatalog_AppRoot", "MCatalog_AppProxy", "ServiceManager_AppRoot", "ServiceManager_AppProxy")) {
        $old = @($rules.SelectNodes("rule") | Where-Object { $_.GetAttribute("name") -eq $name })
        foreach ($o in $old) { [void]$rules.RemoveChild($o) }
    }
    function Add-Rule([string]$name, [string]$matchUrl, [string]$actionUrl) {
        $rule = $xml.CreateElement("rule")
        [void]$rule.SetAttribute("name", $name)
        [void]$rule.SetAttribute("stopProcessing", "true")
        $m = $xml.CreateElement("match"); [void]$m.SetAttribute("url", $matchUrl); [void]$rule.AppendChild($m)
        $a = $xml.CreateElement("action")
        [void]$a.SetAttribute("type", "Rewrite")
        [void]$a.SetAttribute("url", $actionUrl)
        [void]$a.SetAttribute("appendQueryString", "true")
        [void]$rule.AppendChild($a)
        if ($rules.HasChildNodes) { [void]$rules.InsertBefore($rule, $rules.FirstChild) }
        else { [void]$rules.AppendChild($rule) }
    }
    Add-Rule "MCatalog_AppRoot" "^app/?$" "http://127.0.0.1:8090/app/services/"
    Add-Rule "MCatalog_AppProxy" "^app/(.*)" "http://127.0.0.1:8090/app/{R:1}"
    $enc = New-Object System.Text.UTF8Encoding $true
    [System.IO.File]::WriteAllText($wc80, $xml.OuterXml, $enc)
    Write-Host "Merged /app proxy into $wc80" -ForegroundColor Green
} else {
    Ensure-RewriteRules $wc80
}

Write-Host "=== 3) Site mcatalog on :8081 ===" -ForegroundColor Cyan
$appRoot = "C:\NewProject\ServiceManager\iis-app-8081"
$wc8081 = Join-Path $appRoot "web.config"
Ensure-App8081SiteRules $wc8081

$site8081 = Get-Website | Where-Object { $_.Name -eq "mcatalog" }
if (-not $site8081) {
    # Create site if missing
    New-WebAppPool -Name "mcatalog" -Force | Out-Null
    New-Website -Name "mcatalog" -Port 8081 -PhysicalPath $appRoot -ApplicationPool "mcatalog" -Force | Out-Null
    Write-Host "Created website mcatalog on :8081" -ForegroundColor Green
} else {
    Set-ItemProperty "IIS:\Sites\mcatalog" -Name physicalPath -Value $appRoot
    # Ensure binding *:8081:
    $has8081 = Get-WebBinding -Name "mcatalog" | Where-Object { $_.bindingInformation -match ":8081" }
    if (-not $has8081) {
        New-WebBinding -Name "mcatalog" -Protocol http -Port 8081 -IPAddress "*"
        Write-Host "Added binding *:8081 to mcatalog" -ForegroundColor Green
    }
    try { Start-Website -Name "mcatalog" } catch { Write-Host $_.Exception.Message -ForegroundColor Yellow }
}

# Remove accidental :8090 from DataCenter (Waitress needs 8090)
try {
    $dcBind = Get-WebBinding -Name "DataCenter" -ErrorAction SilentlyContinue |
        Where-Object { $_.bindingInformation -match ":8090" }
    foreach ($b in @($dcBind)) {
        Write-Host "Removing DataCenter binding $($b.bindingInformation)"
        Remove-WebBinding -Name "DataCenter" -Protocol $b.protocol -BindingInformation $b.bindingInformation
    }
} catch {}

Write-Host "=== 4) Firewall local allow 80/443/8081 ===" -ForegroundColor Cyan
foreach ($p in @(80, 443, 8081)) {
    $n = "ICS-Allow-TCP-$p"
    if (-not (Get-NetFirewallRule -Name $n -ErrorAction SilentlyContinue)) {
        New-NetFirewallRule -Name $n -DisplayName $n -Direction Inbound -Protocol TCP -LocalPort $p -Action Allow -Profile Any | Out-Null
    } else {
        Set-NetFirewallRule -Name $n -Enabled True -Action Allow
    }
}

Write-Host "=== 5) Recycle pools ===" -ForegroundColor Cyan
Get-Website | ForEach-Object {
    try { Restart-WebAppPool $_.applicationPool } catch {}
}

Write-Host "=== 6) Listen check ===" -ForegroundColor Cyan
netstat -ano | findstr ":80 "
netstat -ano | findstr ":8081"
netstat -ano | findstr ":8090"

Write-Host ""
Write-Host "=== 7) Local smoke (need Waitress on 8090) ===" -ForegroundColor Cyan
foreach ($url in @(
    "http://127.0.0.1:8090/app/services/",
    "http://127.0.0.1/app/services/",
    "http://127.0.0.1:8081/app/services/"
)) {
    try {
        $r = Invoke-WebRequest $url -Headers @{ Host = "ics-reports.mci.ir" } -UseBasicParsing -MaximumRedirection 0 -TimeoutSec 12
        Write-Host "OK  $url -> $($r.StatusCode)" -ForegroundColor Green
    } catch {
        if ($_.Exception.Response) {
            Write-Host "HTTP $url -> $([int]$_.Exception.Response.StatusCode)" -ForegroundColor Yellow
        } else {
            Write-Host "FAIL $url -> $($_.Exception.Message)" -ForegroundColor Red
        }
    }
}

Write-Host ""
Write-Host "DONE. Next steps:" -ForegroundColor Cyan
Write-Host "  1) Start Waitress:  .\ops\scripts\start_app_backend.ps1   (keep open)"
Write-Host "  2) Ask network: VIP 10.19.252.106 must forward TCP 80,443,8081 -> 10.19.159.81"
Write-Host "  3) Client test: http://ics-reports.mci.ir/  and  http://ics-reports.mci.ir/app/services/"
Write-Host "     Optional: http://ics-reports.mci.ir:8081/app/services/"
