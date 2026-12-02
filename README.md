# Sistema-de-Gestion-de-Donaciones

## Configuraciones del entorno

Pasos para ejecutar el servidor del proyecto.

**1. Crear el entorno virtual:**
```bash
python -m venv venv
```

**2. Activar el entorno virtual:**
- En Windows (Git Bash):
  ```bash
  source venv/Scripts/activate
  ```
- En Linux / Mac:
  ```bash
  source venv/bin/activate
  ```

**3. Instalar las dependencias:**
```bash
pip install -r requirements.txt
```

**4. Levantar el servidor:**
```bash
uvicorn main:app --reload
```
El servidor quedará corriendo en [http://127.0.0.1:8000](http://127.0.0.1:8000).

## Datos y usuarios de prueba

Para cargar donantes, unidades y usuarios de ejemplo:

```bash
python poblar.py
```

Se puede ejecutar varias veces sin duplicar datos. Las fechas de las unidades se calculan desde el
día en que se crean; si ya vencieron, se borra `gestion_donaciones/donaciones.db` y se ejecuta otra vez.

Al abrir [http://127.0.0.1:8000](http://127.0.0.1:8000) se pide iniciar sesión. Usuarios de prueba (RUN / contraseña):

| RUN | Contraseña | Cargo |
|-----|------------|-------|
| 15.555.555-6 | donacion123 | Personal de atención al donante |
| 16.666.666-K | inventario123 | Encargado de inventario |
| 18.888.888-7 | hospital123 | Responsable de recepción (Hospital Regional de Concepción) |

La sesión se guarda en una cookie firmada. La clave se toma de la variable de entorno
`CLAVE_SESION`; si no está definida se usa una al azar, así que al reiniciar el servidor
(también con `--reload`) hay que iniciar sesión otra vez. Para evitarlo:

```bash
export CLAVE_SESION=una-clave-secreta-propia
```

## Pruebas

Las pruebas usan `unittest`. Desde la raíz del proyecto:

```bash
python -m unittest -v
```
> `requirements.txt` incluye `uvicorn[standard]`: sin él, el WebSocket de `/stock`
> (actualización en vivo del inventario) no funciona.