"""Pruebas de la pantalla de stock: filtros, unidades vencidas y solicitud por cargo"""

import re
import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from gestion_donaciones import database
from gestion_donaciones.database import inicializar_bd, obtener_conexion
from gestion_donaciones.rutas import permisos
from main import app
from tests.datos import consultar, crear_solicitud, crear_unidad

HOY = date.today()
ENCARGADO = {"id_personal": 1, "run": "16666666-K", "nombre": "Encargado",
             "cargo": "ENCARGADO_INVENTARIO", "nombre_cargo": "Encargado de inventario",
             "id_centro_medico": None, "centro_medico": None}
MEDICO = {"id_personal": 2, "run": "18888888-7", "nombre": "Médica",
          "cargo": "RESPONSABLE_RECEPCION", "nombre_cargo": "Responsable de recepción",
          "id_centro_medico": 2, "centro_medico": "Clínica"}


class PruebaStock(unittest.TestCase):

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        parche = patch.object(database, "DB_PATH", Path(carpeta.name) / "prueba.db")
        parche.start()
        self.addCleanup(parche.stop)
        inicializar_bd()
        with closing(obtener_conexion()) as conexion:
            with conexion:
                conexion.executemany(
                    "INSERT INTO centros_medicos (id_centro_medico, nombre) VALUES (?, ?)",
                    [(1, "Hospital"), (2, "Clínica")],
                )
        self.entrar_como(MEDICO)
        self.addCleanup(app.dependency_overrides.clear)
        self.cliente = TestClient(app)

    def entrar_como(self, usuario):
        app.dependency_overrides[permisos.obtener_usuario] = lambda: usuario

    def ids_en_stock(self, **filtros):
        html = self.cliente.get("/stock", params=filtros).text
        return [int(i) for i in re.findall(r"<strong>(\d+)</strong>", html)]

    def solicitar(self, tipo="Sangre", grupo="A+", cantidad="1", **opciones):
        return self.cliente.post(
            "/stock/solicitar",
            data={"tipo_hemoderivado": tipo, "grupo_sanguineo": grupo, "cantidad": cantidad},
            **opciones,
        )


class TestFiltros(PruebaStock):

    def test_componente_no_distingue_mayusculas(self):
        sangre = crear_unidad(HOY + timedelta(days=10))
        crear_unidad(HOY + timedelta(days=3), componente="PLAQUETAS")

        self.assertEqual(self.ids_en_stock(tipo="Sangre"), [sangre])

    def test_grupo_a_no_trae_ab(self):
        positivo = crear_unidad(HOY + timedelta(days=10), tipo_sangre="A+")
        negativo = crear_unidad(HOY + timedelta(days=10), tipo_sangre="A-")
        crear_unidad(HOY + timedelta(days=10), tipo_sangre="AB+")

        self.assertEqual(self.ids_en_stock(grupo="A"), [positivo, negativo])
        self.assertEqual(self.ids_en_stock(grupo="A+"), [positivo])
        self.assertEqual(self.ids_en_stock(grupo="A", rh="-"), [negativo])

    def test_vence_antes_de_usa_el_nombre_del_campo_de_la_pantalla(self):
        pronto = crear_unidad(HOY + timedelta(days=2))
        crear_unidad(HOY + timedelta(days=30))
        html = self.cliente.get("/stock").text
        campo = re.search(r'<input type="text"\s+name="(\w+)"\s+id="caducidad"', html).group(1)

        limite = (HOY + timedelta(days=5)).isoformat()
        self.assertEqual(self.ids_en_stock(**{campo: limite}), [pronto])


class TestUnidadesVencidas(PruebaStock):

    def test_no_se_muestran_y_quedan_caducadas(self):
        vencida = crear_unidad(HOY - timedelta(days=1))
        vence_hoy = crear_unidad(HOY)

        self.assertEqual(self.ids_en_stock(), [vence_hoy])
        estados = dict(tuple(f) for f in consultar("SELECT id_unidad, estado FROM unidades"))
        self.assertEqual(estados, {vencida: "CADUCADA", vence_hoy: "DISPONIBLE"})

    def test_las_que_no_estaban_disponibles_conservan_su_estado(self):
        entregada = crear_unidad(HOY - timedelta(days=1), estado="ENTREGADA")

        self.ids_en_stock()

        self.assertEqual(
            consultar("SELECT estado FROM unidades WHERE id_unidad = ?", (entregada,))[0][0], "ENTREGADA"
        )

    def test_se_marcan_al_arrancar_el_servidor(self):
        crear_unidad(HOY - timedelta(days=1))

        with TestClient(app):
            pass

        self.assertEqual(consultar("SELECT estado FROM unidades")[0][0], "CADUCADA")

    def test_no_cuentan_para_una_solicitud(self):
        crear_unidad(HOY - timedelta(days=1))
        crear_unidad(HOY + timedelta(days=5))

        respuesta = self.solicitar(cantidad="2")

        self.assertEqual(respuesta.status_code, 400)
        self.assertIn("solo hay 1 disponibles", respuesta.text)


class TestSolicitar(PruebaStock):

    def test_con_los_valores_de_la_pantalla_y_de_la_base(self):
        crear_unidad(HOY + timedelta(days=10), componente="SANGRE")

        respuesta = self.solicitar(tipo="Sangre")

        self.assertEqual(respuesta.status_code, 200)
        self.assertIn("Solicitud registrada en estado Pendiente: 1 unidad(es) de Sangre (A+).", respuesta.text)
        self.assertEqual(consultar("SELECT id_centro_medico FROM solicitudes")[0][0], 2)

    def test_redirige_para_no_reenviar_al_recargar(self):
        crear_unidad(HOY + timedelta(days=10))

        respuesta = self.solicitar(follow_redirects=False)

        self.assertEqual(respuesta.status_code, 303)
        destino = respuesta.headers["location"]
        self.cliente.get(destino)
        self.cliente.get(destino)
        self.assertEqual(consultar("SELECT COUNT(*) FROM solicitudes")[0][0], 1)

    def test_el_aviso_es_solo_de_solicitudes_del_propio_centro(self):
        ajena = crear_solicitud(id_centro=1)

        html = self.cliente.get(f"/stock?registrada={ajena}").text

        self.assertNotIn("Solicitud registrada", html)

    def test_medico_sin_centro_recibe_403(self):
        crear_unidad(HOY + timedelta(days=10))
        self.entrar_como({**MEDICO, "id_centro_medico": None, "centro_medico": None})

        self.assertEqual(self.solicitar().status_code, 403)
        self.assertEqual(consultar("SELECT COUNT(*) FROM solicitudes")[0][0], 0)


class TestPantallaSegunCargo(PruebaStock):

    def test_el_encargado_no_ve_formulario_ni_solicitudes(self):
        crear_solicitud(id_centro=1)
        self.entrar_como(ENCARGADO)

        html = self.cliente.get("/stock").text

        self.assertNotIn('id="form-solicitud-stock"', html)
        self.assertNotIn('id="tabla-solicitudes"', html)
        self.assertNotIn("2026-11-20T10:00:00", html)

    def test_el_medico_ve_el_formulario_y_solo_lo_de_su_centro(self):
        crear_solicitud(id_centro=1, grupo="B-", cantidad=77)
        crear_solicitud(id_centro=2, grupo="O-", cantidad=88)

        html = self.cliente.get("/stock").text

        self.assertIn('id="form-solicitud-stock"', html)
        self.assertIn("<td>88</td>", html)
        self.assertNotIn("<td>77</td>", html)


if __name__ == "__main__":
    unittest.main()
