from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
import logging
import traceback
from datetime import datetime
from controllers import imclient_controller, impoliza_controller, client_controller, kyc_controller, logs_controller, reporte_produccion_controller, reporte_comisiones_recibo_controller, ejecutivo_controller
from controllers import aseguradora_controller
from controllers import reporte_recibos_aseguradora_controller
from controllers import reporte_recibos_comisiones_controller
from controllers import poliza_activa_controller

# Configurar logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('api_errors.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

tags_metadata = [
    {
        "name": "Clientes",
        "description": "Consulta de clientes de la tabla imclient (cprospecto = 'C') con todos sus campos.",
    },
    {
        "name": "Prospectos",
        "description": "Consulta de prospectos de la tabla imclient (cprospecto = 'P') con todos sus campos.",
    },
    {
        "name": "Polizas",
        "description": "Consulta de pólizas de la tabla impoliza con todos sus campos. "
                       "Una póliza activa es la que tiene ccodpolsta = '00000001'. "
                       "/polizas/activas: una fila por póliza activa con cliente, sucursal y "
                       "ejecutivos por tipo.",
    },
    {
        "name": "Reportes",
        "description": "Reportes operativos. Reporte de Producción: una fila por factura (imfact) "
                       "en un rango de fechas. Los campos prima_neta_cobrada, creditos_aplicados, "
                       "comision_liquidada y sobrecomis_liquidada son ESTIMADOS, pendientes de validar. "
                       "Reporte de Comisiones por Recibo Multi Vendor: una fila por recibo aplicado a factura, "
                       "en dos versiones: /comisiones-recibo-multivendor (sin ejecutivo, más liviano) y "
                       "/comisiones-recibo-multivendor-ejecutivo (con ejecutivo: incluye el Analista de Cobros "
                       "y Comisiones y el filtro analista); "
                       "Reporte de Recibos por Aseguradora: una fila por recibo (imrecibo) de tipo "
                       "Recibo Cliente o Recibo Aseguradora en un rango de fechas, opcionalmente de una aseguradora; "
                       "Reporte de Recibos de Comisiones: una fila por recibo de ingreso (imrecing) en un rango de "
                       "fechas, con filtros por aseguradora y estado (Nulo, Procesado, Contabilizado, Registrado); "
                       "agente_poliza y porcentaje_incentivo_agente no están validados.",
    },
    {
        "name": "Ejecutivos",
        "description": "Ejecutivos de cuenta activos con sus asignaciones activas de clientes (imcliejec/imtipejec/imejecut).",
    },
    {
        "name": "Aseguradoras",
        "description": "Aseguradoras (imciaseg) con datos de contacto, estatus y cantidad de pólizas.",
    },
]

app = FastAPI(
    title="API SIA Seguros - Clientes",
    description="API para consultar información de clientes desde SQL Server",
    version="1.0.0",
    openapi_tags=tags_metadata
)

app.include_router(imclient_controller.router)
app.include_router(impoliza_controller.router)
app.include_router(client_controller.router)
app.include_router(kyc_controller.router)
app.include_router(logs_controller.router)
app.include_router(reporte_produccion_controller.router)
app.include_router(reporte_comisiones_recibo_controller.router)
app.include_router(ejecutivo_controller.router)
app.include_router(aseguradora_controller.router)
app.include_router(reporte_recibos_aseguradora_controller.router)
app.include_router(reporte_recibos_comisiones_controller.router)
app.include_router(poliza_activa_controller.router)

# Exception handlers
@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    """
    Mantiene el status_code original de HTTPException (401/403/404/etc).
    """
    logger.warning(
        f"HTTPException en {request.method} {request.url.path}",
        extra={
            "method": request.method,
            "path": request.url.path,
            "query_params": dict(request.query_params),
            "status_code": exc.status_code,
            "detail": str(exc.detail),
        },
    )
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "detail": exc.detail,
            "timestamp": datetime.now().isoformat(),
        },
    )

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """
    Manejador global de excepciones para capturar todos los errores no manejados
    """
    logger.error(
        f"Error no manejado en {request.method} {request.url.path}",
        exc_info=True,
        extra={
            "method": request.method,
            "path": request.url.path,
            "query_params": dict(request.query_params),
            "error_type": type(exc).__name__,
            "error_message": str(exc),
            "traceback": traceback.format_exc()
        }
    )
    return JSONResponse(
        status_code=500,
        content={
            "error": "Error interno del servidor",
            "detail": str(exc),
            "timestamp": datetime.now().isoformat()
        }
    )


@app.get("/")
async def root():
    """
    Endpoint raíz de la API
    """
    return {
        "message": "API SIA Seguros - Clientes",
        "version": "1.0.0",
        "docs": "/docs"
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=5050)
