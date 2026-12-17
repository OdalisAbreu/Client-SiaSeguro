from pydantic import BaseModel
from typing import Optional
from datetime import date
from decimal import Decimal


class PolizaActivaRow(BaseModel):
    """
    Una póliza activa (impoliza.ccodpolsta = '00000001', versión actual) con su cliente,
    sucursal y ejecutivos. Cada tipo de ejecutivo va en su
    propio campo; si la póliza tiene más de uno del mismo tipo salen separados por '; '.
    Todos los campos son opcionales para que la serialización nunca falle por NULLs.
    """
    poliza: Optional[str] = None                        # impoliza.cnumpoliza
    area: Optional[str] = None                          # imarea.cdescripcion (por el subramo de la póliza)
    ramo: Optional[str] = None                          # imsubram.cdescripcion
    aseguradora: Optional[str] = None                   # imciaseg.csiglas
    inicio_vigencia: Optional[date] = None              # impoliza.dinivigenc
    fin_vigencia: Optional[date] = None                 # impoliza.dfinvigenc
    no_cliente: Optional[int] = None                    # imclient.inumclient
    cliente: Optional[str] = None                       # empresas (icompania = 1): nombre; personas: nombre + apellidos, en mayúsculas
    tipo_cliente: Optional[str] = None                  # imtipclient.tipo
    sucursal: Optional[str] = None                      # imsucursal.cdescripcion
    moneda: Optional[str] = None                        # impoliza.cmoneda
    prima_neta: Optional[Decimal] = None                # impoliza.yprimaneta
    prima_bruta: Optional[Decimal] = None               # impoliza.yprimabruta
    # Ejecutivos activos de la póliza (impolejec + imejecut con cestatus = 'A', sin anulados), por código de tipo (imtipejec)
    gestor: Optional[str] = None                        # 003
    gestor_cuentas_rp: Optional[str] = None             # 001
    gestor_cuentas_rg: Optional[str] = None             # 00000005
    gestor_cuentas_ri: Optional[str] = None             # 00000009


class PaginatedPolizaActivaResponse(BaseModel):
    total: int
    page: int
    page_size: int
    total_pages: int
    data: list[PolizaActivaRow]
