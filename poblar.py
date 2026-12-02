from datetime import date, timedelta

from gestion_donaciones.database import inicializar_bd, obtener_conexion
from gestion_donaciones.modelos import (
    CargoMedico,
    CargoPersonal,
    CentroMedico,
    PersonalCentroDonacion,
    PersonalCentroMedico,
)
from gestion_donaciones.registro_personal import RegistroPersonal

def insertar_personal_prueba():
    # usuarios para probar el inicio de sesión (HU-07); si ya existen no se duplican
    registro = RegistroPersonal()

    if registro.buscar_por_run("18.888.888-7") is None:
        centro = CentroMedico("Hospital Regional de Concepción", "San Martín 1436, Concepción")
        registro.registrar_centro_medico(centro)
        registro.registrar(
            PersonalCentroMedico("18.888.888-7", "Camila Rojas", CargoMedico.RESPONSABLE_RECEPCION, centro),
            "hospital123",
        )

    registro.registrar(
        PersonalCentroDonacion("15.555.555-6", "Isaac Castro", None, CargoPersonal.ATENCION_DONANTE),
        "donacion123",
    )
    registro.registrar(
        PersonalCentroDonacion("16.666.666-K", "Cristobal Araya", None, CargoPersonal.ENCARGADO_INVENTARIO),
        "inventario123",
    )
    print("Usuarios de prueba (RUN / contraseña):")
    print("  15.555.555-6 / donacion123   -> Personal de atención al donante")
    print("  16.666.666-K / inventario123 -> Encargado de inventario")
    print("  18.888.888-7 / hospital123   -> Responsable de recepción (centro médico)")


def dia(dias):
    # fecha de hoy más (o menos) esos días, así los datos nunca nacen vencidos
    return (date.today() + timedelta(days=dias)).isoformat()


def insertar_datos_prueba():
    conexion = obtener_conexion()
    cursor = conexion.cursor()

    donantes = [
        ("12345678-5", "Javiera Aravena Gutierrez", "A", "+", "APTO"),
        ("11111111-1", "Francisca Hidalgo", "O", "-", "DIFERIDO_TEMPORAL"),
        ("7654321-6", "Felipe de la Fuente", "AB", "+", "RECHAZADO_PERMANENTE")
    ]

    # si el donante ya existe se deja como está (conserva su id, sus donaciones y su estado)
    for run, nombre, grupo, rh, estado in donantes:
        cursor.execute("""
            INSERT INTO donantes (run, nombre, grupo_sanguineo, factor_rh, estado_elegibilidad)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (run) DO NOTHING
        """, (run, nombre, grupo, rh, estado))
    
    # valores iguales a los de los enums (SANGRE, DISPONIBLE...); hay varias unidades
    # para poder probar los despachos con las solicitudes de ejemplo
    # no vienen de una donación registrada, por eso van sin id_donacion
    # (tipo, grupo, día de extracción, día de caducidad, estado), los días contados desde hoy
    unidades = [
        ('SANGRE',    'A+',  -22, 20,  'DISPONIBLE'),
        ('SANGRE',    'A+',  -21, 21,  'DISPONIBLE'),
        ('SANGRE',    'A+',  -20, 22,  'DISPONIBLE'),
        ('PLAQUETAS', 'O+',  -2,  3,   'DISPONIBLE'),
        ('PLAQUETAS', 'O+',  -1,  4,   'DISPONIBLE'),
        ('PLASMA',    'O-',  -30, 335, 'DISPONIBLE'),
        ('SANGRE',    'B+',  -18, 24,  'DISPONIBLE'),
        ('SANGRE',    'B+',  -17, 25,  'DISPONIBLE'),
        ('SANGRE',    'B+',  -16, 26,  'DISPONIBLE'),
        ('SANGRE',    'B+',  -15, 27,  'DISPONIBLE'),
        ('SANGRE',    'AB+', -21, 21,  'UTILIZADA'),
    ]

    # solo si todavía no hay unidades, para no duplicarlas al ejecutar el script otra vez
    if cursor.execute("SELECT COUNT(*) FROM unidades").fetchone()[0] == 0:
        for tipo, grupo, extraccion, caducidad, estado in unidades:
            cursor.execute("""
                INSERT INTO unidades (tipo_componente, tipo_sangre, fecha_extraccion, fecha_caducidad, estado)
                VALUES (?, ?, ?, ?, ?)
            """, (tipo, grupo, dia(extraccion), dia(caducidad), estado))

    # cada centro se crea solo si no existe, para no duplicar el que ya creó el personal de prueba
    for nombre, direccion in [
        ("Hospital Regional de Concepción", "San Martín 1436"),
        ("Clínica Biobío", "Av. Jorge Alessandri 3515"),
    ]:
        if cursor.execute("SELECT 1 FROM centros_medicos WHERE nombre = ?", (nombre,)).fetchone() is None:
            cursor.execute("INSERT INTO centros_medicos (nombre, direccion) VALUES (?, ?)", (nombre, direccion))
    if cursor.execute("SELECT COUNT(*) FROM solicitudes").fetchone()[0] == 0:
        cursor.executemany(
            """
            INSERT INTO solicitudes
                (id_centro_medico, tipo_hemoderivado, grupo_sanguineo, cantidad, fecha_solicitud, estado)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (2, 'Plaquetas', 'O+', 2, '2026-11-20T14:30:00', 'PENDIENTE'),
                (1, 'Sangre', 'A+', 3, '2026-11-18T09:15:00', 'PENDIENTE'),
                (1, 'Plasma', 'O-', 1, '2026-11-15T16:00:00', 'ATENDIDA'),
                (2, 'Sangre', 'B+', 4, '2026-11-19T11:45:00', 'PENDIENTE'),
            ],
        )
        
    conexion.commit()
    conexion.close()
    print("¡Los 3 donantes de ejemplo y las unidades están cargados!")

if __name__ == "__main__":
    inicializar_bd()
    insertar_personal_prueba()   # primero: crea el Hospital Regional (centro 1) y a su personal
    insertar_datos_prueba()