$ErrorActionPreference = 'Continue'
Set-Location 'c:\laragon\www\Client-SiaSeguro'
$salida = 'c:\laragon\www\Client-SiaSeguro\_test_com_result.txt'
Remove-Item $salida -ErrorAction SilentlyContinue
$o = @()
$puerto = 5052
$pw = ((Get-Content .env | Where-Object { $_ -like 'ADMIN_PASSWORD=*' }) -replace '^ADMIN_PASSWORD=', '')
$h = @{ Authorization = 'Basic ' + [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("admin:$pw")) }
$b = "http://localhost:$puerto/api/reportes/recibos-comisiones?fecha_desde=2026-11-01&fecha_hasta=2026-11-30"

$p = Start-Process -FilePath python -ArgumentList '-m', 'uvicorn', 'main:app', '--port', "$puerto" -WorkingDirectory (Get-Location) -PassThru -WindowStyle Hidden
Start-Sleep -Seconds 8
try {
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $c = Invoke-RestMethod -Uri $b -Headers $h -TimeoutSec 170
    $n = @($c.data)
    $o += "mes: total=$($c.total) recibos=$($n.Count) con_facturas=$(($n | Where-Object { $_.facturas.Count -gt 0 }).Count) facturas=$((($n | ForEach-Object { $_.facturas.Count }) | Measure-Object -Sum).Sum) seg=$([int]$sw.Elapsed.TotalSeconds)"
    $x = @($n | Where-Object { $_.no_recibo -eq 10731 })
    $o += "10731 liquidado: facturas=$($x.facturas.Count)"
    $sw.Restart()
    $t = Invoke-RestMethod -Uri "$b&solo_liquidado_en_periodo=false" -Headers $h -TimeoutSec 170
    $y = @($t.data | Where-Object { $_.no_recibo -eq 10731 })
    $o += "todas_las_lineas: facturas_total=$((($t.data | ForEach-Object { $_.facturas.Count }) | Measure-Object -Sum).Sum) 10731=$($y.facturas.Count) seg=$([int]$sw.Elapsed.TotalSeconds)"
    $sw.Restart()
    $g = Invoke-RestMethod -Uri "$b&limit=3&offset=2" -Headers $h -TimeoutSec 100
    $o += "paginado: total=$($g.total) recibos=$($g.data.Count) nos=" + (($g.data | ForEach-Object { "$($_.no_recibo)=$($_.facturas.Count)" }) -join ',') + " completo=" + (($n[2..4] | ForEach-Object { "$($_.no_recibo)=$($_.facturas.Count)" }) -join ',') + " seg=$([int]$sw.Elapsed.TotalSeconds)"
    $con = $n | Where-Object { $_.facturas.Count -gt 0 } | Select-Object -First 1
    $o += "ejemplo recibo=" + ($con | Select-Object no_recibo, aseguradora, estado | ConvertTo-Json -Compress)
    $o += "ejemplo factura=" + ($con.facturas | Select-Object -First 1 | ConvertTo-Json -Compress)
} catch {
    $o += 'ERR ' + $_.Exception.Message
}
$ids = @($p.Id) + @(Get-NetTCPConnection -State Listen -LocalPort $puerto -ErrorAction SilentlyContinue | ForEach-Object { $_.OwningProcess })
$ids | Sort-Object -Unique | ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }
$o | Out-File $salida -Encoding UTF8
Write-Output ($o -join "`n")
