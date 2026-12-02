"""Pruebas del despacho con selección manual: unidades correctas, sesión y números de id"""

import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from gestion_donaciones import database
from gestion_donaciones.database import ID_MAXIMO, inicializar_bd, obtener_conexion
from gestion_donaciones.rutas import despachos, permisos
from main import app
from tests.datos import consultar, crear_encargado, crear_solicitud, crear_unidad

HOY = date.today()
ENCARGADO = {"id_personal": 1, "run": "16666666-K", "nombre": "Encargado",
             "cargo": "ENCARGADO_INVENTARIO", "nombre_cargo": "Encargado de inventario",
             "id_centro_medico": None, "centro_medico": None}
MEDICO = {**ENCARGADO, "id_personal": 2, "run": "18888888-7", "cargo": "RESPONSABLE_RECEPCION",
          "id_centro_medico": 1, "centro_medico": "Hospital"}


class PruebaDespachoManual(unittest.TestCase):

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        parche = patch.object(database, "DB_PATH", Path(carpeta.name) / "prueba.db")
        parche.start()
        self.addCleanup(parche.stop)
        inicializar_bd()
        crear_encargado()
        self.entrar_como(ENCARGADO)
        self.addCleanup(app.dependency_overrides.clear)
        self.cliente = TestClient(app)

    def entrar_como(self, usuario):
        app.dependency_overrides[permisos.obtener_usuario] = lambda: usuario

    def despachar(self, id_solicitud, ids_unidades):
        return self.cliente.post(
            "/despachos/nuevo", json={"id_solicitud": id_solicitud, "ids_unidades": ids_unidades}
        )

    def comprobar_sin_cambios(self):
        self.assertEqual(consultar("SELECT COUNT(*) FROM despachos")[0][0], 0)
        self.assertEqual(consultar("SELECT DISTINCT estado FROM solicitudes")[0][0], "PENDIENTE")
        self.assertEqual(consultar("SELECT COUNT(*) FROM unidades WHERE estado <> 'DISPONIBLE'")[0][0], 0)


class TestUnidadesElegidas(PruebaDespachoManual):

    def test_rechaza_unidades_que_no_sirven(self):
        solicitud = crear_solicitud(cantidad=2, tipo="Sangre", grupo="A+")
        buena = crear_unidad(HOY + timedelta(days=10))
        casos = [
            (crear_unidad(HOY + timedelta(days=3), componente="PLAQUETAS"), "componente"),
            (crear_unidad(HOY + timedelta(days=10), tipo_sangre="B+"), "grupo"),
            (crear_unidad(HOY - timedelta(days=1)), "vencida"),
            (9999, "no existe"),
        ]
        for mala, motivo in casos:
            with self.subTest(motivo=motivo):
                respuesta = self.despachar(solicitud, [buena, mala])

                self.assertEqual(respuesta.status_code, 400)
                self.assertIn(f"#{mala}", respuesta.json()["detail"])
                self.assertIn(motivo, respuesta.json()["detail"])
                self.comprobar_sin_cambios()

    def test_acepta_las_correctas_aunque_cambien_las_mayusculas(self):
        solicitud = crear_solicitud(cantidad=2, tipo="Sangre")
        unidades = [crear_unidad(HOY), crear_unidad(HOY + timedelta(days=10))]

        self.assertEqual(self.despachar(solicitud, unidades).status_code, 200)
        self.assertEqual(
            [f[0] for f in consultar("SELECT estado FROM unidades")], ["RESERVADA", "RESERVADA"]
        )


class TestSesionSinId(PruebaDespachoManual):

    def test_despacho_automatico_responde_401(self):
        solicitud = crear_solicitud()
        crear_unidad(HOY + timedelta(days=10))
        self.entrar_como({**ENCARGADO, "id_personal": None})

        respuesta = self.cliente.post(f"/despachos/solicitudes/{solicitud}/despachar")

        self.assertEqual(respuesta.status_code, 401)
        self.comprobar_sin_cambios()


class TestFechaLocal(PruebaDespachoManual):

    def test_se_usa_el_dia_local_y_no_el_de_sqlite(self):
        # entre las 21:00 y las 24:00 en Chile, date('now') de SQLite ya es el día siguiente
        ayer_para_sqlite = (HOY - timedelta(days=5)).isoformat()
        crear_unidad(ayer_para_sqlite)

        with patch.object(despachos, "fecha_de_hoy", return_value=ayer_para_sqlite):
            unidades = despachos.obtener_unidades_disponibles("Sangre", "A+")

        self.assertEqual(len(unidades), 1)


class TestNumerosEnormes(PruebaDespachoManual):

    def test_no_dan_error_500(self):
        enorme = ID_MAXIMO + 1
        solicitud = crear_solicitud()
        respuestas = [
            self.cliente.get(f"/despachos/nuevo?solicitud={enorme}"),
            self.cliente.get(f"/despachos/solicitudes/{enorme}/unidades-disponibles"),
            self.cliente.post(f"/despachos/solicitudes/{enorme}/despachar"),
            self.despachar(enorme, [1]),
            self.despachar(solicitud, [enorme]),
            self.despachar(solicitud, [-enorme - 1]),
        ]
        with closing(obtener_conexion()) as conexion:
            with conexion:
                conexion.execute("INSERT INTO centros_medicos (id_centro_medico, nombre) VALUES (1, 'Hospital')")
                conexion.execute(
                    "INSERT INTO personal (id_personal, run, nombre, cargo, id_centro_medico, contrasena_hash) "
                    "VALUES (2, '18888888-7', 'Médica', 'RESPONSABLE_RECEPCION', 1, 'x')"
                )
        self.entrar_como(MEDICO)
        respuestas.append(self.cliente.post(f"/despachos/recepcion/{enorme}/confirmar"))
        respuestas.append(self.cliente.get(f"/stock?registrada={enorme}"))

        for respuesta in respuestas:
            with self.subTest(url=str(respuesta.url)):
                self.assertIn(respuesta.status_code, (400, 422))

    def test_el_mayor_numero_posible_responde_404(self):
        self.assertEqual(self.cliente.get(f"/despachos/nuevo?solicitud={ID_MAXIMO}").status_code, 404)


if __name__ == "__main__":
    unittest.main()
