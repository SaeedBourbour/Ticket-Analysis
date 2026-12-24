# Optional: redirect http://localhost/ and http://127.0.0.1/ -> Landing :3001
# Needs Admin if Windows blocks bind on port 80.
#
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\local_port80_to_landing.ps1

$ErrorActionPreference = "Stop"
$target = "http://127.0.0.1:3001"

Write-Host "Redirecting :80 -> $target (Ctrl+C to stop)" -ForegroundColor Cyan

$listener = [System.Net.HttpListener]::new()
$listener.Prefixes.Add("http://127.0.0.1:80/")
$listener.Prefixes.Add("http://localhost:80/")
try {
    $listener.Start()
} catch {
    Write-Host "Cannot bind port 80: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Run this script as Administrator, OR open Landing directly:" -ForegroundColor Yellow
    Write-Host "  $target/login" -ForegroundColor Yellow
    throw
}

while ($listener.IsListening) {
    $ctx = $listener.GetContext()
    $path = $ctx.Request.RawUrl
    if ([string]::IsNullOrWhiteSpace($path)) { $path = "/" }
    $loc = "$target$path"
    $ctx.Response.StatusCode = 302
    $ctx.Response.Headers.Add("Location", $loc)
    $ctx.Response.Close()
    Write-Host "302 $path -> $loc"
}
