"""Filas de apoyo para las pruebas: con las claves foráneas activas deben existir"""

from contextlib import closing

from gestion_donaciones.database import obtener_conexion


def crear_encargado(id_personal=1):
    # encargado de inventario que prepara los despachos
    with closing(obtener_conexion()) as conexion:
        with conexion:
            conexion.execute(
                "INSERT OR IGNORE INTO personal (id_personal, run, nombre, cargo, contrasena_hash) "
                "VALUES (?, '16666666-K', 'Encargado de prueba', 'ENCARGADO_INVENTARIO', 'x')",
                (id_personal,),
            )


def crear_solicitud_atendida():
    with closing(obtener_conexion()) as conexion:
        with conexion:
            return conexion.execute(
                "INSERT INTO solicitudes (id_centro_medico, tipo_hemoderivado, grupo_sanguineo, "
                "cantidad, fecha_solicitud, estado) "
                "VALUES (1, 'SANGRE', 'O+', 1, '2026-11-01T10:00:00', 'ATENDIDA')"
            ).lastrowid


def crear_despachos(*ids):
    # despachos en tránsito con esos id, todos de una misma solicitud ya atendida
    crear_encargado()
    id_solicitud = crear_solicitud_atendida()
    with closing(obtener_conexion()) as conexion:
        with conexion:
            for id_despacho in ids:
                conexion.execute(
                    "INSERT INTO despachos (id_despacho, id_solicitud, id_encargado, "
                    "fecha_despacho, estado) VALUES (?, ?, 1, '2026-11-01T11:00:00', 'EN_TRANSITO')",
                    (id_despacho, id_solicitud),
                )


def crear_unidad(caducidad, componente="SANGRE", tipo_sangre="A+", estado="DISPONIBLE"):
    with closing(obtener_conexion()) as conexion:
        with conexion:
            return conexion.execute(
                "INSERT INTO unidades (tipo_componente, tipo_sangre, fecha_extraccion, "
                "fecha_caducidad, estado) VALUES (?, ?, '2026-10-01', ?, ?)",
                (componente, tipo_sangre, str(caducidad), estado),
            ).lastrowid


def crear_solicitud(cantidad=1, tipo="Sangre", grupo="A+", id_centro=1):
    with closing(obtener_conexion()) as conexion:
        with conexion:
            return conexion.execute(
                "INSERT INTO solicitudes (id_centro_medico, tipo_hemoderivado, grupo_sanguineo, "
                "cantidad, fecha_solicitud, estado) "
                "VALUES (?, ?, ?, ?, '2026-11-20T10:00:00', 'PENDIENTE')",
                (id_centro, tipo, grupo, cantidad),
            ).lastrowid


def consultar(sql, parametros=()):
    with closing(obtener_conexion()) as conexion:
        return conexion.execute(sql, parametros).fetchall()
