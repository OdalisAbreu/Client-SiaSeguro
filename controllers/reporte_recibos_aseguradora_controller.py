"""
Reporte "Recibos por aseguradora" (replica "Recibos por aseguradora.xlsx").

Grano: una fila por recibo (dbo.imrecibo). Tipos incluidos:
- '00000001' Recibo Cliente
- '00000002' Recibo Aseguradora
(el reporte de referencia no trae notas de crédito ni de débito).

Reglas heredadas del query original:
- Cliente: personas (imtipclient.tipo LIKE 'PERSONAL%') = nombre + apellidos;
  empresas = solo cnomcliente. imclient.lcompania no sirve (viene 0 en todos).
- No. Rec. Aseguradora: en Recibo Aseguradora es imrecibo.cnumrecprov; en Recibo
  Cliente son los imrecpol.cnumreccia aplicados al recibo, y si trae varios el
  recibo sale en una fila por número. Sin ninguno, una fila con NULL.
- Area: tomada de las pólizas a las que aplica el recibo (imrecpol). Si un recibo
  toca más de un área se toma la primera por orden alfabético.
- Los recibos anulados (lanulado) se excluyen salvo incluir_anulados=true.

Además expone /recibos-aseguradora/facturas: las facturas aplicadas a los recibos
(imrecpol). Su grano es una fila por aplicación (recibo x factura x movimiento), o
una fila por factura con el neto si consolidar=true (ver ese endpoint).
"""
from fastapi import APIRouter, Query, Depends, HTTPException
from typing import Optional
from datetime import date, timedelta
import logging
import traceback
from models.reporte_recibos_aseguradora import (
    ReporteRecibosAseguradoraRow,
    ReporteRecibosAseguradoraFiltros,
    ReporteRecibosAseguradoraResponse,
    ReciboFacturaRow,
    ReciboFacturaFiltros,
    ReciboFacturaResponse,
    ReciboFacturaItem,
    ReciboConFacturaRow,
    ReciboConFacturaFiltros,
    ReciboConFacturaResponse,
)
from auth import verify_credentials
from database import get_db_connection

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/reportes", tags=["Reportes"])

ENDPOINT = "/api/reportes/recibos-aseguradora"
QUERY_TIMEOUT_SECONDS = 120

RECTIPO_RECIBO_CLIENTE = "00000001"
RECTIPO_RECIBO_ASEGURADORA = "00000002"

SELECT_COLUMNS = """
SELECT
    cli.inumclient                                   AS cod_cliente,
    RTRIM(cli.cnomcliente)
      + CASE WHEN tc.tipo LIKE 'PERSONAL%' AND RTRIM(ISNULL(cli.capellidos, '')) <> ''
             THEN ' ' + RTRIM(cli.capellidos) ELSE '' END AS cliente,
    CAST(r.dfechrecibo AS DATE)                      AS fecha_recibo,
    NULLIF(r.inumrecibo, 0)                          AS no_recibo_interno,
    CASE WHEN r.ccodrectipo = '00000002' THEN NULLIF(RTRIM(r.cnumrecprov), '')
         ELSE rc.cnumreccia END                      AS no_recibo_aseguradora,
    RTRIM(tr.cdescripcion)                           AS concepto,
    RTRIM(fp.cdescripcion)                           AS forma_pago,
    NULLIF(RTRIM(r.cnumpago), '')                    AS no_pago,
    RTRIM(b.cdescripcion)                            AS banco,
    RTRIM(r.cmoneda)                                 AS moneda,
    r.ymonto                                         AS monto,
    RTRIM(rt.cdescripcion)                           AS tipo_recibo,
    RTRIM(aseg.cnombre)                              AS aseguradora,
    ar.area                                          AS area
"""

# FROM sin el cálculo del área: es un TOP 1 que no cambia el número de filas,
# así que el conteo no lo necesita.
FROM_BASE = """
FROM dbo.imrecibo r
JOIN dbo.imclient  cli  ON cli.ccodclien   = r.ccodclien
JOIN dbo.imciaseg  aseg ON aseg.ccodciaseg = r.ccodciaseg
JOIN dbo.imrectipo rt   ON rt.ccodrectipo  = r.ccodrectipo
LEFT JOIN dbo.imclientdet cdet ON cdet.ccodclien = cli.ccodclien
LEFT JOIN dbo.imtipclient tc   ON tc.imtipclientid = cdet.imtipclientid
LEFT JOIN dbo.imtiprec  tr ON tr.ccodtiprec  = r.ccodtiprec
LEFT JOIN dbo.imfrmpag  fp ON fp.ccodfrmpag  = r.ccodfrmpag
LEFT JOIN dbo.imbancos  b  ON b.ccodbanco    = r.ccodbanco
OUTER APPLY (
    SELECT DISTINCT RTRIM(rp2.cnumreccia) AS cnumreccia
    FROM dbo.imrecpol rp2
    WHERE rp2.ccodrecibo = r.ccodrecibo
      AND r.ccodrectipo = '00000001'             -- solo Recibo Cliente
      AND RTRIM(rp2.cnumreccia) <> ''
) rc
"""

AREA_APPLY = """
OUTER APPLY (
    SELECT TOP 1 RTRIM(a.cdescripcion) AS area
    FROM dbo.imrecpol rp
    JOIN dbo.imfact   f   ON f.ccodfact    = rp.ccodfact
    JOIN dbo.impoliza pol ON pol.ccodpoliza = f.ccodpoliza
    JOIN dbo.imareram arm ON arm.ccodsubram = pol.ccodsubram
    JOIN dbo.imarea   a   ON a.ccodarea     = arm.ccodarea
    WHERE rp.ccodrecibo = r.ccodrecibo
    ORDER BY a.cdescripcion
) ar
"""

# El último criterio de orden desempata para que la paginación sea estable.
ORDER_BY = " ORDER BY cli.inumclient, r.dfechrecibo, r.inumrecibo, r.ccodrecibo, rc.cnumreccia"

EJEMPLO_RESPUESTA = {
    "total": 1,
    "filtros": {
        "fecha_desde": "2026-11-24", "fecha_hasta": "2026-12-08", "aseguradora": "HUMANO",
        "incluir_anulados": False, "limit": None, "offset": 0,
    },
    "data": [{
        "cod_cliente": 260, "cliente": "NOMBRE APELLIDO", "fecha_recibo": "2026-11-25",
        "no_recibo_interno": 43210, "no_recibo_aseguradora": "000000",
        "concepto": "Saldo", "forma_pago": "Transferencia", "no_pago": "123456",
        "banco": "BANCO", "moneda": "RD", "monto": "25000.0000",
        "tipo_recibo": "Recibo Cliente", "aseguradora": "ASEGURADORA", "area": "Personas",
    }],
}


def _escapar_like(texto: str) -> str:
    """Escapa los comodines de LIKE para que el filtro sea una coincidencia parcial literal."""
    for caracter in ("\\", "%", "_", "["):
        texto = texto.replace(caracter, "\\" + caracter)
    return texto


@router.get(
    "/recibos-aseguradora",
    response_model=ReporteRecibosAseguradoraResponse,
    summary="Recibos por aseguradora (recibos de cliente y de aseguradora por fecha de recibo)",
    responses={
        200: {"content": {"application/json": {"example": EJEMPLO_RESPUESTA}}},
        400: {"description": "fecha_desde es mayor que fecha_hasta"},
        500: {"description": "Error al generar el reporte (detalle solo en el log del servidor)"},
    },
)
def get_reporte_recibos_aseguradora(
    fecha_desde: date = Query(..., description="Fecha del recibo desde, formato YYYY-MM-DD"),
    fecha_hasta: date = Query(..., description="Fecha del recibo hasta, inclusive, formato YYYY-MM-DD"),
    aseguradora: Optional[str] = Query(
        None,
        description="Filtro parcial por nombre de la aseguradora (cnombre), sin distinguir mayúsculas. "
                    "Omitido = todas"
    ),
    incluir_anulados: bool = Query(False, description="true = incluir recibos anulados (por defecto se excluyen)"),
    limit: Optional[int] = Query(
        None, ge=1, description="Máximo de filas a devolver. Omitido = todas"
    ),
    offset: int = Query(0, ge=0, description="Filas a saltar (usar junto con limit)"),
    username: str = Depends(verify_credentials),
):
    """
    Recibos por aseguradora: **una fila por recibo** (`imrecibo`) de tipo Recibo
    Cliente o Recibo Aseguradora con fecha de recibo entre `fecha_desde` y
    `fecha_hasta` (ambas inclusive), opcionalmente de una sola `aseguradora`.

    Un Recibo Cliente que tiene aplicados varios números de recibo de la
    aseguradora sale en una fila por cada número.

    Orden: código de cliente, fecha del recibo, número interno.
    """
    if fecha_desde > fecha_hasta:
        raise HTTPException(
            status_code=400,
            detail="fecha_desde no puede ser mayor que fecha_hasta.",
        )

    aseguradora = aseguradora.strip() if aseguradora else None
    aseguradora = aseguradora or None
    filtros = ReporteRecibosAseguradoraFiltros(
        fecha_desde=fecha_desde, fecha_hasta=fecha_hasta, aseguradora=aseguradora,
        incluir_anulados=incluir_anulados, limit=limit, offset=offset,
    )

    # dfechrecibo trae hora: se compara contra el día siguiente a fecha_hasta (exclusivo)
    hasta_exclusivo = fecha_hasta + timedelta(days=1)
    condiciones = [
        "r.ccodrectipo IN ('%s', '%s')" % (RECTIPO_RECIBO_CLIENTE, RECTIPO_RECIBO_ASEGURADORA),
        "r.dfechrecibo >= ?",
        "r.dfechrecibo < ?",
    ]
    params = [fecha_desde, hasta_exclusivo]
    if not incluir_anulados:
        condiciones.append("r.lanulado = 0")
    if aseguradora:
        # imciaseg puede usar collation CS; se compara con la collation CI de la base
        condiciones.append(
            "aseg.cnombre COLLATE DATABASE_DEFAULT LIKE ? COLLATE DATABASE_DEFAULT ESCAPE '\\'"
        )
        params.append(f"%{_escapar_like(aseguradora)}%")
    where = " WHERE " + " AND ".join(condiciones)

    conn = None
    try:
        conn = get_db_connection()
        conn.timeout = QUERY_TIMEOUT_SECONDS
        cursor = conn.cursor()

        cursor.execute(f"SELECT COUNT(*) {FROM_BASE}{where}", params)
        total = cursor.fetchone()[0]

        query = f"{SELECT_COLUMNS}{FROM_BASE}{AREA_APPLY}{where}{ORDER_BY}"
        query_params = list(params)
        if limit is not None or offset:
            query += " OFFSET ? ROWS"
            query_params.append(offset)
            if limit is not None:
                query += " FETCH NEXT ? ROWS ONLY"
                query_params.append(limit)

        cursor.execute(query, query_params)
        columns = [c[0] for c in cursor.description]
        data = []
        for row in cursor.fetchall():
            fila = {}
            for col, value in zip(columns, row):
                if isinstance(value, str):
                    value = value.strip()
                fila[col] = value
            data.append(ReporteRecibosAseguradoraRow(**fila))

        return ReporteRecibosAseguradoraResponse(total=total, filtros=filtros, data=data)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Error generando reporte en endpoint {ENDPOINT}",
            exc_info=True,
            extra={
                "endpoint": ENDPOINT,
                "error_type": type(e).__name__,
                "error_message": str(e),
                "query_params": filtros.model_dump(mode="json"),
                "traceback": traceback.format_exc(),
            },
        )
        # No se exponen detalles de la base de datos al cliente
        raise HTTPException(status_code=500, detail="Error al generar el reporte de recibos por aseguradora.")
    finally:
        if conn:
            conn.close()


# ---------------------------------------------------------------------------
# Facturas aplicadas a los recibos
# ---------------------------------------------------------------------------
ENDPOINT_FACTURAS = "/api/reportes/recibos-aseguradora/facturas"

# Una fila por aplicación (imrecpol). rn y neto_aplicado permiten consolidar por
# (recibo, factura) cuando un recibo se aplicó, reversó y reaplicó la misma factura.
# El pendiente NO usa imfact.ypendiente (viene desactualizado): se calcula como
# monto menos todo lo aplicado a la factura por recibos no anulados.
FACTURAS_DET_SELECT = """
SELECT
    r.ccodrecibo                                 AS cod_recibo,
    NULLIF(r.inumrecibo, 0)                      AS rec_interno,
    NULLIF(RTRIM(r.cnumrecprov), '')             AS rec_aseguradora,
    RTRIM(rt.cdescripcion)                       AS tipo_recibo,
    RTRIM(cli.cnomcliente)                       AS cliente,
    CAST(r.dfechrecibo AS DATE)                  AS fecha_recibo,
    RTRIM(pol.cnumpoliza)                        AS poliza,
    LTRIM(RTRIM(f.cnumfact))                     AS factura,
    f.ccodfact                                   AS cod_factura,
    RTRIM(sub.cdescripcion)                      AS ramo,
    CAST(f.dinivigen AS DATE)                    AS inicio_vigencia,
    f.yprimabruta                                AS monto,
    f.yprimabruta - ISNULL(ap.total_aplicado, 0) AS pendiente,
    rp.yaplicado                                 AS a_aplicar,
    rp.ccodrecpol                                AS cod_aplicacion,
    RTRIM(rp.ccodtiprecpol)                      AS tipo_aplicacion,
    rp.tfechregistro                             AS fecha_registro_aplicacion,
    RTRIM(rp.usr_registro)                       AS usuario_registro,
    CASE WHEN rp.yaplicado < 0 THEN 'Reverso' ELSE 'Aplicación' END AS movimiento,
    ROW_NUMBER() OVER (PARTITION BY r.ccodrecibo, f.ccodfact ORDER BY rp.tfechregistro, rp.icodrecpol) AS rn,
    SUM(rp.yaplicado) OVER (PARTITION BY r.ccodrecibo, f.ccodfact) AS neto_aplicado
FROM dbo.imrecibo r
JOIN dbo.imrectipo rt ON rt.ccodrectipo = r.ccodrectipo
JOIN dbo.imclient cli ON cli.ccodclien  = r.ccodclien
JOIN dbo.imrecpol rp  ON rp.ccodrecibo  = r.ccodrecibo
JOIN dbo.imfact   f   ON f.ccodfact     = rp.ccodfact
JOIN dbo.impoliza pol ON pol.ccodpoliza = f.ccodpoliza
JOIN dbo.imsubram sub ON sub.ccodsubram = pol.ccodsubram
OUTER APPLY (
    SELECT SUM(rp2.yaplicado) AS total_aplicado
    FROM dbo.imrecpol rp2
    JOIN dbo.imrecibo r2 ON r2.ccodrecibo = rp2.ccodrecibo
    WHERE rp2.ccodfact = f.ccodfact
      AND r2.lanulado = 0
) ap
"""

FACTURAS_ORDER_BY = (
    " ORDER BY fecha_recibo, cod_recibo, inicio_vigencia, factura, cod_factura,"
    " fecha_registro_aplicacion, cod_aplicacion"
)

EJEMPLO_RESPUESTA_FACTURAS = {
    "total": 1,
    "filtros": {
        "num_recibo": "005846", "cod_recibo": None, "fecha_desde": None, "fecha_hasta": None,
        "incluir_anulados": False, "consolidar": True, "limit": None, "offset": 0,
    },
    "data": [{
        "cod_recibo": "00012345", "no_recibo_interno": None, "no_recibo_aseguradora": "005846",
        "tipo_recibo": "Recibo Aseguradora", "cliente": "NOMBRE APELLIDO", "fecha_recibo": "2026-11-25",
        "poliza": "POL-000000", "factura": "45", "cod_factura": "00000045", "ramo": "SALUD",
        "inicio_vigencia": "2026-11-01", "monto": "4200.2100", "pendiente": "0.0000", "a_aplicar": "4200.2100",
        "movimiento": None, "cod_aplicacion": None, "tipo_aplicacion": None,
        "fecha_registro_aplicacion": None, "usuario": None,
    }],
}


@router.get(
    "/recibos-aseguradora/facturas",
    response_model=ReciboFacturaResponse,
    summary="Facturas asociadas a los recibos (una fila por factura o por aplicación)",
    responses={
        200: {"content": {"application/json": {"example": EJEMPLO_RESPUESTA_FACTURAS}}},
        400: {"description": "Faltan filtros o fecha_desde es mayor que fecha_hasta"},
        500: {"description": "Error al generar el reporte (detalle solo en el log del servidor)"},
    },
)
def get_recibos_facturas(
    num_recibo: Optional[str] = Query(
        None, max_length=50,
        description="No. Rec. Interno (inumrecibo) o No. Rec. Aseguradora (cnumrecprov). Busca en ambos"
    ),
    cod_recibo: Optional[str] = Query(
        None, max_length=8,
        description="Llave interna del recibo (ccodrecibo, única). Úsela si num_recibo cae en más de una aseguradora"
    ),
    fecha_desde: Optional[date] = Query(None, description="Fecha del recibo desde, formato YYYY-MM-DD"),
    fecha_hasta: Optional[date] = Query(None, description="Fecha del recibo hasta, inclusive, formato YYYY-MM-DD"),
    incluir_anulados: bool = Query(False, description="true = incluir recibos anulados (por defecto se excluyen)"),
    consolidar: bool = Query(
        True,
        description="true = una fila por factura con el neto aplicado; "
                    "false = detalle de cada aplicación y reverso"
    ),
    limit: Optional[int] = Query(None, ge=1, description="Máximo de filas a devolver. Omitido = todas"),
    offset: int = Query(0, ge=0, description="Filas a saltar (usar junto con limit)"),
    username: str = Depends(verify_credentials),
):
    """
    Facturas asociadas a los recibos. Identifique el recibo con **uno** de
    `num_recibo` o `cod_recibo`, o pida un rango de fechas completo
    (`fecha_desde` y `fecha_hasta`) para traer las facturas de todos los recibos del rango.

    Una misma factura puede aplicarse, reversarse y reaplicarse en un recibo
    (por ejemplo +4,200.21 / -4,200.21 / +4,200.21). Por defecto (`consolidar=true`)
    sale una sola fila por factura con el neto. Con `consolidar=false` salen todas
    las aplicaciones y se llenan `movimiento`, `cod_aplicacion`, `tipo_aplicacion`,
    `fecha_registro_aplicacion` y `usuario`.

    `pendiente` es el monto de la factura menos todo lo aplicado por recibos no
    anulados (no se usa `imfact.ypendiente`).

    Orden: fecha del recibo, código de recibo, inicio de vigencia, factura.
    """
    num_recibo = num_recibo.strip() if num_recibo else None
    num_recibo = num_recibo or None
    cod_recibo = cod_recibo.strip() if cod_recibo else None
    cod_recibo = cod_recibo or None

    if not (num_recibo or cod_recibo or (fecha_desde and fecha_hasta)):
        raise HTTPException(
            status_code=400,
            detail="Indique num_recibo, cod_recibo, o fecha_desde y fecha_hasta.",
        )
    if fecha_desde and fecha_hasta and fecha_desde > fecha_hasta:
        raise HTTPException(
            status_code=400,
            detail="fecha_desde no puede ser mayor que fecha_hasta.",
        )

    filtros = ReciboFacturaFiltros(
        num_recibo=num_recibo, cod_recibo=cod_recibo, fecha_desde=fecha_desde, fecha_hasta=fecha_hasta,
        incluir_anulados=incluir_anulados, consolidar=consolidar, limit=limit, offset=offset,
    )

    condiciones = ["1 = 1"]
    params = []
    if not incluir_anulados:
        condiciones.append("r.lanulado = 0")
    if cod_recibo:
        condiciones.append("r.ccodrecibo = ?")
        params.append(cod_recibo)
    if num_recibo:
        condiciones.append(
            "((r.inumrecibo <> 0 AND CAST(r.inumrecibo AS NVARCHAR(50)) = ?) OR RTRIM(r.cnumrecprov) = ?)"
        )
        params.extend([num_recibo, num_recibo])
    if fecha_desde:
        condiciones.append("r.dfechrecibo >= ?")
        params.append(fecha_desde)
    if fecha_hasta:
        # dfechrecibo trae hora: se compara contra el día siguiente (exclusivo)
        condiciones.append("r.dfechrecibo < ?")
        params.append(fecha_hasta + timedelta(days=1))

    cte = f"WITH det AS ({FACTURAS_DET_SELECT} WHERE {' AND '.join(condiciones)})"
    # Consolidado: solo la primera aplicación de cada (recibo, factura), con el neto
    solo_primera = " WHERE rn = 1" if consolidar else ""
    if consolidar:
        a_aplicar = "neto_aplicado"
        detalle = "NULL"
        movimiento = cod_aplicacion = tipo_aplicacion = fecha_registro = usuario = detalle
    else:
        a_aplicar = "a_aplicar"
        movimiento, cod_aplicacion, tipo_aplicacion = "movimiento", "cod_aplicacion", "tipo_aplicacion"
        fecha_registro, usuario = "fecha_registro_aplicacion", "usuario_registro"

    select_final = f"""
        SELECT
            cod_recibo, rec_interno AS no_recibo_interno, rec_aseguradora AS no_recibo_aseguradora,
            tipo_recibo, cliente, fecha_recibo, poliza, factura, cod_factura, ramo, inicio_vigencia,
            monto, pendiente, {a_aplicar} AS a_aplicar,
            {movimiento} AS movimiento,
            {cod_aplicacion} AS cod_aplicacion,
            {tipo_aplicacion} AS tipo_aplicacion,
            {fecha_registro} AS fecha_registro_aplicacion,
            {usuario} AS usuario
        FROM det{solo_primera}
    """

    conn = None
    try:
        conn = get_db_connection()
        conn.timeout = QUERY_TIMEOUT_SECONDS
        cursor = conn.cursor()

        cursor.execute(f"{cte} SELECT COUNT(*) FROM det{solo_primera}", params)
        total = cursor.fetchone()[0]

        query = f"{cte} {select_final}{FACTURAS_ORDER_BY}"
        query_params = list(params)
        if limit is not None or offset:
            query += " OFFSET ? ROWS"
            query_params.append(offset)
            if limit is not None:
                query += " FETCH NEXT ? ROWS ONLY"
                query_params.append(limit)

        cursor.execute(query, query_params)
        columns = [c[0] for c in cursor.description]
        data = []
        for row in cursor.fetchall():
            fila = {}
            for col, value in zip(columns, row):
                if isinstance(value, str):
                    value = value.strip()
                fila[col] = value
            data.append(ReciboFacturaRow(**fila))

        return ReciboFacturaResponse(total=total, filtros=filtros, data=data)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Error generando reporte en endpoint {ENDPOINT_FACTURAS}",
            exc_info=True,
            extra={
                "endpoint": ENDPOINT_FACTURAS,
                "error_type": type(e).__name__,
                "error_message": str(e),
                "query_params": filtros.model_dump(mode="json"),
                "traceback": traceback.format_exc(),
            },
        )
        # No se exponen detalles de la base de datos al cliente
        raise HTTPException(status_code=500, detail="Error al generar el reporte de facturas por recibo.")
    finally:
        if conn:
            conn.close()


# ---------------------------------------------------------------------------
# Recibos con sus facturas anidadas, por aseguradora y rango de fechas
# ---------------------------------------------------------------------------
ENDPOINT_CON_FACTURAS = "/api/reportes/recibos-aseguradora/con-facturas"
# SQL Server admite hasta 2100 parámetros por query; se trocean las listas IN.
IN_CHUNK_SIZE = 1000

# Un recibo por fila. _cod_recibo solo sirve para unir las facturas y no se devuelve.
RECIBOS_SELECT = """
SELECT
    cli.inumclient                                   AS cod_cliente,
    RTRIM(cli.cnomcliente)
      + CASE WHEN tc.tipo LIKE 'PERSONAL%' AND RTRIM(ISNULL(cli.capellidos, '')) <> ''
             THEN ' ' + RTRIM(cli.capellidos) ELSE '' END AS cliente,
    CAST(r.dfechrecibo AS DATE)                      AS fecha_recibo,
    NULLIF(r.inumrecibo, 0)                          AS no_recibo_interno,
    CASE WHEN r.ccodrectipo = '00000002' THEN NULLIF(RTRIM(r.cnumrecprov), '')
         ELSE rc.numeros END                         AS no_recibo_aseguradora,
    RTRIM(tr.cdescripcion)                           AS concepto,
    RTRIM(fp.cdescripcion)                           AS forma_pago,
    NULLIF(RTRIM(r.cnumpago), '')                    AS no_pago,
    RTRIM(b.cdescripcion)                            AS banco,
    RTRIM(r.cmoneda)                                 AS moneda,
    r.ymonto                                         AS monto,
    RTRIM(rt.cdescripcion)                           AS tipo_recibo,
    RTRIM(aseg.cnombre)                              AS aseguradora,
    ar.area                                          AS area,
    r.ccodrecibo                                     AS _cod_recibo
"""

# Joins que filtran filas: sirven también para contar los recibos.
RECIBOS_FROM_COUNT = """
FROM dbo.imrecibo r
JOIN dbo.imclient  cli  ON cli.ccodclien   = r.ccodclien
JOIN dbo.imciaseg  aseg ON aseg.ccodciaseg = r.ccodciaseg
JOIN dbo.imrectipo rt   ON rt.ccodrectipo  = r.ccodrectipo
"""

# Números de recibo de la aseguradora aplicados a un Recibo Cliente, en un solo texto
# (FOR XML PATH en lugar de STRING_AGG: la base está en nivel de compatibilidad 100).
RECIBOS_FROM_DETALLE = """
LEFT JOIN dbo.imclientdet cdet ON cdet.ccodclien = cli.ccodclien
LEFT JOIN dbo.imtipclient tc   ON tc.imtipclientid = cdet.imtipclientid
LEFT JOIN dbo.imtiprec  tr ON tr.ccodtiprec  = r.ccodtiprec
LEFT JOIN dbo.imfrmpag  fp ON fp.ccodfrmpag  = r.ccodfrmpag
LEFT JOIN dbo.imbancos  b  ON b.ccodbanco    = r.ccodbanco
OUTER APPLY (
    SELECT STUFF((
        SELECT ', ' + x.n
        FROM (
            SELECT DISTINCT RTRIM(rp2.cnumreccia) AS n
            FROM dbo.imrecpol rp2
            WHERE rp2.ccodrecibo = r.ccodrecibo
              AND r.ccodrectipo = '00000001'             -- solo Recibo Cliente
              AND RTRIM(rp2.cnumreccia) <> ''
        ) x
        ORDER BY x.n
        FOR XML PATH(''), TYPE).value('.', 'nvarchar(max)'), 1, 2, '') AS numeros
) rc
"""

# Más reciente primero; el resto de criterios desempata para que la paginación sea estable.
RECIBOS_ORDER_BY = " ORDER BY r.dfechrecibo DESC, cli.inumclient, r.inumrecibo, r.ccodrecibo"

EJEMPLO_RESPUESTA_CON_FACTURAS = {
    "total": 1,
    "filtros": {
        "fecha_desde": "2026-11-24", "fecha_hasta": "2026-12-08", "aseguradora": "HUMANO",
        "incluir_anulados": False, "limit": None, "offset": 0,
    },
    "data": [{
        "cod_cliente": 3, "cliente": "ANA YSABEL CACERES MATOS", "fecha_recibo": "2026-11-25",
        "no_recibo_interno": None, "no_recibo_aseguradora": "5590893",
        "concepto": "Saldo", "forma_pago": "Pago Directo", "no_pago": None, "banco": None,
        "moneda": "RD", "monto": "1974.0000", "tipo_recibo": "Recibo Aseguradora",
        "aseguradora": "HUMANO SEGUROS", "area": "Riesgos de Personas",
        "facturas": [{
            "poliza": "30-95-384067", "factura": "5389034", "cod_factura": "00102791",
            "ramo": "SALUD INDIVIDUAL LOCAL", "inicio_vigencia": "2026-12-01",
            "monto": "1974.0000", "pendiente": "0.0000", "a_aplicar": "1974.0000",
        }],
    }],
}


@router.get(
    "/recibos-aseguradora/con-facturas",
    response_model=ReciboConFacturaResponse,
    summary="Recibos con sus facturas anidadas, por aseguradora y rango de fechas",
    responses={
        200: {"content": {"application/json": {"example": EJEMPLO_RESPUESTA_CON_FACTURAS}}},
        400: {"description": "fecha_desde es mayor que fecha_hasta"},
        500: {"description": "Error al generar el reporte (detalle solo en el log del servidor)"},
    },
)
def get_recibos_con_facturas(
    fecha_desde: date = Query(..., description="Fecha del recibo desde, formato YYYY-MM-DD"),
    fecha_hasta: date = Query(..., description="Fecha del recibo hasta, inclusive, formato YYYY-MM-DD"),
    aseguradora: Optional[str] = Query(
        None,
        description="Filtro parcial por nombre de la aseguradora (cnombre), sin distinguir mayúsculas. "
                    "Omitido = todas"
    ),
    incluir_anulados: bool = Query(False, description="true = incluir recibos anulados (por defecto se excluyen)"),
    limit: Optional[int] = Query(
        None, ge=1, description="Máximo de recibos a devolver. Omitido = todos"
    ),
    offset: int = Query(0, ge=0, description="Recibos a saltar (usar junto con limit)"),
    username: str = Depends(verify_credentials),
):
    """
    Recibos de tipo Recibo Cliente o Recibo Aseguradora con fecha de recibo entre
    `fecha_desde` y `fecha_hasta` (ambas inclusive), opcionalmente de una sola
    `aseguradora`. Una fila por recibo, con sus facturas en la lista `facturas`.

    Cada factura sale una sola vez por recibo con el neto aplicado en `a_aplicar`
    (una factura puede aplicarse, reversarse y reaplicarse; para ver cada
    movimiento use `/api/reportes/recibos-aseguradora/facturas` con
    `consolidar=false`). Un recibo sin facturas aplicadas lleva `facturas: []`.

    `pendiente` es el monto de la factura menos todo lo aplicado por recibos no
    anulados (no se usa `imfact.ypendiente`). En un Recibo Cliente,
    `no_recibo_aseguradora` agrupa con coma los números de recibo de la aseguradora.

    `total`, `limit` y `offset` cuentan recibos, no facturas.
    Orden: fecha y hora del recibo, de la más reciente a la más antigua (a igual
    fecha y hora, código de cliente y número interno).
    """
    if fecha_desde > fecha_hasta:
        raise HTTPException(
            status_code=400,
            detail="fecha_desde no puede ser mayor que fecha_hasta.",
        )

    aseguradora = aseguradora.strip() if aseguradora else None
    aseguradora = aseguradora or None
    filtros = ReciboConFacturaFiltros(
        fecha_desde=fecha_desde, fecha_hasta=fecha_hasta, aseguradora=aseguradora,
        incluir_anulados=incluir_anulados, limit=limit, offset=offset,
    )

    # dfechrecibo trae hora: se compara contra el día siguiente a fecha_hasta (exclusivo)
    condiciones = [
        "r.ccodrectipo IN ('%s', '%s')" % (RECTIPO_RECIBO_CLIENTE, RECTIPO_RECIBO_ASEGURADORA),
        "r.dfechrecibo >= ?",
        "r.dfechrecibo < ?",
    ]
    params = [fecha_desde, fecha_hasta + timedelta(days=1)]
    if not incluir_anulados:
        condiciones.append("r.lanulado = 0")
    if aseguradora:
        # imciaseg puede usar collation CS; se compara con la collation CI de la base
        condiciones.append(
            "aseg.cnombre COLLATE DATABASE_DEFAULT LIKE ? COLLATE DATABASE_DEFAULT ESCAPE '\\'"
        )
        params.append(f"%{_escapar_like(aseguradora)}%")
    where = " WHERE " + " AND ".join(condiciones)

    conn = None
    try:
        conn = get_db_connection()
        conn.timeout = QUERY_TIMEOUT_SECONDS
        cursor = conn.cursor()

        cursor.execute(f"SELECT COUNT(*) {RECIBOS_FROM_COUNT}{where}", params)
        total = cursor.fetchone()[0]

        query = f"{RECIBOS_SELECT}{RECIBOS_FROM_COUNT}{RECIBOS_FROM_DETALLE}{AREA_APPLY}{where}{RECIBOS_ORDER_BY}"
        query_params = list(params)
        if limit is not None or offset:
            query += " OFFSET ? ROWS"
            query_params.append(offset)
            if limit is not None:
                query += " FETCH NEXT ? ROWS ONLY"
                query_params.append(limit)

        cursor.execute(query, query_params)
        columns = [c[0] for c in cursor.description]
        recibos = []
        for row in cursor.fetchall():
            fila = {}
            for col, value in zip(columns, row):
                if isinstance(value, str):
                    value = value.strip()
                fila[col] = value
            recibos.append(fila)

        facturas_por_recibo = _facturas_de_recibos(cursor, [r["_cod_recibo"] for r in recibos])

        data = [
            ReciboConFacturaRow(
                **{k: v for k, v in fila.items() if not k.startswith("_")},
                facturas=facturas_por_recibo.get(fila["_cod_recibo"], []),
            )
            for fila in recibos
        ]

        return ReciboConFacturaResponse(total=total, filtros=filtros, data=data)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Error generando reporte en endpoint {ENDPOINT_CON_FACTURAS}",
            exc_info=True,
            extra={
                "endpoint": ENDPOINT_CON_FACTURAS,
                "error_type": type(e).__name__,
                "error_message": str(e),
                "query_params": filtros.model_dump(mode="json"),
                "traceback": traceback.format_exc(),
            },
        )
        # No se exponen detalles de la base de datos al cliente
        raise HTTPException(status_code=500, detail="Error al generar el reporte de recibos con facturas.")
    finally:
        if conn:
            conn.close()


def _facturas_de_recibos(cursor, codigos_recibo):
    """
    Facturas consolidadas (una por recibo y factura, con el neto aplicado) de los
    recibos dados. Devuelve {cod_recibo: [ReciboFacturaItem, ...]}.
    """
    resultado = {}
    for inicio in range(0, len(codigos_recibo), IN_CHUNK_SIZE):
        trozo = codigos_recibo[inicio:inicio + IN_CHUNK_SIZE]
        marcadores = ", ".join(["?"] * len(trozo))
        query = (
            f"WITH det AS ({FACTURAS_DET_SELECT} WHERE r.ccodrecibo IN ({marcadores})) "
            "SELECT cod_recibo, poliza, factura, cod_factura, ramo, inicio_vigencia, monto, pendiente, "
            "neto_aplicado AS a_aplicar "
            "FROM det WHERE rn = 1 "
            "ORDER BY cod_recibo, inicio_vigencia, factura, cod_factura"
        )
        cursor.execute(query, trozo)
        columns = [c[0] for c in cursor.description]
        for row in cursor.fetchall():
            fila = {}
            for col, value in zip(columns, row):
                if isinstance(value, str):
                    value = value.strip()
                fila[col] = value
            cod_recibo = fila.pop("cod_recibo")
            resultado.setdefault(cod_recibo, []).append(ReciboFacturaItem(**fila))
    return resultado
