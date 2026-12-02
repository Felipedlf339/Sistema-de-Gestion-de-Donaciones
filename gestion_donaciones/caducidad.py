"""Unidades vencidas: dejan de estar disponibles (HU-04)"""

from datetime import date

from gestion_donaciones.modelos.enums import EstadoUnidad


def fecha_de_hoy():
    # día local en el formato en que se guardan las fechas
    # (date('now') de SQLite usa la hora UTC y en la noche ya es el día siguiente)
    return date.today().isoformat()


def marcar_unidades_caducadas(conexion):
    # pasa a CADUCADA las unidades disponibles que vencieron antes de hoy
    # las que vencen hoy todavía se pueden usar
    with conexion:
        conexion.execute(
            "UPDATE unidades SET estado = ? WHERE UPPER(estado) = ? AND fecha_caducidad < ?",
            (EstadoUnidad.CADUCADA.value, EstadoUnidad.DISPONIBLE.value, fecha_de_hoy()),
        )
