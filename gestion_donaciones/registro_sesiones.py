"""Sesiones abiertas del personal, guardadas en SQLite (HU-07)"""

import secrets
import time
from contextlib import closing

from gestion_donaciones.database import obtener_conexion
from gestion_donaciones.registro_personal import RegistroPersonal

DURACION_SESION = 8 * 60 * 60  # 8 horas, un turno


class RegistroSesiones:

    def abrir(self, id_personal):
        # guarda una sesión nueva y devuelve su token (va en la cookie)
        token = secrets.token_hex(32)
        ahora = time.time()
        with closing(obtener_conexion()) as conexion:
            with conexion:
                # de paso se borran las sesiones vencidas
                conexion.execute("DELETE FROM sesiones WHERE inicio <= ?", (ahora - DURACION_SESION,))
                conexion.execute(
                    "INSERT INTO sesiones (token, id_personal, inicio) VALUES (?, ?, ?)",
                    (token, id_personal, ahora),
                )
        return token

    def buscar_personal(self, token):
        # devuelve el funcionario dueño de la sesión, o None si la sesión se cerró,
        # venció o el funcionario ya no existe
        if not token:
            return None
        with closing(obtener_conexion()) as conexion:
            fila = conexion.execute(
                """
                SELECT p.run
                FROM sesiones s
                JOIN personal p ON p.id_personal = s.id_personal
                WHERE s.token = ? AND s.inicio > ?
                """,
                (token, time.time() - DURACION_SESION),
            ).fetchone()
        if fila is None:
            return None
        return RegistroPersonal().buscar_por_run(fila["run"])

    def cerrar(self, token):
        with closing(obtener_conexion()) as conexion:
            with conexion:
                conexion.execute("DELETE FROM sesiones WHERE token = ?", (token,))
