# Enable HTTPS (443) on Default Web Site for corporate clients that only use https://
#
# Hardened servers often block default CSP (smart-card popup:
#   SCARD_W_CANCELLED_BY_USER / 0x8010006e). This script forces Software KSP / certreq.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\enable-iis-https.ps1
#
# Optional:
#   -CertificateThumbprint <thumb>
#   -PfxPath C:\certs\portal.pfx -PfxPassword (ConvertTo-SecureString '...' -AsPlainText -Force)
param(
  [string]$SiteName = "Default Web Site",
  [string]$Hosts = "ics-reports.mci.ir,infra-ics01",
  [string]$CertificateThumbprint = "",
  [string]$PfxPath = "",
  [SecureString]$PfxPassword = $null,
  [switch]$CreateSelfSignedIfMissing,
  [switch]$AllowAnyExistingCert,
  # Always create a new SAN cert for Hosts (never reuse CN=localhost)
  [switch]$ForceNewSanCert
)

$ErrorActionPreference = "Stop"
Import-Module WebAdministration -ErrorAction Stop

if (-not $PSBoundParameters.ContainsKey("CreateSelfSignedIfMissing")) {
  $CreateSelfSignedIfMissing = $true
}

function Test-LocalPort([int]$Port) {
  @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue).Count -gt 0
}

function Get-HostList([string]$Raw) {
  $list = @($Raw -split "," | ForEach-Object { $_.Trim().ToLower() } | Where-Object { $_ })
  $list += @(($env:COMPUTERNAME).ToLower())
  return @($list | Select-Object -Unique | Where-Object { $_ -match '^[a-z0-9.-]+$' })
}

function Find-BestCertificate([string[]]$Names, [string]$Thumb, [bool]$AllowAny) {
  if ($Thumb) {
    $t = ($Thumb -replace '\s', '').ToUpperInvariant()
    $c = Get-ChildItem Cert:\LocalMachine\My | Where-Object { $_.Thumbprint -eq $t } | Select-Object -First 1
    if (-not $c) { throw "Certificate thumbprint not found in LocalMachine\My: $Thumb" }
    return $c
  }

  $now = Get-Date
  $certs = @(Get-ChildItem Cert:\LocalMachine\My | Where-Object {
    $_.HasPrivateKey -and $_.NotBefore -le $now -and $_.NotAfter -gt $now
  })

  # Prefer our previously created cert
  $ours = $certs | Where-Object { $_.FriendlyName -like "ICS Portal HTTPS*" } |
    Sort-Object NotAfter -Descending | Select-Object -First 1
  if ($ours) { return $ours }

  foreach ($name in $Names) {
    $match = $certs | Where-Object {
      $_.Subject -match [regex]::Escape("CN=$name") -or
      ($_.DnsNameList -and ($_.DnsNameList.Unicode -contains $name))
    } | Sort-Object NotAfter -Descending | Select-Object -First 1
    if ($match) { return $match }
  }

  $wild = $certs | Where-Object {
    $_.DnsNameList -and ($_.DnsNameList.Unicode | Where-Object { $_ -eq "*.mci.ir" -or $_ -like "*.mci.ir" })
  } | Sort-Object NotAfter -Descending | Select-Object -First 1
  if ($wild) { return $wild }

  if ($AllowAny -and $certs.Count -gt 0) {
    # Never pick a localhost-only cert when we need real hostnames
    $usable = @($certs | Where-Object {
      $cn = [string]$_.Subject
      $sans = @()
      if ($_.DnsNameList) { $sans = @($_.DnsNameList.Unicode) }
      $isLocalOnly = ($cn -match 'CN=localhost') -and ($sans.Count -eq 0 -or ($sans | Where-Object { $_ -ne 'localhost' }).Count -eq 0)
      -not $isLocalOnly
    })
    if ($usable.Count -gt 0) {
      Write-Host "WARN: No hostname-matched cert; using a non-localhost existing cert"
      return ($usable | Sort-Object NotAfter -Descending | Select-Object -First 1)
    }
    Write-Host "WARN: Only localhost certs found; will create a new SAN certificate"
  }

  return $null
}

function New-PortalSelfSigned([string[]]$Names) {
  $primary = $Names[0]
  $friendly = "ICS Portal HTTPS ($primary)"
  Write-Host "Creating self-signed certificate for: $($Names -join ', ')"

  # Attempt 1/2: Software Key Storage Provider (avoids smart-card CSP)
  $providers = @(
    "Microsoft Software Key Storage Provider",
    "Microsoft Enhanced RSA and AES Cryptographic Provider"
  )
  foreach ($prov in $providers) {
    try {
      Write-Host "  try New-SelfSignedCertificate provider=$prov"
      $params = @{
        DnsName              = $Names
        CertStoreLocation    = "Cert:\LocalMachine\My"
        FriendlyName         = $friendly
        KeyAlgorithm         = "RSA"
        KeyLength            = 2048
        HashAlgorithm        = "SHA256"
        NotAfter             = (Get-Date).AddYears(3)
        KeyExportPolicy      = "Exportable"
        Provider             = $prov
        TextExtension        = @("2.5.29.37={text}1.3.6.1.5.5.7.3.1")
      }
      # KeySpec only for legacy CSP; skip for CNG Software KSP
      if ($prov -notlike "*Key Storage Provider*") {
        $params["KeySpec"] = "KeyExchange"
      }
      $cert = New-SelfSignedCertificate @params
      if ($cert) { return $cert }
    } catch {
      Write-Host "  failed: $($_.Exception.Message)"
    }
  }

  # Attempt 3: certreq self-signed (no smart-card UI)
  Write-Host "  try certreq.exe self-signed INF"
  $work = Join-Path $env:TEMP ("ics-https-" + [guid]::NewGuid().ToString("N"))
  New-Item -ItemType Directory -Force -Path $work | Out-Null
  try {
    $sanLines = foreach ($n in $Names) { "dns=$n&" }
    $san = ($sanLines -join "").TrimEnd("&")
    $inf = @"
[Version]
Signature="`$Windows NT$"

[NewRequest]
Subject = "CN=$primary"
FriendlyName = "$friendly"
KeyLength = 2048
KeyAlgorithm = RSA
HashAlgorithm = SHA256
Exportable = TRUE
MachineKeySet = TRUE
SMIME = FALSE
PrivateKeyArchive = FALSE
UserProtected = FALSE
UseExistingKeySet = FALSE
ProviderName = "Microsoft Software Key Storage Provider"
ProviderType = 0
RequestType = Cert
KeyUsage = 0xa0
ValidityPeriod = Years
ValidityPeriodUnits = 3

[Extensions]
2.5.29.17 = "{text}$san"
2.5.29.37 = "{text}1.3.6.1.5.5.7.3.1"
"@
    $infPath = Join-Path $work "req.inf"
    $cerPath = Join-Path $work "req.cer"
    Set-Content -LiteralPath $infPath -Value $inf -Encoding ASCII
    $out = & certreq.exe -new -f $infPath $cerPath 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $cerPath)) {
      throw "certreq -new failed: $out"
    }
    $imported = Import-Certificate -FilePath $cerPath -CertStoreLocation Cert:\LocalMachine\My
    $thumb = $imported.Thumbprint
    # Import-Certificate may not attach private key handle; locate from store
    $cert = Get-ChildItem Cert:\LocalMachine\My | Where-Object { $_.Thumbprint -eq $thumb } | Select-Object -First 1
    if (-not $cert) { throw "certreq created cert but it was not found in LocalMachine\My" }
    if (-not $cert.HasPrivateKey) {
      Write-Host "  WARN: cert has no private key visible; trying certutil -repairstore"
      & certutil -repairstore My $thumb | Out-Null
      $cert = Get-ChildItem Cert:\LocalMachine\My | Where-Object { $_.Thumbprint -eq $thumb } | Select-Object -First 1
    }
    try { $cert.FriendlyName = $friendly } catch { }
    return $cert
  } finally {
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
  }
}

function Grant-CertPrivateKeyRead([System.Security.Cryptography.X509Certificates.X509Certificate2]$Cert) {
  try {
    $rsa = [System.Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPrivateKey($Cert)
    if (-not $rsa) { return }
    if ($rsa -is [System.Security.Cryptography.RSACng]) {
      $keyPath = $rsa.Key.UniqueName
      if (-not $keyPath) { return }
      $full = Join-Path $env:ProgramData "Microsoft\Crypto\Keys\$keyPath"
      if (-not (Test-Path $full)) {
        $full = Join-Path $env:ProgramData "Microsoft\Crypto\RSA\MachineKeys\$keyPath"
      }
      if (Test-Path $full) {
        $acl = Get-Acl $full
        $rule = New-Object System.Security.AccessControl.FileSystemAccessRule(
          "IIS_IUSRS", "Read", "Allow"
        )
        $acl.AddAccessRule($rule)
        $rule2 = New-Object System.Security.AccessControl.FileSystemAccessRule(
          "NETWORK SERVICE", "Read", "Allow"
        )
        $acl.AddAccessRule($rule2)
        Set-Acl -Path $full -AclObject $acl
        Write-Host "Granted IIS_IUSRS/NETWORK SERVICE read on private key"
      }
    }
  } catch {
    Write-Host "Private key ACL skip: $($_.Exception.Message)"
  }
}

function Ensure-HttpsBinding([string]$Site, [string]$HostName, [string]$Thumbprint) {
  $thumb = ($Thumbprint -replace '\s', '').ToUpperInvariant()
  $bindingInfo = "*:443:$HostName"

  $existing = @(Get-WebBinding -Name $Site -Protocol https -ErrorAction SilentlyContinue |
    Where-Object { [string]$_.bindingInformation -eq $bindingInfo })

  if ($existing.Count -eq 0) {
    New-WebBinding -Name $Site -Protocol https -Port 443 -IPAddress "*" -HostHeader $HostName -SslFlags 1
    Write-Host "Added HTTPS binding: https://$HostName/"
  } else {
    Write-Host "HTTPS binding already present: https://$HostName/"
  }

  $appId = "{4dc3e181-e14b-4a21-b022-59fc669b0914}"
  $null = netsh http delete sslcert hostnameport="${HostName}:443" 2>$null
  $add = netsh http add sslcert hostnameport="${HostName}:443" certhash=$thumb appid="$appId" certstorename=MY 2>&1 | Out-String
  if ($LASTEXITCODE -ne 0) {
    throw "Failed SNI sslcert for ${HostName}:443. $add"
  }
  Write-Host "Certificate bound for ${HostName}:443 (SNI) thumb=$thumb"
}

Write-Host "=== Enable IIS HTTPS (port 443) ==="
Write-Host "Computer: $env:COMPUTERNAME"
$hostList = Get-HostList $Hosts
Write-Host "Hostnames: $($hostList -join ', ')"
Write-Host ""

$fwName = "ICS Portal HTTPS"
$rule = Get-NetFirewallRule -DisplayName $fwName -ErrorAction SilentlyContinue
if (-not $rule) {
  New-NetFirewallRule -DisplayName $fwName -Direction Inbound -Protocol TCP -LocalPort 443 -Action Allow -Profile Any | Out-Null
  Write-Host "Firewall allow TCP 443"
} else {
  Enable-NetFirewallRule -DisplayName $fwName -ErrorAction SilentlyContinue
  Write-Host "Firewall already allows TCP 443"
}

if ($PfxPath) {
  if (-not (Test-Path -LiteralPath $PfxPath)) { throw "PFX not found: $PfxPath" }
  if (-not $PfxPassword) { throw "Pass -PfxPassword when using -PfxPath" }
  $imported = Import-PfxCertificate -FilePath $PfxPath -CertStoreLocation Cert:\LocalMachine\My -Password $PfxPassword
  $CertificateThumbprint = $imported.Thumbprint
  Write-Host "Imported PFX thumbprint=$CertificateThumbprint"
}

$cert = $null
if ($ForceNewSanCert -and -not $CertificateThumbprint -and -not $PfxPath) {
  Write-Host "ForceNewSanCert: creating SAN certificate for $($hostList -join ', ')"
  $cert = New-PortalSelfSigned -Names $hostList
} else {
  $cert = Find-BestCertificate -Names $hostList -Thumb $CertificateThumbprint -AllowAny:$AllowAnyExistingCert
  if (-not $cert) {
    if (-not $CreateSelfSignedIfMissing) {
      throw "No usable certificate in LocalMachine\My. Pass -CertificateThumbprint or -PfxPath."
    }
    try {
      $cert = New-PortalSelfSigned -Names $hostList
    } catch {
      Write-Host "Self-signed creation failed: $($_.Exception.Message)"
      if ($AllowAnyExistingCert) {
        Write-Host "Retrying with -AllowAnyExistingCert fallback (non-localhost only)..."
        $cert = Find-BestCertificate -Names $hostList -Thumb "" -AllowAny:$true
      }
      if (-not $cert) { throw "Cannot create or find any certificate for HTTPS. $($_.Exception.Message)" }
    }
  }
}

# Reject localhost-only cert when real hostnames are required
if ($cert.Subject -match 'CN=localhost' -and ($hostList | Where-Object { $_ -ne 'localhost' -and $_ -ne 'infra-ics01' }).Count -gt 0) {
  $sans = @()
  if ($cert.DnsNameList) { $sans = @($cert.DnsNameList.Unicode) }
  $covers = $false
  foreach ($h in $hostList) { if ($sans -contains $h) { $covers = $true } }
  if (-not $covers) {
    Write-Host "Rejecting localhost cert; creating proper SAN certificate..."
    $cert = New-PortalSelfSigned -Names $hostList
  }
}

if (-not $cert.HasPrivateKey) {
  throw "Certificate $($cert.Thumbprint) has no private key. Import a PFX with private key."
}

Grant-CertPrivateKeyRead $cert

Write-Host "Using certificate:"
Write-Host "  Subject : $($cert.Subject)"
Write-Host "  Thumb   : $($cert.Thumbprint)"
Write-Host "  Expires : $($cert.NotAfter)"
if ($cert.DnsNameList) {
  Write-Host "  SAN     : $($cert.DnsNameList.Unicode -join ', ')"
}
Write-Host ""

$site = Get-Website -Name $SiteName -ErrorAction Stop
if ([string]$site.State -ne "Started") {
  Start-Website -Name $SiteName
  Write-Host "Started $SiteName"
}

foreach ($h in $hostList) {
  Ensure-HttpsBinding -Site $SiteName -HostName $h -Thumbprint $cert.Thumbprint
}

# Catch-all *:443 for IP / unknown host header
$catchHttps = @(Get-WebBinding -Name $SiteName -Protocol https -ErrorAction SilentlyContinue |
  Where-Object { [string]$_.bindingInformation -match '^\*:443:$' })
if ($catchHttps.Count -eq 0) {
  try {
    New-WebBinding -Name $SiteName -Protocol https -Port 443 -IPAddress "*" -SslFlags 0 -ErrorAction Stop
  } catch {
    Write-Host "Skip catch-all binding create: $($_.Exception.Message)"
  }
}
$null = netsh http delete sslcert ipport="0.0.0.0:443" 2>$null
$thumb = ($cert.Thumbprint -replace '\s', '').ToUpperInvariant()
$addIp = netsh http add sslcert ipport="0.0.0.0:443" certhash=$thumb appid="{4dc3e181-e14b-4a21-b022-59fc669b0914}" certstorename=MY 2>&1 | Out-String
if ($LASTEXITCODE -eq 0) {
  Write-Host "Certificate bound on 0.0.0.0:443"
} else {
  Write-Host "WARN ipport 0.0.0.0:443: $addIp"
}

# Restart HTTP.SYS binding pick-up
try {
  Restart-WebAppPool -Name ([string]$site.applicationPool) -ErrorAction SilentlyContinue
} catch { }

Start-Sleep -Seconds 2
if (Test-LocalPort 443) {
  Write-Host ""
  Write-Host "OK  Port 443 is listening"
} else {
  Write-Host ""
  Write-Host "ERROR Port 443 still not listening."
  Write-Host "Run: Get-WebBinding -Name '$SiteName' ; netsh http show sslcert"
  throw "Port 443 is not listening after HTTPS setup"
}

Write-Host ""
Write-Host "Desktop clients should open:"
foreach ($h in $hostList) {
  Write-Host "  https://$h/login"
  Write-Host "  https://$h/app/services/"
}
Write-Host ""
Write-Host "Self-signed cert: browsers will warn until you install a corporate PFX."
Write-Host "Done."
