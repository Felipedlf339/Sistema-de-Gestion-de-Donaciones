"""Pruebas del aviso de unidad nueva y del acceso al WebSocket /ws/stock"""

from starlette.websockets import WebSocketDisconnect

from gestion_donaciones import avisos
from gestion_donaciones.modelos import Donante, FactorRh, GrupoSanguineo
from gestion_donaciones.modelos.enums import EstadoElegibilidad
from gestion_donaciones.registro_donantes import RegistroDonantes
from gestion_donaciones.rutas import permisos
from main import app
from tests import test_despacho_tiempo_real as tiempo_real
from tests import test_inicio_sesion as sesion
from tests.datos import consultar

ATENCION = {**tiempo_real.ENCARGADO, "cargo": "ATENCION_DONANTE"}


class TestAvisoUnidadNueva(tiempo_real.PruebaTiempoReal):

    def setUp(self):
        super().setUp()
        donante = Donante("12345678-5", "Ana", GrupoSanguineo.O, FactorRh.POSITIVO, correo="ana@correo.cl")
        donante.estado_elegibilidad = EstadoElegibilidad.APTO
        self.assertEqual(RegistroDonantes().registrar(donante), [])

    def donar(self, run="12345678-5"):
        app.dependency_overrides[permisos.obtener_usuario] = lambda: ATENCION
        return self.cliente.post("/donaciones/registrar", json={"id_donante": run, "tipo_donacion": "SANGRE"})

    def test_otra_sesion_recibe_la_unidad_de_la_donacion(self):
        with self.cliente.websocket_connect("/ws/stock") as otra_sesion:
            respuesta = self.donar()
            mensaje, demora = tiempo_real.recibir(otra_sesion)

        self.assertEqual(respuesta.status_code, 200)
        self.assertIsNotNone(mensaje, "la otra sesión no recibió ningún aviso")
        self.assertLess(demora, tiempo_real.LIMITE)
        unidad = consultar("SELECT * FROM unidades")[0]
        self.assertEqual(mensaje, {
            "evento": "unidad_nueva",
            "id_unidad": unidad["id_unidad"],
            "componente": "SANGRE",
            "grupo_sanguineo": "O+",
            "caducidad": unidad["fecha_caducidad"],
        })

    def test_si_la_donacion_se_rechaza_no_se_avisa(self):
        with self.cliente.websocket_connect("/ws/stock") as otra_sesion:
            respuesta = self.donar(run="11111111-1")
            mensaje, _ = tiempo_real.recibir(otra_sesion, segundos=0.5)

        self.assertEqual(respuesta.status_code, 404)
        self.assertIsNone(mensaje)

    def test_la_pantalla_vuelve_a_pedir_el_stock(self):
        html = self.cliente.get("/stock").text

        # al conectarse (o reconectarse) y al llegar un aviso
        self.assertEqual(html.count("recargarStock();"), 2)
        # la fila ya no se arma con texto sin escapar ni sin su número de unidad
        self.assertNotIn("NUEVA", html)


class TestAccesoAlWebSocket(sesion.PruebaConSesion):

    def comprobar_rechazado(self, cliente):
        with self.assertRaises(WebSocketDisconnect):
            with cliente.websocket_connect("/ws/stock"):
                pass
        self.assertEqual(avisos.clientes_conectados, [])

    def test_sin_sesion_no_se_conecta(self):
        self.comprobar_rechazado(self.cliente_nuevo())

    def test_un_cargo_que_no_ve_el_stock_no_se_conecta(self):
        self.comprobar_rechazado(self.iniciar_sesion(sesion.ATENCION))

    def test_con_sesion_y_cargo_autorizado_se_conecta(self):
        for usuario in (sesion.INVENTARIO, sesion.RECEPCION, sesion.CLINICO):
            with self.subTest(usuario=usuario[0]):
                with self.iniciar_sesion(usuario).websocket_connect("/ws/stock"):
                    self.assertEqual(len(avisos.clientes_conectados), 1)

    def test_despues_de_cerrar_sesion_no_se_conecta(self):
        cliente = self.iniciar_sesion(sesion.INVENTARIO)
        cliente.post("/logout")

        self.comprobar_rechazado(cliente)
