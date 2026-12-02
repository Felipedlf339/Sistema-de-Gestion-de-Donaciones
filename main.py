import os
import secrets

from fastapi import Depends, FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from gestion_donaciones.rutas import despachos, disponibilidad, elegibilidad, permisos, recepcion, registro_donaciones, sesion
from gestion_donaciones.rutas import registro_donantes as rutas_donantes
from gestion_donaciones.avisos import clientes_conectados
from gestion_donaciones.caducidad import marcar_unidades_caducadas
from gestion_donaciones.database import inicializar_bd, obtener_conexion
from gestion_donaciones.registro_sesiones import DURACION_SESION
from contextlib import asynccontextmanager, closing

@asynccontextmanager
async def lifespan(app):
    inicializar_bd()
    with closing(obtener_conexion()) as conexion:
        marcar_unidades_caducadas(conexion)
    yield

# la documentación automática se publica más abajo, solo con sesión iniciada
app = FastAPI(
    title="Sistema de Gestión de Donaciones",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
templates = Jinja2Templates(directory="templates")

# la sesión se guarda en una cookie firmada con esta clave
# en producción se define la variable de entorno CLAVE_SESION; si no está se usa una
# clave al azar, que cambia (y pide iniciar sesión otra vez) al reiniciar el servidor
app.add_middleware(
    SessionMiddleware,
    secret_key=os.environ.get("CLAVE_SESION") or secrets.token_hex(32),
    max_age=DURACION_SESION,
)

@app.websocket("/ws/stock")
async def websocket_stock(websocket: WebSocket, usuario=Depends(permisos.obtener_usuario)):
    # solo se conecta quien puede ver la pantalla de stock
    if not permisos.puede_acceder(usuario, "/stock"):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    clientes_conectados.append(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        if websocket in clientes_conectados:
            clientes_conectados.remove(websocket)

app.mount("/static", StaticFiles(directory="static"), name="static")

# todas las pantallas piden sesión y un cargo autorizado (ver rutas/permisos.py)
# el inicio y cierre de sesión quedan libres
con_permiso = [Depends(permisos.verificar_acceso)]
app.include_router(disponibilidad.router, dependencies=con_permiso)
app.include_router(elegibilidad.router, dependencies=con_permiso)
app.include_router(registro_donaciones.router, dependencies=con_permiso)
app.include_router(rutas_donantes.router, dependencies=con_permiso)
app.include_router(despachos.router, dependencies=con_permiso)
app.include_router(recepcion.router, dependencies=con_permiso)
app.include_router(sesion.router)


@app.get("/openapi.json", include_in_schema=False, dependencies=con_permiso)
def ver_esquema():
    return app.openapi()


@app.get("/docs", include_in_schema=False, dependencies=con_permiso)
def ver_documentacion():
    return get_swagger_ui_html(openapi_url="/openapi.json", title=app.title)


@app.exception_handler(permisos.SinSesion)
def responder_sin_sesion(request: Request, error):
    # al abrir una pantalla se envía al inicio de sesión; a un fetch() se le responde 401
    if permisos.quiere_html(request):
        return RedirectResponse("/login", status_code=303)
    return JSONResponse({"detail": permisos.MENSAJE_SIN_SESION}, status_code=401)


@app.exception_handler(permisos.AccesoDenegado)
def responder_acceso_denegado(request: Request, error):
    if permisos.quiere_html(request):
        return templates.TemplateResponse(
            request=request,
            name="acceso_denegado.html",
            context={
                "usuario": sesion.usuario_en_sesion(request),
                "mensaje": permisos.MENSAJE_ACCESO_DENEGADO,
            },
            status_code=403,
        )
    return JSONResponse({"detail": permisos.MENSAJE_ACCESO_DENEGADO}, status_code=403)


@app.get("/")
def inicio(request: Request):
    usuario = sesion.usuario_en_sesion(request)
    if usuario is None:
        return RedirectResponse("/login", status_code=303)
    return templates.TemplateResponse(
        request=request,
        name="panel_principal.html",
        context={"usuario": usuario, "opciones": permisos.opciones_del_menu(usuario)},
    )