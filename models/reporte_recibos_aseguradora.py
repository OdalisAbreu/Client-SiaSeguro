from pydantic import BaseModel
from typing import Optional
from datetime import date, datetime
from decimal import Decimal


class ReporteRecibosAseguradoraRow(BaseModel):
    """
    Una fila del reporte "Recibos por aseguradora" = un recibo (imrecibo).
    Un recibo de cliente con varios números de recibo de la aseguradora aplicados
    sale en una fila por número (igual que el Excel de referencia).
    Todos los campos son opcionales para que la serialización nunca falle por NULLs.
    """
    cod_cliente: Optional[int] = None               # imclient.inumclient (columna "No.")
    cliente: Optional[str] = None                   # imclient.cnomcliente (+ capellidos si el tipo es PERSONAL*)
    fecha_recibo: Optional[date] = None             # CAST(imrecibo.dfechrecibo AS DATE)
    no_recibo_interno: Optional[int] = None         # imrecibo.inumrecibo (0 -> None)
    no_recibo_aseguradora: Optional[str] = None     # Recibo Aseguradora: imrecibo.cnumrecprov; Recibo Cliente: imrecpol.cnumreccia
    concepto: Optional[str] = None                  # imtiprec.cdescripcion (Saldo / Abono / Otros)
    forma_pago: Optional[str] = None                # imfrmpag.cdescripcion
    no_pago: Optional[str] = None                   # imrecibo.cnumpago
    banco: Optional[str] = None                     # imbancos.cdescripcion
    moneda: Optional[str] = None                    # imrecibo.cmoneda
    monto: Optional[Decimal] = None                 # imrecibo.ymonto
    tipo_recibo: Optional[str] = None               # imrectipo.cdescripcion
    aseguradora: Optional[str] = None               # imciaseg.cnombre
    area: Optional[str] = None                      # imarea.cdescripcion de las pólizas a las que aplica el recibo


class ReporteRecibosAseguradoraFiltros(BaseModel):
    fecha_desde: date
    fecha_hasta: date
    aseguradora: Optional[str] = None
    incluir_anulados: bool = False
    limit: Optional[int] = None
    offset: int = 0


class ReporteRecibosAseguradoraResponse(BaseModel):
    total: int
    filtros: ReporteRecibosAseguradoraFiltros
    data: list[ReporteRecibosAseguradoraRow]


class ReciboFacturaRow(BaseModel):
    """
    Una factura aplicada a un recibo. Con consolidar=true sale una fila por
    (recibo, factura) con el neto aplicado; con consolidar=false sale una fila por
    cada aplicación (imrecpol) y se llenan los campos de movimiento.
    Todos los campos son opcionales para que la serialización nunca falle por NULLs.
    """
    cod_recibo: Optional[str] = None                    # imrecibo.ccodrecibo
    no_recibo_interno: Optional[int] = None             # imrecibo.inumrecibo (0 -> None)
    no_recibo_aseguradora: Optional[str] = None         # imrecibo.cnumrecprov
    tipo_recibo: Optional[str] = None                   # imrectipo.cdescripcion
    cliente: Optional[str] = None                       # imclient.cnomcliente
    fecha_recibo: Optional[date] = None                 # CAST(imrecibo.dfechrecibo AS DATE)
    poliza: Optional[str] = None                        # impoliza.cnumpoliza
    factura: Optional[str] = None                       # imfact.cnumfact
    cod_factura: Optional[str] = None                   # imfact.ccodfact
    ramo: Optional[str] = None                          # imsubram.cdescripcion
    inicio_vigencia: Optional[date] = None              # CAST(imfact.dinivigen AS DATE)
    monto: Optional[Decimal] = None                     # imfact.yprimabruta
    pendiente: Optional[Decimal] = None                 # monto - aplicado por recibos no anulados (no usa imfact.ypendiente)
    a_aplicar: Optional[Decimal] = None                 # consolidar=true: neto aplicado; false: imrecpol.yaplicado
    # Solo con consolidar=false (null con consolidar=true)
    movimiento: Optional[str] = None                    # 'Aplicación' o 'Reverso' (yaplicado < 0)
    cod_aplicacion: Optional[str] = None                # imrecpol.ccodrecpol
    tipo_aplicacion: Optional[str] = None               # imrecpol.ccodtiprecpol
    fecha_registro_aplicacion: Optional[datetime] = None  # imrecpol.tfechregistro
    usuario: Optional[str] = None                       # imrecpol.usr_registro


class ReciboFacturaFiltros(BaseModel):
    num_recibo: Optional[str] = None
    cod_recibo: Optional[str] = None
    fecha_desde: Optional[date] = None
    fecha_hasta: Optional[date] = None
    incluir_anulados: bool = False
    consolidar: bool = True
    limit: Optional[int] = None
    offset: int = 0


class ReciboFacturaResponse(BaseModel):
    total: int
    filtros: ReciboFacturaFiltros
    data: list[ReciboFacturaRow]


class ReciboFacturaItem(BaseModel):
    """
    Una factura aplicada a un recibo, consolidada: una fila por factura con el
    neto aplicado (suma de aplicaciones y reversos).
    Todos los campos son opcionales para que la serialización nunca falle por NULLs.
    """
    poliza: Optional[str] = None                        # impoliza.cnumpoliza
    factura: Optional[str] = None                       # imfact.cnumfact
    cod_factura: Optional[str] = None                   # imfact.ccodfact
    ramo: Optional[str] = None                          # imsubram.cdescripcion
    inicio_vigencia: Optional[date] = None              # CAST(imfact.dinivigen AS DATE)
    monto: Optional[Decimal] = None                     # imfact.yprimabruta
    pendiente: Optional[Decimal] = None                 # monto - aplicado por recibos no anulados (no usa imfact.ypendiente)
    a_aplicar: Optional[Decimal] = None                 # neto aplicado de la factura en este recibo


class ReciboConFacturaRow(BaseModel):
    """
    Un recibo (imrecibo) con la lista de sus facturas. Un recibo sin facturas
    aplicadas lleva facturas = [].
    Todos los campos son opcionales para que la serialización nunca falle por NULLs.
    """
    cod_cliente: Optional[int] = None                   # imclient.inumclient
    cliente: Optional[str] = None                       # imclient.cnomcliente (+ capellidos si el tipo es PERSONAL*)
    fecha_recibo: Optional[date] = None                 # CAST(imrecibo.dfechrecibo AS DATE)
    no_recibo_interno: Optional[int] = None             # imrecibo.inumrecibo (0 -> None)
    no_recibo_aseguradora: Optional[str] = None         # Recibo Aseguradora: cnumrecprov; Recibo Cliente: imrecpol.cnumreccia (varios separados por coma)
    concepto: Optional[str] = None                      # imtiprec.cdescripcion
    forma_pago: Optional[str] = None                    # imfrmpag.cdescripcion
    no_pago: Optional[str] = None                       # imrecibo.cnumpago
    banco: Optional[str] = None                         # imbancos.cdescripcion
    moneda: Optional[str] = None                        # imrecibo.cmoneda
    monto: Optional[Decimal] = None                     # imrecibo.ymonto
    tipo_recibo: Optional[str] = None                   # imrectipo.cdescripcion
    aseguradora: Optional[str] = None                   # imciaseg.cnombre
    area: Optional[str] = None                          # imarea.cdescripcion de las pólizas a las que aplica el recibo
    facturas: list[ReciboFacturaItem] = []


class ReciboConFacturaFiltros(BaseModel):
    fecha_desde: date
    fecha_hasta: date
    aseguradora: Optional[str] = None
    incluir_anulados: bool = False
    limit: Optional[int] = None
    offset: int = 0


class ReciboConFacturaResponse(BaseModel):
    total: int
    filtros: ReciboConFacturaFiltros
    data: list[ReciboConFacturaRow]
