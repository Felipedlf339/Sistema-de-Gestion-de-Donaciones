"""Pruebas del aviso en tiempo real al despachar: WebSocket /ws/stock y pantalla de stock."""

import tempfile
import threading
import time
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from gestion_donaciones import database, avisos
from gestion_donaciones.database import inicializar_bd, obtener_conexion
from gestion_donaciones.rutas import permisos
from main import app
from tests.datos import crear_encargado

ENCARGADO = {"id_personal": 1, "run": "16666666-K", "nombre": "Encargado de prueba",
             "cargo": "ENCARGADO_INVENTARIO", "nombre_cargo": "Encargado de inventario",
             "centro_medico": None}
LIMITE = 2   # RNF05: la otra sesión debe enterarse en menos de 2 segundos


def recibir(websocket, segundos=LIMITE):
    """Espera un mensaje a lo más 'segundos'; devuelve (mensaje o None, lo que demoró)"""
    resultado = []
    inicio = time.monotonic()

    def esperar():
        try:
            resultado.append(websocket.receive_json())
        except Exception:
            pass    # la conexión se cerró sin que llegara nada

    hilo = threading.Thread(target=esperar, daemon=True)
    hilo.start()
    hilo.join(segundos)
    return (resultado[0] if resultado else None), time.monotonic() - inicio


class PruebaTiempoReal(unittest.TestCase):

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        parche = patch.object(database, "DB_PATH", Path(carpeta.name) / "prueba.db")
        parche.start()
        self.addCleanup(parche.stop)
        inicializar_bd()
        crear_encargado(ENCARGADO["id_personal"])
        app.dependency_overrides[permisos.obtener_usuario] = lambda: ENCARGADO
        self.addCleanup(app.dependency_overrides.clear)
        self.cliente = TestClient(app)
        self.cliente.__enter__()
        self.addCleanup(self.cliente.__exit__, None, None, None)

    def crear_unidad(self, dias, tipo_sangre="O+"):
        with closing(obtener_conexion()) as conexion:
            with conexion:
                return conexion.execute(
                    "INSERT INTO unidades (id_donacion, tipo_componente, tipo_sangre, "
                    "fecha_extraccion, fecha_caducidad, estado) "
                    "VALUES (1, 'SANGRE', ?, '2026-10-01', ?, 'DISPONIBLE')",
                    (tipo_sangre, str(date.today() + timedelta(days=dias))),
                ).lastrowid

    def crear_solicitud(self, cantidad=1, grupo="O+"):
        with closing(obtener_conexion()) as conexion:
            with conexion:
                return conexion.execute(
                    "INSERT INTO solicitudes (id_centro_medico, tipo_hemoderivado, grupo_sanguineo, "
                    "cantidad, fecha_solicitud, estado) "
                    "VALUES (1, 'Sangre', ?, ?, '2026-10-30T10:00:00', 'PENDIENTE')",
                    (grupo, cantidad),
                ).lastrowid

    def despachar(self, id_solicitud):
        return self.cliente.post(f"/despachos/solicitudes/{id_solicitud}/despachar")


class TestAvisoAlDespachar(PruebaTiempoReal):

    def test_la_ruta_del_websocket_sigue_en_main(self):
        rutas = [getattr(ruta, "path", None) for ruta in app.routes]
        self.assertIn("/ws/stock", rutas)

    def test_otra_sesion_recibe_las_unidades_despachadas_antes_de_2_segundos(self):
        u1 = self.crear_unidad(dias=5)
        u2 = self.crear_unidad(dias=10)
        self.crear_unidad(dias=30)
        solicitud = self.crear_solicitud(cantidad=2)

        with self.cliente.websocket_connect("/ws/stock") as otra_sesion:
            respuesta = self.despachar(solicitud)
            mensaje, demora = recibir(otra_sesion)

        self.assertEqual(respuesta.status_code, 200)
        self.assertIsNotNone(mensaje, "la otra sesión no recibió ningún aviso")
        self.assertLess(demora, LIMITE)
        self.assertEqual(mensaje["evento"], "despacho")
        self.assertEqual(mensaje["ids_unidades"], [u1, u2])
        self.assertEqual(mensaje["id_despacho"], respuesta.json()["id_despacho"])

    def test_todas_las_sesiones_abiertas_reciben_el_aviso(self):
        self.crear_unidad(dias=5)
        solicitud = self.crear_solicitud(cantidad=1)

        with self.cliente.websocket_connect("/ws/stock") as a, \
                self.cliente.websocket_connect("/ws/stock") as b:
            self.despachar(solicitud)
            mensaje_a, _ = recibir(a)
            mensaje_b, _ = recibir(b)

        self.assertIsNotNone(mensaje_a)
        self.assertEqual(mensaje_a, mensaje_b)

    def test_si_no_alcanza_el_stock_no_se_avisa_nada(self):
        self.crear_unidad(dias=5)
        solicitud = self.crear_solicitud(cantidad=3)

        with self.cliente.websocket_connect("/ws/stock") as otra_sesion:
            respuesta = self.despachar(solicitud)
            mensaje, _ = recibir(otra_sesion, segundos=0.5)

        self.assertEqual(respuesta.status_code, 409)
        self.assertIsNone(mensaje)

    def test_el_despacho_funciona_aunque_no_haya_nadie_conectado(self):
        self.crear_unidad(dias=5)
        solicitud = self.crear_solicitud(cantidad=1)
        self.assertEqual(avisos.clientes_conectados, [])

        self.assertEqual(self.despachar(solicitud).status_code, 200)

    def test_una_sesion_caida_no_impide_despachar_ni_avisar_a_las_otras(self):
        class SesionCaida:
            async def send_json(self, datos):
                raise RuntimeError("conexión cerrada")

        caida = SesionCaida()
        avisos.clientes_conectados.append(caida)
        self.addCleanup(lambda: caida in avisos.clientes_conectados and avisos.clientes_conectados.remove(caida))
        self.crear_unidad(dias=5)
        solicitud = self.crear_solicitud(cantidad=1)

        with self.cliente.websocket_connect("/ws/stock") as sana:
            respuesta = self.despachar(solicitud)
            mensaje, _ = recibir(sana)

        self.assertEqual(respuesta.status_code, 200)
        self.assertIsNotNone(mensaje)
        self.assertNotIn(caida, avisos.clientes_conectados)

    def test_el_despacho_manual_tambien_avisa(self):
        u1 = self.crear_unidad(dias=5)
        solicitud = self.crear_solicitud(cantidad=1)

        with self.cliente.websocket_connect("/ws/stock") as otra_sesion:
            respuesta = self.cliente.post(
                "/despachos/nuevo", json={"id_solicitud": solicitud, "ids_unidades": [u1]}
            )
            mensaje, _ = recibir(otra_sesion)

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(mensaje["ids_unidades"], [u1])


class TestPantallaDeStock(PruebaTiempoReal):

    def test_la_pagina_se_conecta_a_la_direccion_de_donde_se_abrio(self):
        html = self.cliente.get("/stock").text

        self.assertIn("/ws/stock", html)
        self.assertIn("location.host", html)
        self.assertNotIn("127.0.0.1:8000", html)

    def test_la_pagina_sabe_quitar_unidades_despachadas(self):
        html = self.cliente.get("/stock").text

        self.assertIn('evento === "despacho"', html)
        self.assertIn("quitarUnidades", html)

    def test_la_unidad_despachada_deja_de_estar_en_el_stock(self):
        unidad = self.crear_unidad(dias=5)
        solicitud = self.crear_solicitud(cantidad=1)
        self.assertIn(f"<strong>{unidad}</strong>", self.cliente.get("/stock").text)

        self.despachar(solicitud)

        self.assertNotIn(f"<strong>{unidad}</strong>", self.cliente.get("/stock").text)


if __name__ == "__main__":
    unittest.main()