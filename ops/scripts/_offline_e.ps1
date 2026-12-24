Remove-PartitionAccessPath -DiskNumber 0 -PartitionNumber 3 -AccessPath "E:\" -ErrorAction SilentlyContinue
Set-Partition -DiskNumber 0 -PartitionNumber 3 -NoDefaultDriveLetter $true -ErrorAction SilentlyContinue
Set-Disk -Number 0 -IsOffline $true
"offline_ok"
