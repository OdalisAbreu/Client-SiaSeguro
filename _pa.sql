SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;
DECLARE @SoloVigentes BIT = __SOLO__;

;WITH ej AS (
    SELECT d.ccodpoliza, d.tipo,
           STUFF((SELECT '; ' + x.nom
                  FROM (SELECT DISTINCT RTRIM(e2.cnombres) + ' ' + RTRIM(e2.capellidos) AS nom
                        FROM impolejec p2
                        JOIN imejecut e2 ON e2.ccodejecut = p2.ccodejecut
                        WHERE p2.ccodpoliza = d.ccodpoliza
                          AND RTRIM(p2.ccodtipejec) = d.tipo
                          AND p2.tfechanulo IS NULL) x
                  ORDER BY x.nom
                  FOR XML PATH(''), TYPE).value('.', 'NVARCHAR(MAX)'), 1, 2, '') AS ejecutivos
    FROM (SELECT DISTINCT pe.ccodpoliza, RTRIM(pe.ccodtipejec) AS tipo
          FROM impolejec pe WHERE pe.tfechanulo IS NULL) d
)
SELECT
      RTRIM(pol.cnumpoliza)                                   AS poliza
    , RTRIM(a.cdescripcion)                                   AS area
    , cli.inumclient                                          AS no_cliente
    , RTRIM(tc.tipo)                                          AS tipo_cliente
    , RTRIM(suc.cdescripcion)                                 AS sucursal
    , RTRIM(fr.cdescripcion)                                  AS frecuencia
    , pol.yprimaneta                                          AS prima_neta
    , MAX(CASE WHEN ej.tipo = '003'      THEN ej.ejecutivos END) AS gestor
    , MAX(CASE WHEN ej.tipo = '001'      THEN ej.ejecutivos END) AS g_rp
    , MAX(CASE WHEN ej.tipo = '00000005' THEN ej.ejecutivos END) AS g_rg
    , MAX(CASE WHEN ej.tipo = '00000009' THEN ej.ejecutivos END) AS g_ri
    , MAX(CASE WHEN ej.tipo = '002'      THEN ej.ejecutivos END) AS a_cc
    , MAX(CASE WHEN ej.tipo = '006'      THEN ej.ejecutivos END) AS a_rp
    , MAX(CASE WHEN ej.tipo = '00000001' THEN ej.ejecutivos END) AS a_rg
    , MAX(CASE WHEN ej.tipo = '00000003' THEN ej.ejecutivos END) AS a_ri
    , MAX(CASE WHEN ej.tipo = '00000017' THEN ej.ejecutivos END) AS a_ren
    , MAX(CASE WHEN ej.tipo = '00000018' THEN ej.ejecutivos END) AS a_emi
    , MAX(CASE WHEN ej.tipo = '00000019' THEN ej.ejecutivos END) AS a_mov
    , MAX(CASE WHEN ej.tipo = '004'      THEN ej.ejecutivos END) AS r_rp
    , MAX(CASE WHEN ej.tipo = '00000002' THEN ej.ejecutivos END) AS r_rg
    , MAX(CASE WHEN ej.tipo = '00000004' THEN ej.ejecutivos END) AS r_int
    , MAX(CASE WHEN ej.tipo = '00000020' THEN ej.ejecutivos END) AS dueno
INTO #r
FROM impoliza pol
JOIN imclient cli           ON cli.ccodclien = pol.ccodclien
JOIN imciaseg cia           ON cia.ccodciaseg = pol.ccodciaseg
JOIN imsubram sr            ON sr.ccodsubram = pol.ccodsubram
LEFT JOIN imareram ar       ON ar.ccodsubram = pol.ccodsubram
LEFT JOIN imarea a          ON a.ccodarea = ar.ccodarea
LEFT JOIN imclientdet cd    ON cd.ccodclien = cli.ccodclien COLLATE DATABASE_DEFAULT
LEFT JOIN imtipclient tc    ON tc.imtipclientid = cd.imtipclientid
LEFT JOIN imsucursal suc    ON suc.ccodsucursal = cd.ccodsucursal COLLATE DATABASE_DEFAULT
LEFT JOIN imfrefac fr       ON fr.ccodfrefac = pol.ccodfrefac
LEFT JOIN ej                ON ej.ccodpoliza = pol.ccodpoliza
WHERE pol.lversionactual = 1
  AND pol.ccodpolsta = '00000001'
  AND (@SoloVigentes = 0 OR pol.dfinvigenc >= CAST(GETDATE() AS DATE))
GROUP BY pol.ccodpoliza, pol.cnumpoliza, a.cdescripcion, sr.cdescripcion, cia.csiglas, pol.dinivigenc, pol.dfinvigenc,
         cli.inumclient, cli.icompania, cli.cnomcliente, cli.capellidos, tc.tipo, suc.cdescripcion, fr.cdescripcion,
         pol.cmoneda, pol.yprimaneta, pol.yprimabruta;

SELECT CAST(COUNT(*) AS varchar(12)) + '|' + CAST(COUNT(DISTINCT poliza) AS varchar(12)) + '|' + CAST(COUNT(area) AS varchar(12)) + '|' +
       CAST(COUNT(tipo_cliente) AS varchar(12)) + '|' + CAST(COUNT(sucursal) AS varchar(12)) + '|' + CAST(COUNT(frecuencia) AS varchar(12)) + '|' +
       CAST(COUNT(gestor) AS varchar(12)) + '|' + CAST(COUNT(g_rp) AS varchar(12)) + '|' + CAST(COUNT(g_rg) AS varchar(12)) + '|' +
       CAST(COUNT(g_ri) AS varchar(12)) + '|' + CAST(COUNT(a_cc) AS varchar(12)) + '|' + CAST(COUNT(a_rp) AS varchar(12)) + '|' +
       CAST(COUNT(a_rg) AS varchar(12)) + '|' + CAST(COUNT(a_ri) AS varchar(12)) + '|' + CAST(COUNT(a_ren) AS varchar(12)) + '|' +
       CAST(COUNT(a_emi) AS varchar(12)) + '|' + CAST(COUNT(a_mov) AS varchar(12)) + '|' + CAST(COUNT(r_rp) AS varchar(12)) + '|' +
       CAST(COUNT(r_rg) AS varchar(12)) + '|' + CAST(COUNT(r_int) AS varchar(12)) + '|' + CAST(COUNT(dueno) AS varchar(12)) + '|' +
       CAST(SUM(CASE WHEN gestor LIKE '%;%' OR a_cc LIKE '%;%' OR g_rg LIKE '%;%' THEN 1 ELSE 0 END) AS varchar(12))
FROM #r;
