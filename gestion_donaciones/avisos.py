from anyio import from_thread

# pantallas conectadas por /ws/stock
clientes_conectados = []


async def notificar_nuevo_stock(datos: dict):
    """Envía el mensaje a todas las pantallas conectadas; las que se cayeron se sacan de la lista"""
    for cliente in list(clientes_conectados):
        try:
            await cliente.send_json(datos)
        except Exception:
            if cliente in clientes_conectados:
                clientes_conectados.remove(cliente)


def avisar_unidades_despachadas(id_despacho: int, ids_unidades: list[int]):
    datos = {
        "evento": "despacho",
        "id_despacho": id_despacho,
        "ids_unidades": list(ids_unidades),
    }
    try:
        from_thread.run(notificar_nuevo_stock, datos)
    except Exception:
        pass