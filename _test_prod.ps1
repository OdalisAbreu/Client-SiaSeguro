Set-Location 'c:\laragon\www\Client-SiaSeguro'
$salida = 'c:\laragon\www\Client-SiaSeguro\_test_prod.txt'
Remove-Item $salida -ErrorAction SilentlyContinue
$o = @()
$puerto = 5057
$pw = ((Get-Content .env | Where-Object { $_ -like 'ADMIN_PASSWORD=*' }) -replace '^ADMIN_PASSWORD=', '')
$h = @{ Authorization = 'Basic ' + [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("admin:$pw")) }
$o += 'compile: exit=' + (& { python -m py_compile controllers\reporte_produccion_controller.py models\reporte_produccion.py; $LASTEXITCODE })

$p = Start-Process -FilePath python -ArgumentList '-m', 'uvicorn', 'main:app', '--port', "$puerto" -WorkingDirectory (Get-Location) -PassThru -WindowStyle Hidden
Start-Sleep -Seconds 8
try {
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $x = Invoke-RestMethod -Uri "http://localhost:$puerto/api/reportes/produccion?fecha_desde=2026-10-01&fecha_hasta=2026-10-05&moneda=RD&limit=300" -Headers $h -TimeoutSec 170
    $o += "API total=$($x.total) filas=$($x.data.Count) seg=$([int]$sw.Elapsed.TotalSeconds)"
    $o += "claves nuevas presentes: " + ((@('fecha_documento', 'inicio_vigencia_fact', 'fin_vigencia_fact') | ForEach-Object { "$_=" + ($x.data[0].PSObject.Properties.Name -contains $_) }) -join ' ')
    $o += "tipos: " + (($x.data | Group-Object tipo_documento | ForEach-Object { "$($_.Name)=$($_.Count)" }) -join '; ')
    $o += "sin fecha_documento=$(($x.data | Where-Object { -not $_.fecha_documento }).Count) sin inicio_fact=$(($x.data | Where-Object { -not $_.inicio_vigencia_fact }).Count) sin fin_fact=$(($x.data | Where-Object { -not $_.fin_vigencia_fact }).Count)"

    # En facturas, inicio_vigencia_fact debe ser igual a inicio_vigencia
    $fact = @($x.data | Where-Object { $_.tipo_documento -eq 'FACTURA' })
    $o += "FACTURA: inicio_vigencia_fact = inicio_vigencia en " + (@($fact | Where-Object { $_.inicio_vigencia_fact -eq $_.inicio_vigencia }).Count) + " de " + $fact.Count

    # Comparar 4 facturas y 2 notas con imfact en SQL
    $muestra = @($fact | Select-Object -First 4) + @($x.data | Where-Object { $_.tipo_documento -ne 'FACTURA' } | Select-Object -First 2)
    foreach ($m in $muestra) {
        $num = ([string]$m.factura).Replace("'", "''")
        if ($m.tipo_documento -eq 'FACTURA') {
            $sql = "SET NOCOUNT ON; SELECT TOP 1 CONVERT(varchar(19), f.dfechfact, 126) + ' | ' + CONVERT(varchar(19), f.dinivigen, 126) + ' | ' + ISNULL(CONVERT(varchar(19), f.dfinvigen, 126), 'NULL') FROM dbo.imfact f WHERE LTRIM(RTRIM(f.cnumfact)) = '$num' AND f.dinivigen >= '2026-10-01' AND f.dinivigen < '2026-10-06'"
        } else {
            $sql = "SET NOCOUNT ON; SELECT TOP 1 CONVERT(varchar(19), MAX(f.dfechfact), 126) + ' | ' + CONVERT(varchar(19), MAX(f.dinivigen), 126) + ' | ' + ISNULL(CONVERT(varchar(19), MAX(f.dfinvigen), 126), 'NULL') FROM dbo.imrecibo r JOIN dbo.imrecpol rp ON rp.ccodrecibo = r.ccodrecibo JOIN dbo.imfact f ON f.ccodfact = rp.ccodfact WHERE LTRIM(RTRIM(r.cnumrecprov)) = '$num' AND r.ccodrectipo IN ('00000003','00000005') AND r.lanulado = 0 GROUP BY r.ccodrecibo, rp.ccodfact"
        }
        $o += "$($m.tipo_documento) $($m.factura) -> API: $($m.fecha_documento) | $($m.inicio_vigencia_fact) | $($m.fin_vigencia_fact)"
        $o += "$($m.tipo_documento) $($m.factura) -> SQL: " + ((sqlcmd -S localhost -d SIAsegCaceres -E -C -h -1 -W -Q $sql) -join ' ')
    }
} catch {
    $o += 'API ERR ' + $_.Exception.Message
}
$ids = @($p.Id) + @(Get-NetTCPConnection -State Listen -LocalPort $puerto -ErrorAction SilentlyContinue | ForEach-Object { $_.OwningProcess })
$ids | Sort-Object -Unique | ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }
$o | Out-File $salida -Encoding UTF8
