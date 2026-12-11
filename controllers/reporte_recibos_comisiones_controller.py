"""
Reporte "Recibos de Comisiones" (recibos de ingreso de comisión).

Grano: una fila por recibo de ingreso (dbo.imrecing), por fecha del recibo (dfecha).
Replica el reporte de ejemplo (recibos 10651-10660) y agrega el estado del registro.

Estado: no existe una columna de estado, se deriva de las marcas de fecha con esta
prioridad: Nulo (dfechnulo) > Contabilizado (tfech_integcontab) > Procesado
(tfechprocesado) > Registrado.
"""
from fastapi import APIRouter, Query, Depends, HTTPException
from typing import Optional, Literal
from datetime import date, timedelta
import logging
import traceback
from models.reporte_recibos_comisiones import (
    FacturaComisionRow,
    MontoNoAsociadoRow,
    ReciboComisionRow,
    ReporteRecibosComisionesFiltros,
    ReporteRecibosComisionesResponse,
)
from auth import verify_credentials
from database import get_db_connection

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/reportes", tags=["Reportes"])

ENDPOINT = "/api/reportes/recibos-comisiones"
QUERY_TIMEOUT_SECONDS = 120
# SQL Server admite hasta 2100 parámetros por query; se trocean las listas IN.
IN_CHUNK_SIZE = 1000

# Facturas (líneas de imrecingdet) de varios recibos de comisión a la vez.
# Una fila por línea de detalle = recibo de la aseguradora x factura.
FACTURAS_SELECT = """
SELECT
    ri.ccodrecing                                    AS cod_recing,
    cli.inumclient                                   AS cod_cliente,
    -- Igual que proc_recibo_detalle: empresas (icompania = 1) solo nombre; personas nombre + apellidos.
    UPPER(CASE WHEN cli.icompania = 1 THEN RTRIM(cli.cnomcliente)
               ELSE RTRIM(cli.cnomcliente) + ' ' + RTRIM(cli.capellidos) END) AS cliente,
    RTRIM(pol.cnumpoliza)                            AS poliza,
    COALESCE(NULLIF(RTRIM(aseg.csiglas), ''), RTRIM(aseg.cnombre))             AS aseguradora,
    RTRIM(sub.cdescripcion)                          AS ramo,
    -- cnumfact viene con ceros a la izquierda en algunas facturas; el sistema los muestra sin ellos.
    CASE WHEN PATINDEX('%[^0]%', LTRIM(RTRIM(f.cnumfact))) > 0
         THEN SUBSTRING(LTRIM(RTRIM(f.cnumfact)), PATINDEX('%[^0]%', LTRIM(RTRIM(f.cnumfact))), 50)
         ELSE LTRIM(RTRIM(f.cnumfact)) END           AS factura,
    RTRIM(d.cnumreccia)                              AS recibo_aseguradora,
    RTRIM(d.tipo_orig)                               AS origen,
    -- Fecha del recibo de la aseguradora (imrecpol.dfechreccia), como el sistema; si no hay, la del recibo.
    -- CORREGIDO 2026-12-11: antes usaba imrecibo.dfechrecibo (9505: 06/01 vs 12/01 correcto; 10731: 16/10 vs 17/10).
    CAST(COALESCE(rp.fecha_reccia, r.dfechrecibo) AS DATE)                    AS fecha,
    RTRIM(r.cmoneda)                                 AS moneda,
    -- Prima pagada = prima neta (sin impuesto), aunque imrecpol.yaplicado la traiga con impuesto.
    CAST(rp.prima_pagada / (1 + ISNULL(f.bporcimp, 0) / 100.0) AS DECIMAL(18,2)) AS prima_pagada,
    CAST(rp.prima_pagada / (1 + ISNULL(f.bporcimp, 0) / 100.0) AS DECIMAL(18,2)) AS prima_neta,
    -- % comisión si la línea es tipo 1 (Comisión Genérica), sobrecomisión si es tipo 2.
    CAST(CASE WHEN d.imTipoIngresoId = 2 THEN rp.pct_sobrecom ELSE rp.pct_com END AS DECIMAL(9,2)) AS porc_comision,
    d.porccoa                                        AS porc_coaseguro,
    d.porcorr                                        AS porc_corredor,
    CAST(rp.prima_pagada / (1 + ISNULL(f.bporcimp, 0) / 100.0) * d.porccoa / 100.0 AS DECIMAL(18,2)) AS prima_coaseguro,
    CAST(rp.prima_pagada / (1 + ISNULL(f.bporcimp, 0) / 100.0) * d.porccoa / 100.0
         * (CASE WHEN d.imTipoIngresoId = 2 THEN rp.pct_sobrecom ELSE rp.pct_com END) / 100.0 AS DECIMAL(18,2)) AS comision,
    d.comisionrecibida                               AS recibido,
    CASE d.estatus WHEN 'A'  THEN 'Aceptada'
                   WHEN 'AD' THEN 'Aceptada con Diferencia'
                   ELSE d.estatus END                AS estado,           -- solo A y AD confirmados con el ejemplo
    d.comisiondif                                    AS diferencia,
    CASE WHEN d.imTipoIngresoId = 2 THEN 'SobreComisión' ELSE 'Comisión' END   AS tipo_ingreso
FROM dbo.imrecing ri
-- Recibo ya procesado: sus líneas cuelgan de ccodrecing_proc; si no, de ccodrecing (igual que vw_Recibos_De_Comisiones).
-- Equivale a un JOIN con OR, pero con dos igualdades (UNION ALL) SQL Server usa los índices y tarda la mitad.
CROSS APPLY (
    SELECT dd.ccodfact, dd.ccodrecibo, dd.cnumreccia, dd.tipo_orig, dd.imTipoIngresoId, dd.porccoa, dd.porcorr,
           dd.comisionrecibida, dd.estatus, dd.comisiondif, dd.ccodciaseg
    FROM dbo.imrecingdet dd
    WHERE ri.tfechprocesado IS NOT NULL AND dd.ccodrecing_proc = ri.ccodrecing
    UNION ALL
    SELECT dd.ccodfact, dd.ccodrecibo, dd.cnumreccia, dd.tipo_orig, dd.imTipoIngresoId, dd.porccoa, dd.porcorr,
           dd.comisionrecibida, dd.estatus, dd.comisiondif, dd.ccodciaseg
    FROM dbo.imrecingdet dd
    WHERE ri.tfechprocesado IS NULL AND dd.ccodrecing = ri.ccodrecing
) d
JOIN dbo.imfact   f    ON f.ccodfact     = d.ccodfact
JOIN dbo.impoliza pol  ON pol.ccodpoliza = f.ccodpoliza
JOIN dbo.imclient cli  ON cli.ccodclien  = pol.ccodclien
LEFT JOIN dbo.imsubram sub  ON sub.ccodsubram = pol.ccodsubram
LEFT JOIN dbo.imciaseg aseg ON aseg.ccodciaseg = d.ccodciaseg
LEFT JOIN dbo.imrecibo r    ON r.ccodrecibo = d.ccodrecibo
OUTER APPLY (
    SELECT SUM(p.yaplicado)        AS prima_pagada,
           MAX(p.bporcomis)        AS pct_com,
           MAX(p.ysobrecomision)   AS pct_sobrecom,
           MAX(p.dfechreccia)      AS fecha_reccia
    FROM dbo.imrecpol p
    WHERE p.ccodrecibo = d.ccodrecibo AND p.ccodfact = d.ccodfact
      -- CORREGIDO 2026-12-11: se excluyen las reclasificaciones de cobros (RECLA). Son líneas negativas que mueven
      -- el cobro a otro recibo y, sumadas, dejaban la Prima Pagada en 0 (ej. recibo 9505, factura 3539523:
      -- 4 x REMAJUST 1,167.25 = 4,669.00 y RECLA -4,669.00 -> 0; el sistema muestra 4,669.00 / 1.16 = 4,025.00).
      AND RTRIM(p.ccodtiprecpol) <> 'RECLA'
) rp
"""

# Conceptos manuales (imrecingconc) de varios recibos de comisión a la vez: PDSS, notas de crédito/débito,
# descuentos, bonos, etc. que no están asociados a una factura. Aseguradora y moneda ya vienen en el recibo.
MONTOS_SELECT = """
SELECT
    ri.ccodrecing                                    AS cod_recing,
    RTRIM(cc.descripcion)                            AS concepto,
    RTRIM(CAST(cc.origen AS VARCHAR(10)))            AS origen,           -- + suma / - resta al recibo
    RTRIM(rc.descripcion)                            AS descripcion,
    rc.valor                                         AS valor,
    rc.fecharegistro                                 AS fecha_registro,
    CASE WHEN rc.fechaanul IS NOT NULL THEN 'Anulado' ELSE '' END AS estado_concepto
FROM dbo.imrecingconc rc
JOIN dbo.imrecing ri         ON ri.ccodrecing    = rc.ccodrecing
LEFT JOIN dbo.imconciconc cc ON cc.imconciconcid = rc.imconciconcid
"""

MONTOS_ORDER_BY = " ORDER BY ri.ccodrecing, rc.fecharegistro, rc.imrecingconcid"

FACTURAS_ORDER_BY = " ORDER BY ri.ccodrecing, cli.inumclient, pol.cnumpoliza, d.cnumreccia, f.cnumfact, d.ccodfact"

SELECT_COLUMNS = """
SELECT
    ri.inumrecing                                    AS no_recibo,
    COALESCE(NULLIF(RTRIM(aseg.csiglas), ''), RTRIM(aseg.cnombre)) AS aseguradora,
    CAST(ri.dfecha AS DATE)                          AS fecha_recibo,
    CONVERT(varchar(10), ri.dinicomision, 103) + ' - ' + CONVERT(varchar(10), ri.dfincomision, 103)
                                                     AS rango,
    RTRIM(ti.cdescripcion)                           AS concepto,
    RTRIM(tc.descripcion)                            AS tipo,
    RTRIM(ri.cmoneda)                                AS moneda,
    ri.ymonto                                        AS monto,
    CAST(ej.inumejecut AS VARCHAR(10)) + ' - ' + RTRIM(ej.cnombres) + ' ' + RTRIM(ej.capellidos)
                                                     AS ejecutivo,
    est.estado                                       AS estado,
    ri.dfechnulo                                     AS fecha_nulo,
    ri.tfechprocesado                                AS fecha_procesado,
    ri.tfech_integcontab                             AS fecha_contabilizado,
    ri.ccodrecing                                    AS _cod_recing
"""

# Lo necesario para filtrar (aseguradora y estado): también sirve para contar.
FROM_BASE = """
FROM dbo.imrecing ri
LEFT JOIN dbo.imciaseg aseg ON ri.ctipopagador = 'A' AND aseg.ccodciaseg = ri.ccodpagador
"""

# Catálogos que solo se muestran: no cambian el número de filas.
JOINS_DETALLE = """
LEFT JOIN dbo.imtipoing  ti ON ti.ccodtipoing  = ri.ccodtipoing
LEFT JOIN dbo.imtipocomi tc ON tc.imtipocomiid = ri.imtipocomiid
LEFT JOIN dbo.imejecut   ej ON ej.ccodejecut   = ri.ccodejecut
"""

ESTADO_APPLY = """
CROSS APPLY (SELECT CASE
        WHEN ri.dfechnulo         IS NOT NULL THEN 'Nulo'
        WHEN ri.tfech_integcontab IS NOT NULL THEN 'Contabilizado'
        WHEN ri.tfechprocesado    IS NOT NULL THEN 'Procesado'
        ELSE 'Registrado' END AS estado) est
"""

ORDER_BY = " ORDER BY ri.inumrecing DESC"

EJEMPLO_RESPUESTA = {
    "total": 1,
    "filtros": {
        "fecha_desde": "2026-11-01", "fecha_hasta": "2026-11-30", "aseguradora": None,
        "estado": None, "incluir_rechazadas": False, "solo_liquidado_en_periodo": True,
        "incluir_montos_anulados": False, "limit": None, "offset": 0,
    },
    "data": [{
        "no_recibo": 10660, "aseguradora": "ASEGURADORA", "fecha_recibo": "2026-11-25",
        "rango": "01/11/2026 - 30/11/2026", "concepto": "Comisiones", "tipo": "Comisiones",
        "moneda": "RD", "monto": "125000.0000", "ejecutivo": "12 - NOMBRE APELLIDO",
        "estado": "Contabilizado", "fecha_nulo": None, "fecha_procesado": "2026-11-26T10:15:00",
        "fecha_contabilizado": "2026-11-27T08:00:00",
        "facturas": [{
            "cod_cliente": 260, "cliente": "NOMBRE APELLIDO", "poliza": "POL-000000",
            "aseguradora": "ASEGURADORA", "ramo": "SALUD", "factura": "12584293",
            "recibo_aseguradora": "5590893", "origen": "RC", "fecha": "2026-11-12", "moneda": "RD",
            "prima_pagada": "3837.93", "prima_neta": "3837.93", "porc_comision": "10.00",
            "porc_coaseguro": "100.0", "porc_corredor": "0.0", "prima_coaseguro": "3837.93",
            "comision": "383.79", "recibido": "383.7900", "estado": "Aceptada",
            "diferencia": "0.0000", "tipo_ingreso": "Comisión",
        }],
        "montos_no_asociados": [{
            "concepto": "Nota de Crédito", "origen": "-", "descripcion": "Ajuste del periodo",
            "valor": "1500.0000", "fecha_registro": "2026-11-20T09:30:00", "estado_concepto": "",
        }],
    }],
}


def _escapar_like(texto: str) -> str:
    """Escapa los comodines de LIKE para que el filtro sea una coincidencia parcial literal."""
    for caracter in ("\\", "%", "_", "["):
        texto = texto.replace(caracter, "\\" + caracter)
    return texto


@router.get(
    "/recibos-comisiones",
    response_model=ReporteRecibosComisionesResponse,
    summary="Recibos de comisiones (recibos de ingreso) por fecha, aseguradora y estado",
    responses={
        200: {"content": {"application/json": {"example": EJEMPLO_RESPUESTA}}},
        400: {"description": "fecha_desde es mayor que fecha_hasta"},
        500: {"description": "Error al generar el reporte (detalle solo en el log del servidor)"},
    },
)
def get_reporte_recibos_comisiones(
    fecha_desde: date = Query(..., description="Fecha del recibo desde, formato YYYY-MM-DD"),
    fecha_hasta: date = Query(..., description="Fecha del recibo hasta, inclusive, formato YYYY-MM-DD"),
    aseguradora: Optional[str] = Query(
        None,
        description="Filtro parcial por nombre (cnombre) o siglas (csiglas) de la aseguradora, "
                    "sin distinguir mayúsculas. Omitido = todas"
    ),
    estado: Optional[Literal["Nulo", "Procesado", "Contabilizado", "Registrado"]] = Query(
        None, description="Estado del recibo. Omitido = todos"
    ),
    incluir_rechazadas: bool = Query(
        False, description="true = incluir en facturas las líneas con estatus 'R' (rechazadas). Por defecto se excluyen"
    ),
    solo_liquidado_en_periodo: bool = Query(
        True,
        description="true = en facturas solo las líneas liquidadas en el recibo: Recibido distinto de 0 y recibo de la "
                    "aseguradora fechado dentro del rango de la comisión. false = todas las líneas del detalle "
                    "(incluye las arrastradas de periodos anteriores y las de Recibido = 0)"
    ),
    incluir_montos_anulados: bool = Query(
        False, description="true = incluir en montos_no_asociados los conceptos anulados. Por defecto se excluyen"
    ),
    limit: Optional[int] = Query(None, ge=1, description="Máximo de recibos a devolver. Omitido = todos"),
    offset: int = Query(0, ge=0, description="Recibos a saltar (usar junto con limit)"),
    username: str = Depends(verify_credentials),
):
    """
    Recibos de comisiones: una fila por recibo de ingreso (`imrecing`) con fecha de
    recibo entre `fecha_desde` y `fecha_hasta` (ambas inclusive), opcionalmente de
    una `aseguradora` y de un `estado`. Cada recibo trae sus facturas en `facturas`.

    `facturas` son las líneas de detalle del recibo (`imrecingdet`): una por recibo
    de la aseguradora y factura. Solo se consultan para recibos pagados por una
    aseguradora (`ctipopagador = 'A'`); los demás llevan `facturas: []`. Por defecto
    salen las líneas liquidadas en el periodo del recibo (`solo_liquidado_en_periodo`)
    y sin las rechazadas (`incluir_rechazadas`). El filtro `aseguradora` aplica al
    recibo, no a las líneas.

    `montos_no_asociados` son los conceptos manuales del recibo (`imrecingconc`):
    PDSS, notas de crédito o débito, descuentos, bonos, etc., que no están asociados
    a una factura. `origen` indica si el concepto suma (+) o resta (-) al recibo.
    Los conceptos anulados se excluyen salvo `incluir_montos_anulados=true`.

    `estado` se deriva de las marcas de fecha, con esta prioridad: **Nulo**
    (`fecha_nulo`) > **Contabilizado** (`fecha_contabilizado`) > **Procesado**
    (`fecha_procesado`) > **Registrado**.

    Orden: número de recibo, del más reciente al más antiguo.
    """
    if fecha_desde > fecha_hasta:
        raise HTTPException(
            status_code=400,
            detail="fecha_desde no puede ser mayor que fecha_hasta.",
        )

    aseguradora = aseguradora.strip() if aseguradora else None
    aseguradora = aseguradora or None
    filtros = ReporteRecibosComisionesFiltros(
        fecha_desde=fecha_desde, fecha_hasta=fecha_hasta, aseguradora=aseguradora,
        estado=estado, incluir_rechazadas=incluir_rechazadas,
        solo_liquidado_en_periodo=solo_liquidado_en_periodo,
        incluir_montos_anulados=incluir_montos_anulados, limit=limit, offset=offset,
    )

    # dfecha puede traer hora: se compara contra el día siguiente a fecha_hasta (exclusivo)
    condiciones = ["ri.dfecha >= ?", "ri.dfecha < ?"]
    params = [fecha_desde, fecha_hasta + timedelta(days=1)]
    if aseguradora:
        # imciaseg puede usar collation CS; se compara con la collation CI de la base
        condiciones.append(
            "(aseg.cnombre COLLATE DATABASE_DEFAULT LIKE ? COLLATE DATABASE_DEFAULT ESCAPE '\\'"
            " OR aseg.csiglas COLLATE DATABASE_DEFAULT LIKE ? COLLATE DATABASE_DEFAULT ESCAPE '\\')"
        )
        patron = f"%{_escapar_like(aseguradora)}%"
        params.extend([patron, patron])
    if estado:
        condiciones.append("est.estado = ?")
        params.append(estado)
    where = " WHERE " + " AND ".join(condiciones)

    conn = None
    try:
        conn = get_db_connection()
        conn.timeout = QUERY_TIMEOUT_SECONDS
        cursor = conn.cursor()

        cursor.execute(f"SELECT COUNT(*) {FROM_BASE}{ESTADO_APPLY}{where}", params)
        total = cursor.fetchone()[0]

        query = f"{SELECT_COLUMNS}{FROM_BASE}{JOINS_DETALLE}{ESTADO_APPLY}{where}{ORDER_BY}"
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

        facturas_por_recibo = _facturas_de_recibos(
            cursor, [r["_cod_recing"] for r in recibos], incluir_rechazadas, solo_liquidado_en_periodo
        )
        montos_por_recibo = _montos_no_asociados_de_recibos(
            cursor, [r["_cod_recing"] for r in recibos], incluir_montos_anulados
        )
        data = [
            ReciboComisionRow(
                **{k: v for k, v in fila.items() if not k.startswith("_")},
                facturas=facturas_por_recibo.get(fila["_cod_recing"], []),
                montos_no_asociados=montos_por_recibo.get(fila["_cod_recing"], []),
            )
            for fila in recibos
        ]

        return ReporteRecibosComisionesResponse(total=total, filtros=filtros, data=data)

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
        raise HTTPException(status_code=500, detail="Error al generar el reporte de recibos de comisiones.")
    finally:
        if conn:
            conn.close()


def _montos_no_asociados_de_recibos(cursor, codigos_recing, incluir_anulados):
    """
    Conceptos manuales (imrecingconc) de los recibos de comisión dados (por imrecing.ccodrecing),
    en una query por cada IN_CHUNK_SIZE recibos. Devuelve {ccodrecing: [MontoNoAsociadoRow, ...]}.
    """
    # incluir_anulados es un booleano de Python: solo elige un fragmento fijo de SQL.
    extra = "" if incluir_anulados else " AND rc.fechaanul IS NULL"
    resultado = {}
    for inicio in range(0, len(codigos_recing), IN_CHUNK_SIZE):
        trozo = codigos_recing[inicio:inicio + IN_CHUNK_SIZE]
        marcadores = ", ".join(["?"] * len(trozo))
        query = f"{MONTOS_SELECT} WHERE ri.ccodrecing IN ({marcadores}){extra}{MONTOS_ORDER_BY}"
        cursor.execute(query, trozo)
        columns = [c[0] for c in cursor.description]
        for row in cursor.fetchall():
            fila = {}
            for col, value in zip(columns, row):
                if isinstance(value, str):
                    value = value.strip()
                fila[col] = value
            cod_recing = fila.pop("cod_recing")
            resultado.setdefault(cod_recing, []).append(MontoNoAsociadoRow(**fila))
    return resultado


def _facturas_de_recibos(cursor, codigos_recing, incluir_rechazadas, solo_liquidado_en_periodo):
    """
    Líneas de detalle (facturas) de los recibos de comisión dados (por imrecing.ccodrecing),
    en una query por cada IN_CHUNK_SIZE recibos. Devuelve {ccodrecing: [FacturaComisionRow, ...]}.
    """
    # Los flags son booleanos de Python: solo eligen fragmentos fijos de SQL.
    condiciones = ["ri.ctipopagador = 'A'", "d.estatus IS NOT NULL"]
    if not incluir_rechazadas:
        condiciones.append("d.estatus <> 'R'")
    if solo_liquidado_en_periodo:
        condiciones.append(
            "(d.comisionrecibida <> 0"
            " AND COALESCE(rp.fecha_reccia, r.dfechrecibo) >= ri.dinicomision"
            " AND COALESCE(rp.fecha_reccia, r.dfechrecibo) < DATEADD(DAY, 1, ri.dfincomision))"
        )
    extra = " AND " + " AND ".join(condiciones)

    resultado = {}
    for inicio in range(0, len(codigos_recing), IN_CHUNK_SIZE):
        trozo = codigos_recing[inicio:inicio + IN_CHUNK_SIZE]
        marcadores = ", ".join(["?"] * len(trozo))
        query = f"{FACTURAS_SELECT} WHERE ri.ccodrecing IN ({marcadores}){extra}{FACTURAS_ORDER_BY}"
        cursor.execute(query, trozo)
        columns = [c[0] for c in cursor.description]
        for row in cursor.fetchall():
            fila = {}
            for col, value in zip(columns, row):
                if isinstance(value, str):
                    value = value.strip()
                fila[col] = value
            cod_recing = fila.pop("cod_recing")
            resultado.setdefault(cod_recing, []).append(FacturaComisionRow(**fila))
    return resultado
