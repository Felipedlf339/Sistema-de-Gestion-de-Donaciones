"""Pruebas de las claves foráneas y de la migración de la tabla personal"""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from gestion_donaciones import database
from gestion_donaciones.database import inicializar_bd, obtener_conexion
from gestion_donaciones.credenciales import generar_hash
from gestion_donaciones.registro_personal import RegistroPersonal
from tests.datos import consultar, crear_despachos, crear_encargado


class PruebaBase(unittest.TestCase):

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        parche = patch.object(database, "DB_PATH", Path(carpeta.name) / "prueba.db")
        parche.start()
        self.addCleanup(parche.stop)

    def ejecutar(self, sql, parametros=()):
        with closing(obtener_conexion()) as conexion:
            with conexion:
                conexion.execute(sql, parametros)


class TestClavesForaneas(PruebaBase):

    def setUp(self):
        super().setUp()
        inicializar_bd()

    def test_se_rechazan_filas_que_apuntan_a_algo_que_no_existe(self):
        crear_encargado()
        casos = [
            "INSERT INTO donaciones (id_donante, tipo_donacion, fecha_hora) VALUES (99, 'SANGRE', '2026-11-20')",
            "INSERT INTO despachos (id_solicitud, id_encargado, fecha_despacho, estado) "
            "VALUES (99, 1, '2026-11-20', 'EN_TRANSITO')",
            "INSERT INTO unidades (id_despacho, tipo_componente, tipo_sangre, fecha_extraccion, "
            "fecha_caducidad, estado) VALUES (99, 'SANGRE', 'A+', '2026-11-01', '2026-12-13', 'RESERVADA')",
            "INSERT INTO sesiones (token, id_personal, inicio) VALUES ('x', 99, 0)",
        ]
        for sql in casos:
            with self.subTest(sql=sql[:30]):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.ejecutar(sql)

    def test_no_se_puede_borrar_a_quien_tiene_despachos(self):
        crear_despachos(1)
        with self.assertRaises(sqlite3.IntegrityError):
            self.ejecutar("DELETE FROM personal WHERE id_personal = 1")

    def test_al_borrar_un_funcionario_se_borran_sus_sesiones(self):
        crear_encargado()
        self.ejecutar("INSERT INTO sesiones (token, id_personal, inicio) VALUES ('x', 1, 0)")

        self.ejecutar("DELETE FROM personal WHERE id_personal = 1")

        self.assertEqual(consultar("SELECT COUNT(*) FROM sesiones")[0][0], 0)


class TestMigracionDePersonal(PruebaBase):
    """Bases antiguas, con id_personal TEXT"""

    def setUp(self):
        super().setUp()
        self.ejecutar("""
            CREATE TABLE personal (
                id_personal TEXT PRIMARY KEY, run TEXT UNIQUE NOT NULL, nombre TEXT NOT NULL,
                correo TEXT, telefono TEXT, cargo TEXT NOT NULL,
                id_centro_medico INTEGER, contrasena_hash TEXT
            )
        """)
        self.ejecutar("INSERT INTO personal (run, nombre, cargo) VALUES ('12345678-5', 'Ana', 'ATENCION_DONANTE')")
        self.ejecutar(
            "INSERT INTO personal (id_personal, run, nombre, cargo, contrasena_hash) "
            "VALUES ('1', '16666666-K', 'Luis', 'ENCARGADO_INVENTARIO', ?)",
            (generar_hash("inventario123"),),
        )

    def test_no_se_pierde_el_personal_sin_contrasena(self):
        inicializar_bd()
        inicializar_bd()  # la segunda vez no hace nada

        registro = RegistroPersonal()
        ana = registro.buscar_por_run("12345678-5")
        self.assertEqual((ana.id_personal, ana.nombre), (2, "Ana"))
        # sin contraseña no puede entrar, ni siquiera dejándola vacía
        self.assertIsNone(registro.iniciar_sesion("12345678-5", ""))
        self.assertIsNone(registro.iniciar_sesion("12345678-5", "x"))
        self.assertIsNotNone(registro.iniciar_sesion("16666666-K", "inventario123"))

    def test_funciona_si_otras_tablas_ya_apuntan_al_personal(self):
        # sin apagar las claves foráneas, reconstruir la tabla daría error
        with closing(sqlite3.connect(database.DB_PATH)) as conexion:
            with conexion:
                conexion.execute("""
                    CREATE TABLE despachos (
                        id_despacho INTEGER PRIMARY KEY AUTOINCREMENT,
                        id_solicitud INTEGER NOT NULL,
                        id_encargado INTEGER NOT NULL REFERENCES personal(id_personal),
                        fecha_despacho TEXT NOT NULL, fecha_recepcion TEXT, estado TEXT NOT NULL
                    )
                """)
                conexion.execute(
                    "INSERT INTO despachos (id_solicitud, id_encargado, fecha_despacho, estado) "
                    "VALUES (1, 1, '2026-11-20', 'EN_TRANSITO')"
                )

        inicializar_bd()

        self.assertEqual(consultar("SELECT COUNT(*) FROM personal")[0][0], 2)
        # el despacho sigue siendo de Luis
        fila = consultar(
            "SELECT p.nombre FROM despachos d JOIN personal p ON p.id_personal = d.id_encargado"
        )
        self.assertEqual([f["nombre"] for f in fila], ["Luis"])


if __name__ == "__main__":
    unittest.main()
