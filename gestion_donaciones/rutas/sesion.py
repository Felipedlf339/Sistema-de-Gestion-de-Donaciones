"""Rutas de inicio y cierre de sesión del personal (HU-07, tarea T27)"""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from gestion_donaciones.registro_personal import RegistroPersonal
from gestion_donaciones.registro_sesiones import RegistroSesiones
from gestion_donaciones.validaciones import esta_vacio

router = APIRouter(tags=["Sesión"])
templates = Jinja2Templates(directory="templates")

registro = RegistroPersonal()
sesiones = RegistroSesiones()

MENSAJE_INCORRECTO = "RUN o contraseña incorrectos"


class InicioSesionRequest(BaseModel):
    run: str | None = None
    contrasena: str | None = None


def personal_a_diccionario(personal):
    # datos del usuario que usan las pantallas (debe poder pasarse a JSON)
    centro = getattr(personal, "centro_medico", None)
    return {
        "id_personal": personal.id_personal,
        "run": personal.run,
        "nombre": personal.nombre,
        "cargo": personal.cargo.name,
        "nombre_cargo": personal.cargo.value,
        "id_centro_medico": centro.id_centro_medico if centro else None,
        "centro_medico": centro.nombre if centro else None,
    }


def usuario_en_sesion(request):
    # devuelve los datos del usuario con sesión iniciada, o None
    # se revisan en la base en cada pedido: si la sesión se cerró o el funcionario
    # fue borrado la cookie ya no sirve, y si cambió de cargo se usa el nuevo
    personal = sesiones.buscar_personal(request.session.get("token"))
    if personal is None:
        return None
    return personal_a_diccionario(personal)


def terminar_sesion(request):
    sesiones.cerrar(request.session.get("token"))
    request.session.clear()


@router.get("/login", response_class=HTMLResponse)
def ver_inicio_sesion(request: Request):
    if usuario_en_sesion(request):
        return RedirectResponse("/", status_code=303)
    return templates.TemplateResponse(request=request, name="login.html")


@router.post("/login")
def iniciar_sesion(datos: InicioSesionRequest, request: Request):
    if esta_vacio(datos.run) or esta_vacio(datos.contrasena):
        raise HTTPException(status_code=400, detail="Ingrese su RUN y su contraseña.")

    personal = registro.iniciar_sesion(datos.run, datos.contrasena)
    if personal is None:
        # mismo mensaje si no existe el RUN o si la contraseña está mal,
        # así no se puede averiguar qué RUN están registrados
        raise HTTPException(status_code=401, detail=MENSAJE_INCORRECTO)

    usuario = personal_a_diccionario(personal)
    terminar_sesion(request)  # por si había otra sesión abierta
    request.session["token"] = sesiones.abrir(personal.id_personal)
    return {"mensaje": "Sesión iniciada.", "usuario": usuario}


# es POST (botón dentro de un <form>) para que un enlace externo no pueda cerrar la sesión
@router.post("/logout")
def cerrar_sesion(request: Request):
    terminar_sesion(request)
    return RedirectResponse("/login", status_code=303)
