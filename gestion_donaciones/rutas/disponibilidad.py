from datetime import datetime
from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from gestion_donaciones.caducidad import fecha_de_hoy, marcar_unidades_caducadas
from gestion_donaciones.database import ID_MAXIMO, obtener_conexion
from gestion_donaciones.modelos import EstadoSolicitud, SolicitudStock
from gestion_donaciones.rutas.permisos import CENTRO_MEDICO, obtener_usuario

router = APIRouter()
templates = Jinja2Templates(directory="templates")


def _obtener_unidades_disponibles(
    conexion,
    tipo: str | None = None,
    grupo: str | None = None,
    rh: str | None = None,
    vence_antes_de: str | None = None,
):
    # las vencidas no se pueden usar: pasan a CADUCADA y no se muestran
    marcar_unidades_caducadas(conexion)

    cursor = conexion.cursor()
    query = "SELECT * FROM unidades WHERE LOWER(estado) = 'disponible' AND fecha_caducidad >= ?"
    parametros = [fecha_de_hoy()]

    if tipo:
        # la pantalla envía "Sangre" y la base guarda "SANGRE"
        query += " AND tipo_componente = ? COLLATE NOCASE"
        parametros.append(tipo)

    if grupo and rh:
        query += " AND tipo_sangre = ?"
        parametros.append(f"{grupo}{rh}")
    elif grupo:
        # con "A" se buscan A+ y A- (no AB); si ya trae el signo se busca tal cual
        query += " AND tipo_sangre IN (?, ?, ?)"
        parametros.extend([grupo, f"{grupo}+", f"{grupo}-"])
    elif rh:
        query += " AND tipo_sangre LIKE ?"
        parametros.append(f"%{rh}")

    if vence_antes_de:
        query += " AND fecha_caducidad <= ?"
        parametros.append(vence_antes_de)

    cursor.execute(query, parametros)
    return cursor.fetchall()


def _resolver_id_centro_medico(usuario, conexion):
    """Centro médico del usuario en sesión, o None si no pertenece a uno (ej. el encargado)."""
    if not usuario or usuario.get("cargo") not in CENTRO_MEDICO:
        return None

    if usuario.get("id_centro_medico"):
        return usuario["id_centro_medico"]

    fila = conexion.execute(
        "SELECT id_centro_medico FROM centros_medicos WHERE nombre = ?",
        (usuario.get("centro_medico"),),
    ).fetchone()
    return fila["id_centro_medico"] if fila else None


def _obtener_solicitudes_centro(conexion, id_centro_medico: int):
    """Obtiene las solicitudes del centro médico ordenadas de más reciente a más antigua."""
    cursor = conexion.cursor()
    cursor.execute(
        """
        SELECT id_solicitud, tipo_hemoderivado, grupo_sanguineo, cantidad, fecha_solicitud, estado
        FROM solicitudes
        WHERE id_centro_medico = ?
        ORDER BY fecha_solicitud DESC, id_solicitud DESC
        """,
        (id_centro_medico,),
    )
    return cursor.fetchall()


@router.get("/stock", response_class=HTMLResponse)
def consultar_disponibilidad(
    request: Request,
    tipo: str = Query(None),
    grupo: str = Query(None),
    rh: str = Query(None),
    vence_antes_de: str = Query(None),
    registrada: int = Query(None, ge=1, le=ID_MAXIMO),
    usuario=Depends(obtener_usuario),
):
    conexion = obtener_conexion()
    unidades_db = _obtener_unidades_disponibles(conexion, tipo, grupo, rh, vence_antes_de)
    id_centro_medico = _resolver_id_centro_medico(usuario, conexion)
    solicitudes_db = _obtener_solicitudes_centro(conexion, id_centro_medico)
    conexion.close()

    # registrada es la solicitud recién enviada (ver solicitar_stock); solo si es de su centro
    mensaje_exito = None
    for solicitud in solicitudes_db:
        if solicitud["id_solicitud"] == registrada:
            mensaje_exito = (
                f"Solicitud registrada en estado Pendiente: {solicitud['cantidad']} unidad(es) de "
                f"{solicitud['tipo_hemoderivado']} ({solicitud['grupo_sanguineo']})."
            )

    return templates.TemplateResponse(
        request=request,
        name="disponibilidad.html",
        context={
            "request": request,
            "unidades": unidades_db,
            "solicitudes": solicitudes_db,
            "es_centro_medico": id_centro_medico is not None,
            "mensaje_exito": mensaje_exito,
        },
    )


@router.post("/stock/solicitar", response_class=HTMLResponse)
def solicitar_stock(
    request: Request,
    tipo_hemoderivado: str = Form(""),
    grupo_sanguineo: str = Form(""),
    cantidad: str = Form(""),
    usuario=Depends(obtener_usuario),
):
    tipo_limpio = (tipo_hemoderivado or "").strip()
    grupo_limpio = (grupo_sanguineo or "").strip()
    cantidad_texto = (cantidad or "").strip()

    conexion = obtener_conexion()
    id_centro_medico = _resolver_id_centro_medico(usuario, conexion)
    if id_centro_medico is None:
        conexion.close()
        raise HTTPException(status_code=403, detail="Su usuario no está asociado a un centro médico.")

    def _responder_error(mensaje: str):
        unidades_db = _obtener_unidades_disponibles(conexion)
        solicitudes_db = _obtener_solicitudes_centro(conexion, id_centro_medico)
        conexion.close()
        return templates.TemplateResponse(
            request=request,
            name="disponibilidad.html",
            status_code=400,
            context={
                "request": request,
                "unidades": unidades_db,
                "solicitudes": solicitudes_db,
                "es_centro_medico": True,
                "mensaje_error": mensaje,
                "form_tipo": tipo_limpio,
                "form_grupo": grupo_limpio,
                "form_cantidad": cantidad_texto,
            },
        )

    if not tipo_limpio:
        return _responder_error("Debe seleccionar el tipo de hemoderivado.")

    if not grupo_limpio:
        return _responder_error("Debe seleccionar el grupo sanguíneo.")

    if not cantidad_texto:
        return _responder_error("Debe ingresar una cantidad válida mayor a 0.")

    try:
        cantidad_int = int(cantidad_texto)
    except ValueError:
        return _responder_error("La cantidad debe ser un número entero mayor a 0.")

    if cantidad_int <= 0:
        return _responder_error("La cantidad solicitada debe ser mayor a 0.")

    cursor = conexion.cursor()
    cursor.execute(
        """
        SELECT COUNT(*) AS total
        FROM unidades
        WHERE LOWER(estado) = 'disponible'
          AND tipo_componente = ? COLLATE NOCASE
          AND tipo_sangre = ?
          AND fecha_caducidad >= ?
        """,
        (tipo_limpio, grupo_limpio, fecha_de_hoy()),
    )
    disponibles = cursor.fetchone()["total"]

    if cantidad_int > disponibles:
        return _responder_error(
            f"Stock insuficiente: solo hay {disponibles} disponibles de {tipo_limpio} ({grupo_limpio})."
        )

    solicitud = SolicitudStock(
        id_centro_medico=id_centro_medico,
        tipo_hemoderivado=tipo_limpio,
        grupo_sanguineo=grupo_limpio,
        cantidad=cantidad_int,
        fecha_solicitud=datetime.now(),
        estado=EstadoSolicitud.PENDIENTE,
    )

    with conexion:
        cursor.execute(
            """
            INSERT INTO solicitudes (
                id_centro_medico,
                tipo_hemoderivado,
                grupo_sanguineo,
                cantidad,
                fecha_solicitud,
                estado
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                solicitud.id_centro_medico,
                solicitud.tipo_hemoderivado,
                solicitud.grupo_sanguineo,
                solicitud.cantidad,
                solicitud.fecha_solicitud.isoformat(timespec="seconds"),
                solicitud.estado.value,
            ),
        )

    id_solicitud = cursor.lastrowid
    conexion.close()

    # se redirige para que recargar la página no envíe otra vez la solicitud
    return RedirectResponse(f"/stock?registrada={id_solicitud}", status_code=303)
