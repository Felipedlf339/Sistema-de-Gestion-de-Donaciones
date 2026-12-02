from contextlib import closing
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from gestion_donaciones.avisos import avisar_unidades_despachadas
from gestion_donaciones.caducidad import fecha_de_hoy
from gestion_donaciones.database import ID_MAXIMO, obtener_conexion
from gestion_donaciones.despacho_solicitudes import (
    ErrorDespacho,
    SolicitudNoEncontrada,
    despachar_solicitud,
)
from gestion_donaciones.modelos.enums import EstadoDespacho, EstadoSolicitud, EstadoUnidad
from gestion_donaciones.reservas import ReservaFallidaError, procesar_reserva_solicitud
from gestion_donaciones.rutas.permisos import obtener_usuario

router = APIRouter(prefix="/despachos", tags=["Despachos"])
templates = Jinja2Templates(directory="templates")


def id_del_encargado(usuario):
    # id del usuario de la sesión, que queda como encargado del despacho
    if usuario.get("id_personal") is None:
        raise HTTPException(
            status_code=401,
            detail="Su sesión no es válida. Cierre sesión e inicie sesión nuevamente.",
        )
    return usuario["id_personal"]


def formatear_fecha(texto):
    try:
        return datetime.fromisoformat(texto).strftime("%d/%m/%Y %H:%M")
    except (TypeError, ValueError):
        return texto or ""


def obtener_solicitudes_pendientes():
    """Solicitudes PENDIENTES de todos los centros médicos, de la más antigua a la más reciente"""
    with closing(obtener_conexion()) as conexion:
        filas = conexion.execute(
            """
            SELECT s.id_solicitud, s.id_centro_medico, c.nombre AS centro_medico,
                   s.tipo_hemoderivado, s.grupo_sanguineo, s.cantidad, s.fecha_solicitud
            FROM solicitudes s
            LEFT JOIN centros_medicos c ON c.id_centro_medico = s.id_centro_medico
            WHERE UPPER(s.estado) = ?
            ORDER BY datetime(s.fecha_solicitud) ASC, s.id_solicitud ASC
            """,
            (EstadoSolicitud.PENDIENTE.value,),
        ).fetchall()

    return [
        {
            "id_solicitud": fila["id_solicitud"],
            "centro_medico": fila["centro_medico"] or f"Centro médico #{fila['id_centro_medico']}",
            "tipo": fila["tipo_hemoderivado"],
            "grupo_sanguineo": fila["grupo_sanguineo"],
            "cantidad": fila["cantidad"],
            "fecha": formatear_fecha(fila["fecha_solicitud"]),
        }
        for fila in filas
    ]


@router.get("/pendientes", response_class=HTMLResponse)
def ver_solicitudes_pendientes(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="solicitudes_pendientes.html",
        context={"solicitudes": obtener_solicitudes_pendientes()},
    )


@router.post("/solicitudes/{id_solicitud}/despachar")
def despachar(id_solicitud: int = Path(ge=1, le=ID_MAXIMO), usuario=Depends(obtener_usuario)):
    """Despacha la solicitud con las unidades que vencen antes (asignación automática)"""
    id_encargado = id_del_encargado(usuario)
    try:
        resultado = despachar_solicitud(id_solicitud, id_encargado)
    except SolicitudNoEncontrada as error:
        raise HTTPException(status_code=404, detail=str(error))
    except ErrorDespacho as error:  
        raise HTTPException(status_code=409, detail=str(error))

    avisar_unidades_despachadas(resultado.despacho.id_despacho, resultado.ids_unidades)

    return {
        "id_despacho": resultado.despacho.id_despacho,
        "id_solicitud": id_solicitud,
        "estado": resultado.despacho.estado.value,
        "unidades": resultado.ids_unidades,
    }


def obtener_solicitud(id_solicitud):
    with closing(obtener_conexion()) as c:
        return c.execute(
            """SELECT s.id_solicitud, s.id_centro_medico, c.nombre AS centro_medico,
                      s.tipo_hemoderivado, s.grupo_sanguineo, s.cantidad,
                      s.fecha_solicitud, s.estado
               FROM solicitudes s
               LEFT JOIN centros_medicos c ON c.id_centro_medico = s.id_centro_medico
               WHERE s.id_solicitud = ?""", (id_solicitud,)).fetchone()


def obtener_unidades_disponibles(tipo, grupo):
    """Unidades DISPONIBLES, no vencidas, del mismo componente y grupo; las que vencen antes primero"""
    with closing(obtener_conexion()) as c:
        filas = c.execute(
            """SELECT id_unidad, tipo_componente, tipo_sangre, fecha_extraccion, fecha_caducidad
               FROM unidades
               WHERE estado = ? AND UPPER(tipo_componente) = UPPER(?)
                 AND tipo_sangre = ? AND fecha_caducidad >= ?
               ORDER BY fecha_caducidad ASC, id_unidad ASC""",
            (EstadoUnidad.DISPONIBLE.value, tipo, grupo, fecha_de_hoy())).fetchall()
    return [
        {
            "id_unidad": f["id_unidad"],
            "tipo": f["tipo_componente"].capitalize(),
            "grupo_sanguineo": f["tipo_sangre"],
            "fecha_extraccion": datetime.fromisoformat(f["fecha_extraccion"]).strftime("%d/%m/%Y"),
            "fecha_caducidad": datetime.fromisoformat(f["fecha_caducidad"]).strftime("%d/%m/%Y"),
        }
        for f in filas
    ]


@router.get("/nuevo", response_class=HTMLResponse)
def ver_formulario_despacho(request: Request, solicitud: int = Query(ge=1, le=ID_MAXIMO)):
    s = obtener_solicitud(solicitud)
    if s is None or s["estado"].upper() != EstadoSolicitud.PENDIENTE.value:
        raise HTTPException(status_code=404, detail="La solicitud no existe o ya fue atendida.")
    datos = {
        "id_solicitud": s["id_solicitud"],
        "centro_medico": s["centro_medico"] or f"Centro médico #{s['id_centro_medico']}",
        "tipo": s["tipo_hemoderivado"],
        "grupo_sanguineo": s["grupo_sanguineo"],
        "cantidad": s["cantidad"],
        "fecha": formatear_fecha(s["fecha_solicitud"]),
    }
    return templates.TemplateResponse(
        request=request,
        name="despacho_nuevo.html",
        context={
            "solicitud": datos,
            "unidades": obtener_unidades_disponibles(s["tipo_hemoderivado"], s["grupo_sanguineo"]),
        },
    )


@router.get("/solicitudes/{id_solicitud}/unidades-disponibles")
def api_unidades_disponibles(id_solicitud: int = Path(ge=1, le=ID_MAXIMO), usuario=Depends(obtener_usuario)):
    s = obtener_solicitud(id_solicitud)
    if s is None:
        raise HTTPException(status_code=404, detail="Solicitud no encontrada.")
    return obtener_unidades_disponibles(s["tipo_hemoderivado"], s["grupo_sanguineo"])


def revisar_unidades(conexion, solicitud, ids_unidades):
    """
    Devuelve el primer problema de las unidades elegidas, o None si todas sirven para la
    solicitud. El estado no se revisa aquí: lo hace la reserva, en la misma transacción.
    """
    for id_unidad in ids_unidades:
        unidad = conexion.execute(
            "SELECT tipo_componente, tipo_sangre, fecha_caducidad FROM unidades WHERE id_unidad = ?",
            (id_unidad,),
        ).fetchone()
        if unidad is None:
            return f"La unidad #{id_unidad} no existe."
        if unidad["tipo_componente"].upper() != solicitud["tipo_hemoderivado"].upper():
            return f"La unidad #{id_unidad} no es del componente solicitado."
        if unidad["tipo_sangre"] != solicitud["grupo_sanguineo"]:
            return f"La unidad #{id_unidad} no es del grupo sanguíneo solicitado."
        if unidad["fecha_caducidad"] < fecha_de_hoy():
            return f"La unidad #{id_unidad} está vencida."
    return None


class DespachoCreate(BaseModel):
    id_solicitud: int
    ids_unidades: list[int]


@router.post("/nuevo")
def crear_despacho(datos: DespachoCreate, usuario=Depends(obtener_usuario)):
    id_encargado = id_del_encargado(usuario)
    for numero in [datos.id_solicitud] + datos.ids_unidades:
        if abs(numero) > ID_MAXIMO:
            raise HTTPException(status_code=400, detail="El número de solicitud o de unidad no es válido.")
    s = obtener_solicitud(datos.id_solicitud)
    if s is None or s["estado"].upper() != EstadoSolicitud.PENDIENTE.value:
        raise HTTPException(status_code=404, detail="La solicitud no existe o ya fue atendida.")
    ids_unidades = list(dict.fromkeys(datos.ids_unidades))
    if len(ids_unidades) != s["cantidad"]:
        raise HTTPException(status_code=400, detail=f"Debe seleccionar exactamente {s['cantidad']} unidad(es).")

    with closing(obtener_conexion()) as c:
        problema = revisar_unidades(c, s, ids_unidades)
        if problema:
            raise HTTPException(status_code=400, detail=problema)
        try:
            cursor = c.execute(
                """INSERT INTO despachos (id_solicitud, id_encargado, fecha_despacho, estado)
                   VALUES (?, ?, ?, ?)""",
                (
                    datos.id_solicitud,
                    id_encargado,
                    datetime.now().isoformat(timespec="seconds"),
                    EstadoDespacho.EN_TRANSITO.value,
                ),
            )
            id_despacho = cursor.lastrowid
            procesar_reserva_solicitud(c, datos.id_solicitud, id_despacho, ids_unidades)
        except ReservaFallidaError as e:
            c.rollback()
            raise HTTPException(status_code=409, detail=str(e))
        except HTTPException:
            c.rollback()
            raise
        except Exception:
            c.rollback()
            raise
        
    avisar_unidades_despachadas(id_despacho, ids_unidades)
    return {"mensaje": f"Despacho #{id_despacho} creado. Las unidades quedaron en tránsito."}
