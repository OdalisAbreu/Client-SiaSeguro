from pydantic import BaseModel
from typing import Optional
from datetime import date, datetime
from decimal import Decimal


class FacturaComisionRow(BaseModel):
    """
    Una línea de detalle (imrecingdet) de un recibo de comisión = recibo de la
    aseguradora x factura. Todos los campos son opcionales para que la
    serialización nunca falle por NULLs.
    """
    cod_cliente: Optional[int] = None               # imclient.inumclient (columna "#")
    cliente: Optional[str] = None                   # empresas (icompania = 1): nombre; personas: nombre + apellidos, en mayúsculas
    poliza: Optional[str] = None                    # impoliza.cnumpoliza
    aseguradora: Optional[str] = None               # imciaseg.csiglas (si está vacío, cnombre) de la línea
    ramo: Optional[str] = None                      # imsubram.cdescripcion
    factura: Optional[str] = None                   # imfact.cnumfact sin ceros a la izquierda
    recibo_aseguradora: Optional[str] = None        # imrecingdet.cnumreccia (columna "Rec.")
    origen: Optional[str] = None                    # imrecingdet.tipo_orig (columna "Orig.")
    fecha: Optional[date] = None                    # imrecpol.dfechreccia (fecha del recibo de la aseguradora); si no hay, imrecibo.dfechrecibo
    moneda: Optional[str] = None                    # imrecibo.cmoneda
    prima_pagada: Optional[Decimal] = None          # imrecpol.yaplicado sin impuesto y sin reclasificaciones RECLA (igual que prima_neta)
    prima_neta: Optional[Decimal] = None            # idem
    porc_comision: Optional[Decimal] = None         # comisión (tipo 1) o sobrecomisión (tipo 2)
    porc_coaseguro: Optional[Decimal] = None        # imrecingdet.porccoa
    porc_corredor: Optional[Decimal] = None         # imrecingdet.porcorr
    prima_coaseguro: Optional[Decimal] = None       # prima_neta * porc_coaseguro / 100
    comision: Optional[Decimal] = None              # prima_coaseguro * porc_comision / 100
    recibido: Optional[Decimal] = None              # imrecingdet.comisionrecibida
    estado: Optional[str] = None                    # A = Aceptada, AD = Aceptada con Diferencia; otros códigos tal cual
    diferencia: Optional[Decimal] = None            # imrecingdet.comisiondif
    tipo_ingreso: Optional[str] = None              # 'Comisión' o 'SobreComisión'


class MontoNoAsociadoRow(BaseModel):
    """
    Un concepto manual de un recibo de comisión (imrecingconc): PDSS, notas de
    crédito o débito, descuentos, bonos, etc., que no está asociado a una factura.
    Todos los campos son opcionales para que la serialización nunca falle por NULLs.
    """
    concepto: Optional[str] = None                  # imconciconc.descripcion
    origen: Optional[str] = None                    # imconciconc.origen: + suma / - resta al recibo
    descripcion: Optional[str] = None               # imrecingconc.descripcion
    valor: Optional[Decimal] = None                 # imrecingconc.valor
    fecha_registro: Optional[datetime] = None       # imrecingconc.fecharegistro
    estado_concepto: Optional[str] = None           # 'Anulado' si imrecingconc.fechaanul no es nulo; si no, vacío


class ReciboComisionRow(BaseModel):
    """
    Una fila del reporte "Recibos de Comisiones" = un recibo de ingreso (imrecing),
    con sus facturas en la lista facturas y sus conceptos manuales en montos_no_asociados.
    Todos los campos son opcionales para que la serialización nunca falle por NULLs.
    """
    no_recibo: Optional[int] = None                 # imrecing.inumrecing
    aseguradora: Optional[str] = None               # imciaseg.csiglas (si está vacío, imciaseg.cnombre)
    fecha_recibo: Optional[date] = None             # CAST(imrecing.dfecha AS DATE)
    rango: Optional[str] = None                     # imrecing.dinicomision - dfincomision, formato dd/mm/aaaa
    concepto: Optional[str] = None                  # imtipoing.cdescripcion (Comisiones, Sobrecomision, ...)
    tipo: Optional[str] = None                      # imtipocomi.descripcion (Comisiones / Coaseguros)
    moneda: Optional[str] = None                    # imrecing.cmoneda
    monto: Optional[Decimal] = None                 # imrecing.ymonto
    ejecutivo: Optional[str] = None                 # "inumejecut - nombres apellidos" (imejecut)
    # No existe una columna de estado: se deriva de las marcas de fecha.
    # Prioridad: Nulo > Contabilizado > Procesado > Registrado.
    estado: Optional[str] = None                    # Nulo | Contabilizado | Procesado | Registrado
    fecha_nulo: Optional[datetime] = None           # imrecing.dfechnulo
    fecha_procesado: Optional[datetime] = None      # imrecing.tfechprocesado
    fecha_contabilizado: Optional[datetime] = None  # imrecing.tfech_integcontab
    facturas: list[FacturaComisionRow] = []
    montos_no_asociados: list[MontoNoAsociadoRow] = []


class ReporteRecibosComisionesFiltros(BaseModel):
    fecha_desde: date
    fecha_hasta: date
    aseguradora: Optional[str] = None
    estado: Optional[str] = None
    incluir_rechazadas: bool = False
    solo_liquidado_en_periodo: bool = True
    incluir_montos_anulados: bool = False
    limit: Optional[int] = None
    offset: int = 0


class ReporteRecibosComisionesResponse(BaseModel):
    total: int
    filtros: ReporteRecibosComisionesFiltros
    data: list[ReciboComisionRow]
