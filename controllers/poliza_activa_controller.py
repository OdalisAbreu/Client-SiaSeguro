"""
Pólizas Activas: una fila por póliza activa (impoliza.ccodpolsta = '00000001',
versión actual) con su cliente, tipo de cliente, sucursal y ejecutivos.

Estructura:
1. Query base con las pólizas de la página (join de catálogos, sin ejecutivos).
2. Ejecutivos de las pólizas de la página: una query y pivot en memoria. Cada tipo de
   ejecutivo va en su propio campo; si una póliza tiene más de uno del mismo tipo salen
   sin repetir y ordenados, separados por '; '.
"""
from fastapi import APIRouter, Query, Depends, HTTPException
from math import ceil
import logging
import traceback
from config import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from models.poliza_activa import PolizaActivaRow, PaginatedPolizaActivaResponse
from auth import verify_credentials
from database import get_db_connection

logger = logging.getLogger(__name__)

router = APIRouter()

ENDPOINT = "/polizas/activas"
QUERY_TIMEOUT_SECONDS = 120
# SQL Server admite hasta 2100 parámetros por query; se trocean las listas IN.
IN_CHUNK_SIZE = 1000

POLIZA_ESTADO_ACTIVA = "00000001"

# Campo del JSON -> imtipejec.ccodtipejec
ROLES_EJECUTIVOS = {
    "gestor": "003",
    "gestor_cuentas_rp": "001",
    "gestor_cuentas_rg": "00000005",
    "gestor_cuentas_ri": "00000009",
}
CODIGO_A_CAMPO = {codigo: campo for campo, codigo in ROLES_EJECUTIVOS.items()}

# Joins que filtran filas: sirven también para contar. Los demás catálogos son LEFT JOIN por
# llave y no cambian el número de filas.
FROM_COUNT = """
FROM impoliza pol
JOIN imclient cli ON cli.ccodclien = pol.ccodclien
JOIN imciaseg cia ON cia.ccodciaseg = pol.ccodciaseg
JOIN imsubram sr  ON sr.ccodsubram = pol.ccodsubram
"""

FROM_DETALLE = """
-- Una sola área por póliza (la primera por orden alfabético): un subramo con varias áreas
-- duplicaría la fila.
OUTER APPLY (
    SELECT TOP 1 RTRIM(a.cdescripcion) AS area
    FROM imareram ar
    JOIN imarea a ON a.ccodarea = ar.ccodarea
    WHERE ar.ccodsubram = pol.ccodsubram
    ORDER BY a.cdescripcion
) ar
LEFT JOIN imclientdet cd ON cd.ccodclien = cli.ccodclien COLLATE DATABASE_DEFAULT
LEFT JOIN imtipclient tc ON tc.imtipclientid = cd.imtipclientid
LEFT JOIN imsucursal suc ON suc.ccodsucursal = cd.ccodsucursal COLLATE DATABASE_DEFAULT
"""

SELECT_COLUMNS = """
SELECT
    RTRIM(pol.cnumpoliza)                                   AS poliza,
    ar.area                                                 AS area,
    RTRIM(sr.cdescripcion)                                  AS ramo,
    RTRIM(cia.csiglas)                                      AS aseguradora,
    CAST(pol.dinivigenc AS DATE)                            AS inicio_vigencia,
    CAST(pol.dfinvigenc AS DATE)                            AS fin_vigencia,
    cli.inumclient                                          AS no_cliente,
    UPPER(CASE WHEN cli.icompania = 1 THEN RTRIM(cli.cnomcliente)
               ELSE RTRIM(cli.cnomcliente) + ' ' + RTRIM(cli.capellidos) END) AS cliente,
    RTRIM(tc.tipo)                                          AS tipo_cliente,
    RTRIM(suc.cdescripcion)                                 AS sucursal,
    RTRIM(pol.cmoneda)                                      AS moneda,
    pol.yprimaneta                                          AS prima_neta,
    pol.yprimabruta                                         AS prima_bruta,
    pol.ccodpoliza                                          AS _ccodpoliza
"""

ORDER_BY = " ORDER BY pol.cnumpoliza, pol.ccodpoliza"

EJEMPLO_RESPUESTA = {
    "total": 1, "page": 1, "page_size": 10, "total_pages": 1,
    "data": [{
        "poliza": "POL-000000", "area": "Riesgos de Personas", "ramo": "SALUD COLECTIVA LOCAL",
        "aseguradora": "ASEGURADORA", "inicio_vigencia": "2026-01-01", "fin_vigencia": "2026-12-31",
        "no_cliente": 260, "cliente": "NOMBRE APELLIDO", "tipo_cliente": "PERSONAL",
        "sucursal": "Principal", "moneda": "RD",
        "prima_neta": "25000.0000", "prima_bruta": "29500.0000",
        "gestor": "NOMBRE APELLIDO; OTRO NOMBRE", "gestor_cuentas_rp": "NOMBRE APELLIDO",
        "gestor_cuentas_rg": None, "gestor_cuentas_ri": None,
    }],
}


def _ejecutivos_por_poliza(cursor, ccodpolizas):
    """
    {ccodpoliza: {campo: 'Nombre; Otro'}} para las pólizas dadas. Une los ejecutivos
    activos (imejecut.cestatus = 'A', asignación sin anular) de cada tipo, sin repetir y ordenados.
    """
    nombres = {}  # (ccodpoliza, campo) -> set de nombres
    tipos = list(CODIGO_A_CAMPO)
    # Cada query lleva el trozo de pólizas más los tipos de ejecutivo: se descuentan del límite de parámetros
    tamano = IN_CHUNK_SIZE - len(tipos)
    marcadores_tipos = ", ".join(["?"] * len(tipos))
    for inicio in range(0, len(ccodpolizas), tamano):
        trozo = ccodpolizas[inicio:inicio + tamano]
        marcadores = ", ".join(["?"] * len(trozo))
        cursor.execute(
            f"""
            SELECT pe.ccodpoliza, RTRIM(pe.ccodtipejec) AS tipo,
                   RTRIM(e.cnombres) + ' ' + RTRIM(e.capellidos) AS nom
            FROM impolejec pe
            JOIN imejecut e ON e.ccodejecut = pe.ccodejecut
            WHERE pe.ccodpoliza IN ({marcadores})
              AND RTRIM(pe.ccodtipejec) IN ({marcadores_tipos})
              AND pe.tfechanulo IS NULL
              AND e.cestatus = 'A'
            """,
            trozo + tipos,
        )
        for ccodpoliza, tipo, nom in cursor.fetchall():
            campo = CODIGO_A_CAMPO.get((tipo or "").strip())
            if campo and nom and nom.strip():
                nombres.setdefault((ccodpoliza.strip(), campo), set()).add(nom.strip())

    resultado = {}
    for (ccodpoliza, campo), conjunto in nombres.items():
        resultado.setdefault(ccodpoliza, {})[campo] = "; ".join(sorted(conjunto, key=str.casefold))
    return resultado


@router.get(
    ENDPOINT,
    response_model=PaginatedPolizaActivaResponse,
    tags=["Polizas"],
    summary="Pólizas activas con cliente, tipo de cliente, sucursal y ejecutivos",
    responses={
        200: {"content": {"application/json": {"example": EJEMPLO_RESPUESTA}}},
        500: {"description": "Error al consultar las pólizas (detalle solo en el log del servidor)"},
    },
)
def get_polizas_activas(
    page: int = Query(1, ge=1, description="Número de página"),
    page_size: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE, description="Tamaño de página"),
    solo_vigentes: bool = Query(
        False, description="true = solo pólizas cuyo fin de vigencia es mayor o igual que hoy. Por defecto, todas las activas"
    ),
    username: str = Depends(verify_credentials),
):
    """
    Pólizas activas (`ccodpolsta = '00000001'`, solo la versión actual de cada póliza):
    una fila por póliza, con su cliente, tipo de cliente y sucursal.

    Cada tipo de ejecutivo va en su propio campo: `gestor`, `gestor_cuentas_rp`,
    `gestor_cuentas_rg` y `gestor_cuentas_ri`. Si la póliza tiene más de un ejecutivo del
    mismo tipo, salen separados por `; `, sin repetir. Solo se muestran ejecutivos activos
    (`imejecut.cestatus = 'A'`) y con la asignación a la póliza no anulada.

    Orden: número de póliza.
    """
    condiciones = ["pol.lversionactual = 1", "pol.ccodpolsta = ?"]
    params = [POLIZA_ESTADO_ACTIVA]
    if solo_vigentes:
        condiciones.append("pol.dfinvigenc >= CAST(GETDATE() AS DATE)")
    where = " WHERE " + " AND ".join(condiciones)

    query_params_log = {"page": page, "page_size": page_size, "solo_vigentes": solo_vigentes}
    conn = None
    try:
        conn = get_db_connection()
        conn.timeout = QUERY_TIMEOUT_SECONDS
        cursor = conn.cursor()

        cursor.execute(f"SELECT COUNT(*) {FROM_COUNT}{where}", params)
        total = cursor.fetchone()[0]

        total_pages = ceil(total / page_size) if total > 0 else 0
        offset = (page - 1) * page_size

        query = (
            f"{SELECT_COLUMNS}{FROM_COUNT}{FROM_DETALLE}{where}{ORDER_BY}"
            " OFFSET ? ROWS FETCH NEXT ? ROWS ONLY"
        )
        cursor.execute(query, params + [offset, page_size])
        columns = [c[0] for c in cursor.description]
        filas = []
        for row in cursor.fetchall():
            fila = {}
            for col, value in zip(columns, row):
                if isinstance(value, str):
                    value = value.strip()
                fila[col] = value
            filas.append(fila)

        ejecutivos = _ejecutivos_por_poliza(cursor, [f["_ccodpoliza"] for f in filas]) if filas else {}

        data = [
            PolizaActivaRow(
                **{k: v for k, v in fila.items() if not k.startswith("_")},
                **ejecutivos.get(fila["_ccodpoliza"], {}),
            )
            for fila in filas
        ]

        return PaginatedPolizaActivaResponse(
            total=total, page=page, page_size=page_size, total_pages=total_pages, data=data
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Error consultando pólizas activas en endpoint {ENDPOINT}",
            exc_info=True,
            extra={
                "endpoint": ENDPOINT,
                "error_type": type(e).__name__,
                "error_message": str(e),
                "query_params": query_params_log,
                "traceback": traceback.format_exc(),
            },
        )
        # No se exponen detalles de la base de datos al cliente
        raise HTTPException(status_code=500, detail="Error al consultar las pólizas activas.")
    finally:
        if conn:
            conn.close()
