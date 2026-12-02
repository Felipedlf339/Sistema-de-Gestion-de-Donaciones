"""Pruebas de los datos de ejemplo: ejecutar poblar.py dos veces no cambia nada"""

import contextlib
import io
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import poblar
from gestion_donaciones import database
from gestion_donaciones.database import inicializar_bd
from gestion_donaciones.despacho_solicitudes import despachar_solicitud
from gestion_donaciones.modelos.enums import EstadoElegibilidad
from gestion_donaciones.registro_donantes import RegistroDonantes
from tests.datos import consultar

TABLAS = ["donantes", "personal", "centros_medicos", "unidades", "solicitudes"]


class TestPoblar(unittest.TestCase):

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        parche = patch.object(database, "DB_PATH", Path(carpeta.name) / "prueba.db")
        parche.start()
        self.addCleanup(parche.stop)
        self.poblar()

    def poblar(self):
        with contextlib.redirect_stdout(io.StringIO()):
            inicializar_bd()
            poblar.insertar_personal_prueba()
            poblar.insertar_datos_prueba()

    def totales(self):
        return {tabla: consultar(f"SELECT COUNT(*) FROM {tabla}")[0][0] for tabla in TABLAS}

    def test_dos_veces_no_duplica(self):
        antes = self.totales()
        self.poblar()
        self.assertEqual(self.totales(), antes)
        self.assertEqual(antes["unidades"], 11)

    def test_dos_veces_conserva_id_y_estado_del_donante(self):
        registro = RegistroDonantes()
        id_antes = registro.buscar_por_run("12345678-5").id_donante
        registro.actualizar_elegibilidad("12345678-5", EstadoElegibilidad.DIFERIDO_TEMPORAL, "tatuaje")

        self.poblar()

        donante = registro.buscar_por_run("12345678-5")
        self.assertEqual(donante.id_donante, id_antes)
        self.assertEqual(donante.estado_elegibilidad, EstadoElegibilidad.DIFERIDO_TEMPORAL)

    def test_las_unidades_no_chocan_con_donaciones_reales(self):
        self.assertEqual(consultar("SELECT COUNT(*) FROM unidades WHERE id_donacion IS NOT NULL")[0][0], 0)

    def test_las_unidades_estan_vigentes(self):
        menor = consultar("SELECT MIN(fecha_caducidad) FROM unidades")[0][0]
        self.assertGreaterEqual(menor, date.today().isoformat())

    def test_las_solicitudes_de_ejemplo_se_pueden_despachar(self):
        encargado = consultar("SELECT id_personal FROM personal WHERE cargo = 'ENCARGADO_INVENTARIO'")[0][0]
        pendientes = consultar("SELECT id_solicitud FROM solicitudes WHERE estado = 'PENDIENTE'")
        self.assertEqual(len(pendientes), 3)
        for fila in pendientes:
            despachar_solicitud(fila["id_solicitud"], encargado)


if __name__ == "__main__":
    unittest.main()
