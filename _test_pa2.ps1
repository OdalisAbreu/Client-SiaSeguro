Set-Location 'c:\laragon\www\Client-SiaSeguro'
$salida = 'c:\laragon\www\Client-SiaSeguro\_test_pa2.txt'
Remove-Item $salida -ErrorAction SilentlyContinue
$o = @()
$puerto = 5056
$pw = ((Get-Content .env | Where-Object { $_ -like 'ADMIN_PASSWORD=*' }) -replace '^ADMIN_PASSWORD=', '')
$h = @{ Authorization = 'Basic ' + [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("admin:$pw")) }

$o += 'compile: ' + (python -m py_compile controllers\poliza_activa_controller.py models\poliza_activa.py 2>&1) + " exit=$LASTEXITCODE"

# SQL directo: total de polizas activas (mismos joins que filtran filas) con y sin solo vigentes
$q = "SET NOCOUNT ON; " +
     "SELECT 'sql_total=' + CAST(COUNT(*) AS varchar(12)) FROM impoliza pol JOIN imclient cli ON cli.ccodclien = pol.ccodclien JOIN imciaseg cia ON cia.ccodciaseg = pol.ccodciaseg JOIN imsubram sr ON sr.ccodsubram = pol.ccodsubram WHERE pol.lversionactual = 1 AND pol.ccodpolsta = '00000001'; " +
     "SELECT 'sql_total_vigentes=' + CAST(COUNT(*) AS varchar(12)) FROM impoliza pol JOIN imclient cli ON cli.ccodclien = pol.ccodclien JOIN imciaseg cia ON cia.ccodciaseg = pol.ccodciaseg JOIN imsubram sr ON sr.ccodsubram = pol.ccodsubram WHERE pol.lversionactual = 1 AND pol.ccodpolsta = '00000001' AND pol.dfinvigenc >= CAST(GETDATE() AS DATE);"
$o += (sqlcmd -S localhost -d SIAsegCaceres -E -C -h -1 -W -Q $q)

$p = Start-Process -FilePath python -ArgumentList '-m', 'uvicorn', 'main:app', '--port', "$puerto" -WorkingDirectory (Get-Location) -PassThru -WindowStyle Hidden
Start-Sleep -Seconds 8
try {
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $x = Invoke-RestMethod -Uri "http://localhost:$puerto/polizas/activas?page=1&page_size=100" -Headers $h -TimeoutSec 170
    $o += "API pagina1: total=$($x.total) paginas=$($x.total_pages) filas=$($x.data.Count) seg=$([int]$sw.Elapsed.TotalSeconds)"
    $o += "claves=" + (($x.data[0].PSObject.Properties.Name) -join ',')
    $o += "con_gestor=$(($x.data | Where-Object { $_.gestor }).Count) con_g_rp=$(($x.data | Where-Object { $_.gestor_cuentas_rp }).Count) con_g_rg=$(($x.data | Where-Object { $_.gestor_cuentas_rg }).Count) con_g_ri=$(($x.data | Where-Object { $_.gestor_cuentas_ri }).Count) con_varios=$(($x.data | Where-Object { ($_.gestor -like '*;*') -or ($_.gestor_cuentas_rp -like '*;*') -or ($_.gestor_cuentas_rg -like '*;*') -or ($_.gestor_cuentas_ri -like '*;*') }).Count)"
    $o += "ejemplo=" + ($x.data[0] | ConvertTo-Json -Compress)
    $v = Invoke-RestMethod -Uri "http://localhost:$puerto/polizas/activas?solo_vigentes=true&page=1&page_size=1" -Headers $h -TimeoutSec 170
    $o += "API solo_vigentes total=$($v.total)"

    # Comparar ejecutivos de 3 polizas de la pagina con la logica FOR XML de la query original
    $muestra = @($x.data | Where-Object { $_.gestor -or $_.gestor_cuentas_rp -or $_.gestor_cuentas_rg -or $_.gestor_cuentas_ri } | Select-Object -First 3)
    foreach ($m in $muestra) {
        $num = $m.poliza.Replace("'", "''")
        $sql = "SET NOCOUNT ON; SET QUOTED_IDENTIFIER ON; SELECT d.tipo + '=' + ISNULL(STUFF((SELECT '; ' + x.nom FROM (SELECT DISTINCT RTRIM(e2.cnombres) + ' ' + RTRIM(e2.capellidos) AS nom FROM impolejec p2 JOIN imejecut e2 ON e2.ccodejecut = p2.ccodejecut WHERE p2.ccodpoliza = d.ccodpoliza AND RTRIM(p2.ccodtipejec) = d.tipo AND p2.tfechanulo IS NULL) x ORDER BY x.nom FOR XML PATH(''), TYPE).value('.', 'NVARCHAR(MAX)'), 1, 2, ''), '') FROM (SELECT DISTINCT pe.ccodpoliza, RTRIM(pe.ccodtipejec) AS tipo FROM impolejec pe JOIN impoliza pl ON pl.ccodpoliza = pe.ccodpoliza WHERE pe.tfechanulo IS NULL AND pl.lversionactual = 1 AND RTRIM(pl.cnumpoliza) = '$num' AND RTRIM(pe.ccodtipejec) IN ('003','001','00000005','00000009')) d"
        $o += "poliza $($m.poliza) -> API: gestor=[$($m.gestor)] rp=[$($m.gestor_cuentas_rp)] rg=[$($m.gestor_cuentas_rg)] ri=[$($m.gestor_cuentas_ri)]"
        $o += "poliza $($m.poliza) -> SQL: " + ((sqlcmd -S localhost -d SIAsegCaceres -E -C -h -1 -W -Q $sql) -join ' || ')
    }
} catch {
    $o += 'API ERR ' + $_.Exception.Message
}
$ids = @($p.Id) + @(Get-NetTCPConnection -State Listen -LocalPort $puerto -ErrorAction SilentlyContinue | ForEach-Object { $_.OwningProcess })
$ids | Sort-Object -Unique | ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }
$o | Out-File $salida -Encoding UTF8
