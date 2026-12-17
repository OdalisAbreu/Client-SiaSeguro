Set-Location 'c:\laragon\www\Client-SiaSeguro'
$salida = 'c:\laragon\www\Client-SiaSeguro\_test_pa.txt'
Remove-Item $salida -ErrorAction SilentlyContinue
$o = @()
$puerto = 5055
$pw = ((Get-Content .env | Where-Object { $_ -like 'ADMIN_PASSWORD=*' }) -replace '^ADMIN_PASSWORD=', '')
$h = @{ Authorization = 'Basic ' + [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("admin:$pw")) }
$plantilla = Get-Content _pa.sql -Raw
$cols = 'filas|distintas|area|tipo_cliente|sucursal|frecuencia|gestor|g_rp|g_rg|g_ri|a_cc|a_rp|a_rg|a_ri|a_ren|a_emi|a_mov|r_rp|r_rg|r_int|dueno|con_varios'
$o += "columnas: $cols"

$p = Start-Process -FilePath python -ArgumentList '-m', 'uvicorn', 'main:app', '--port', "$puerto" -WorkingDirectory (Get-Location) -PassThru -WindowStyle Hidden
Start-Sleep -Seconds 8

foreach ($solo in 0, 1) {
    Set-Content -Path _pa_run.sql -Value $plantilla.Replace('__SOLO__', "$solo") -Encoding ASCII
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $r = sqlcmd -S localhost -d SIAsegCaceres -E -C -h -1 -W -i _pa_run.sql
    $o += "SQL solo_vigentes=$solo : " + (($r | Where-Object { $_ -match '\|' } | Select-Object -First 1)) + " seg=$([int]$sw.Elapsed.TotalSeconds)"

    $flag = if ($solo -eq 1) { 'true' } else { 'false' }
    $campos = 'area', 'tipo_cliente', 'sucursal', 'frecuencia_facturacion', 'gestor', 'gestor_cuentas_rp', 'gestor_cuentas_rg', 'gestor_cuentas_ri', 'analista_cobros_comisiones', 'analista_riesgos_personas', 'analista_riesgos_generales', 'analista_riesgos_internacionales', 'analista_rg_renovacion', 'analista_rg_emision', 'analista_rg_movimientos', 'asesor_reclamaciones_rp', 'asesor_reclamaciones_rg', 'asesor_reclamaciones_int', 'dueno_cliente'
    $cuenta = @{}
    foreach ($c in $campos) { $cuenta[$c] = 0 }
    $filas = 0; $vistas = @{}; $conVarios = 0; $paginas = 0; $primera = $null
    try {
        $sw.Restart()
        $pag = 1
        do {
            $x = Invoke-RestMethod -Uri "http://localhost:$puerto/polizas/activas?solo_vigentes=$flag&page=$pag&page_size=100" -Headers $h -TimeoutSec 170
            $paginas++
            foreach ($d in $x.data) {
                $filas++
                $vistas[$d.poliza] = 1
                foreach ($c in $campos) { if ($d.$c) { $cuenta[$c]++ } }
                if (($d.gestor -like '*;*') -or ($d.analista_cobros_comisiones -like '*;*') -or ($d.gestor_cuentas_rg -like '*;*')) { $conVarios++ }
                if (-not $primera) { $primera = $d }
            }
            $pag++
        } while ($pag -le $x.total_pages)
        $o += "API solo_vigentes=$flag : total=$($x.total) paginas=$paginas seg=$([int]$sw.Elapsed.TotalSeconds)"
        $o += "API cuentas: " + (@($filas, $vistas.Count) + @($campos | ForEach-Object { $cuenta[$_] }) + @($conVarios) -join '|') + "   (orden API: filas|distintas|" + ($campos -join '|') + "|con_varios)"
        if ($solo -eq 0) { $o += "ejemplo: " + ($primera | ConvertTo-Json -Compress) }
    } catch {
        $o += 'API ERR ' + $_.Exception.Message
    }
}
$ids = @($p.Id) + @(Get-NetTCPConnection -State Listen -LocalPort $puerto -ErrorAction SilentlyContinue | ForEach-Object { $_.OwningProcess })
$ids | Sort-Object -Unique | ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }
Remove-Item _pa_run.sql -ErrorAction SilentlyContinue
$o | Out-File $salida -Encoding UTF8
