import codecs
import pyodbc
import logging
import traceback
from fastapi import HTTPException
from config import TARGET_SERVER, TARGET_DATABASE, TARGET_USER, TARGET_PASSWORD

logger = logging.getLogger(__name__)

# Las columnas char/varchar guardan texto Windows-1252, pero hay filas con
# texto UTF-8 metido en varchar ("Á" = C3 81, "Í" = C3 8D) y bytes que
# cp1252 no define (0x81, 0x8D, 0x8F, 0x90, 0x9D). Con cp1252 estricto
# pyodbc lanza UnicodeDecodeError en fetch y el endpoint da 500. Este códec:
# 1) si los bytes son UTF-8 válido con algún byte >= 0x80, decodifica UTF-8;
# 2) si no, cp1252, y los bytes indefinidos pasan como latin-1 (chr(byte)).
# El encode sigue en cp1252 estricto (setencoding) para no alterar en
# silencio los parámetros que se envían a la BD.
CP1252_TOLERANTE = "cp1252_tolerante"
_ERRORES_LATIN1 = "cp1252_tolerante_latin1"


def _latin1_fallback(exc):
    if isinstance(exc, UnicodeDecodeError):
        return "".join(chr(b) for b in exc.object[exc.start:exc.end]), exc.end
    raise exc


def _decode_tolerante(data, errors="strict"):
    data = bytes(data)
    if any(b >= 0x80 for b in data):
        try:
            return data.decode("utf-8"), len(data)
        except UnicodeDecodeError:
            pass
    return data.decode("cp1252", _ERRORES_LATIN1), len(data)


def _encode_cp1252(text, errors="strict"):
    return text.encode("cp1252", errors), len(text)


def _buscar_codec(nombre):
    if nombre == CP1252_TOLERANTE:
        return codecs.CodecInfo(name=CP1252_TOLERANTE, encode=_encode_cp1252, decode=_decode_tolerante)
    return None


codecs.register_error(_ERRORES_LATIN1, _latin1_fallback)
codecs.register(_buscar_codec)


def get_db_connection():
    """
    Crea y retorna una conexión a la base de datos SQL Server
    """
    connection_string = (
        f"DRIVER={{ODBC Driver 18 for SQL Server}};Encrypt=yes;TrustServerCertificate=yes;"
        f"SERVER={TARGET_SERVER};"
        f"DATABASE={TARGET_DATABASE};"
    )
    if TARGET_USER:
        connection_string += f"UID={TARGET_USER};PWD={TARGET_PASSWORD}"
    else:
        # Sin usuario SQL: autenticación integrada de Windows (útil en local).
        connection_string += "Trusted_Connection=yes"
    
    try:
        conn = pyodbc.connect(connection_string)
        # char/varchar: códec tolerante (ver CP1252_TOLERANTE arriba).
        conn.setdecoding(pyodbc.SQL_CHAR, encoding=CP1252_TOLERANTE)
        conn.setdecoding(pyodbc.SQL_WCHAR, encoding="utf-16-le")
        conn.setencoding(encoding="cp1252")
        return conn
    except Exception as e:
        logger.error(
            f"Error al conectar con la base de datos",
            exc_info=True,
            extra={
                "server": TARGET_SERVER,
                "database": TARGET_DATABASE,
                "user": TARGET_USER,
                "error_type": type(e).__name__,
                "error_message": str(e),
                "traceback": traceback.format_exc()
            }
        )
        raise HTTPException(
            status_code=500,
            detail=f"Error al conectar con la base de datos: {str(e)}"
        )


def execute_query(query, params=None):
    """
    Ejecuta una consulta SQL y retorna los resultados
    """
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        if params:
            cursor.execute(query, params)
        else:
            cursor.execute(query)
        
        # Obtener nombres de columnas
        columns = [column[0] for column in cursor.description]
        
        # Obtener todos los resultados
        results = cursor.fetchall()
        
        # Convertir a lista de diccionarios
        data = []
        for row in results:
            row_dict = {}
            for i, col in enumerate(columns):
                row_dict[col] = row[i]
            data.append(row_dict)
        
        return data
    finally:
        conn.close()

