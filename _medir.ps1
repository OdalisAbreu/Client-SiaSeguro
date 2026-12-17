Set-Location 'c:\laragon\www\Client-SiaSeguro'
$salida = 'c:\laragon\www\Client-SiaSeguro\_medir.txt'
Remove-Item $salida -ErrorAction SilentlyContinue
$py = @'
import ast, io
src = io.open("controllers/reporte_comisiones_recibo_controller.py", encoding="utf-8").read()
c = {}
for n in ast.parse(src).body:
    if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and n.targets[0].id in ("FROM_BASE", "FROM_REST", "SELECT_COLUMNS", "ORDER_BY"):
        c[n.targets[0].id] = ast.literal_eval(n.value)
def con_fechas(frm, d, h):
    return frm.replace("r.dfechrecibo >= ? AND r.dfechrecibo < ?", "r.dfechrecibo >= '%s' AND r.dfechrecibo < '%s'" % (d, h))
base = c["FROM_BASE"] + c["FROM_REST"]
def bloque(nombre, d, h):
    f = con_fechas(base, d, h)
    s = "SET @t = SYSDATETIME();\n"
    s += "SELECT '%s COUNT=' + CAST(COUNT(*) AS varchar(12)) %s;\n" % (nombre, f)
    s += "SELECT '%s COUNT ms=' + CAST(DATEDIFF(ms, @t, SYSDATETIME()) AS varchar(12));\n" % nombre
    s += "SET @t = SYSDATETIME();\n"
    s += "SELECT '%s COUNT_OVER (una sola ejecucion con paginado 20) ms=' + CAST(DATEDIFF(ms, @t, SYSDATETIME()) AS varchar(12)) FROM (SELECT TOP 1 1 AS x) z WHERE 1=0;\n" % nombre
    return s
out = "SET NOCOUNT ON;\nDECLARE @t DATETIME2 = SYSDATETIME();\n"
out += bloque("mes_nov2026", "2026-11-01", "2026-12-01")
out += bloque("anio_2026", "2026-01-01", "2026-12-01")
# consulta completa del mes sin COUNT: tiempo hasta traer filas (se descartan con SELECT COUNT sobre subconsulta ordenada)
f = con_fechas(base, "2026-11-01", "2026-12-01")
out += "SET @t = SYSDATETIME();\nSELECT 'mes_nov2026 FULL filas=' + CAST(COUNT(*) AS varchar(12)) FROM (SELECT TOP 100000 " + c["SELECT_COLUMNS"].replace("SELECT", "", 1) + " " + f + c["ORDER_BY"] + ") q;\n"
out += "SELECT 'mes_nov2026 FULL ms=' + CAST(DATEDIFF(ms, @t, SYSDATETIME()) AS varchar(12));\n"
out += "SET @t = SYSDATETIME();\nSELECT 'mes_nov2026 FULL+COUNT_OVER filas=' + CAST(COUNT(*) AS varchar(12)) FROM (SELECT TOP 100000 COUNT(*) OVER() AS _total, " + c["SELECT_COLUMNS"].replace("SELECT", "", 1) + " " + f + c["ORDER_BY"] + ") q;\n"
out += "SELECT 'mes_nov2026 FULL+COUNT_OVER ms=' + CAST(DATEDIFF(ms, @t, SYSDATETIME()) AS varchar(12));\n"
io.open("_medir.sql", "w", encoding="utf-8").write(out)
print("ok")
'@
Set-Content -Path _medir_gen.py -Value $py -Encoding UTF8
$g = python _medir_gen.py 2>&1
Remove-Item _medir_gen.py -ErrorAction SilentlyContinue
$o = @("gen=$g")
$o += (sqlcmd -S localhost -d SIAsegCaceres -E -C -h -1 -W -t 600 -i _medir.sql 2>&1)
Remove-Item _medir.sql -ErrorAction SilentlyContinue
$o | Out-File $salida -Encoding UTF8
