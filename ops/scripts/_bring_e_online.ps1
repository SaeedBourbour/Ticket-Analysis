$ErrorActionPreference = "Stop"
$log = "H:\WF_Project_Phaze01\WF_Final\ServiceManager\ops\logs\bring_e_online.log"
function W($m){ Add-Content $log ("{0} {1}" -f (Get-Date -Format o), $m) }
try {
  Set-Disk -Number 0 -IsOffline $false
  W "disk0 online"
  $dl = (Get-Partition -DiskNumber 0 -PartitionNumber 3).DriveLetter
  if (-not $dl -or [int][char]$dl -eq 0) {
    Set-Partition -DiskNumber 0 -PartitionNumber 3 -NewDriveLetter E
    W "assigned E"
  } else {
    W "already letter=$dl"
  }
  W ("exists New folder={0}" -f (Test-Path -LiteralPath "E:\Dashboards\New folder"))
  if (Test-Path -LiteralPath "E:\Dashboards\New folder") {
    Get-ChildItem -LiteralPath "E:\Dashboards\New folder" | ForEach-Object { W ("FILE {0} {1}" -f $_.Name, $_.Length) }
  } else {
    Get-ChildItem "E:\" -ErrorAction SilentlyContinue | Select-Object -First 30 | ForEach-Object { W ("ROOT {0}" -f $_.Name) }
    Get-ChildItem "E:\Dashboards" -ErrorAction SilentlyContinue | ForEach-Object { W ("DASH {0}" -f $_.Name) }
  }
} catch {
  W ("ERR {0}" -f $_.Exception.Message)
}
