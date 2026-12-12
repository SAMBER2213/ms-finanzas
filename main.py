import asyncio
import json
import math
import os
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Literal

from bson import ObjectId
from fastapi import FastAPI, Query, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from motor.motor_asyncio import AsyncIOMotorClient

BASE = Path(__file__).parent
config = json.loads((BASE / "config.json").read_text(encoding="utf-8"))
semilla = json.loads((BASE / "seed.json").read_text(encoding="utf-8")) if (BASE / "seed.json").exists() else []

MONGODB_URI = os.environ.get("MONGODB_URI", f"mongodb://localhost:27017/{config['baseDeDatos']}")
CLAVE_INTERNA = os.environ.get("CLAVE_INTERNA", "")
RUTAS_LIBRES = ("/ping", "/health", "/docs", "/redoc", "/openapi.json")


def crear_cliente():
    return AsyncIOMotorClient(MONGODB_URI, serverSelectionTimeoutMS=3000)


def ahora():
    return datetime.now(timezone.utc).isoformat()


def a_json(documento):
    documento["_id"] = str(documento["_id"])
    return documento


def gasto_respuesta(documento, identificador=None):
    campos = (
        "incidencia_id",
        "concepto",
        "descripcion",
        "monto",
        "fecha",
        "proveedor_id",
        "registrado_por",
    )
    respuesta = {campo: documento[campo] for campo in campos if campo in documento}
    respuesta["gasto_id"] = str(identificador if identificador is not None else documento["_id"])
    return respuesta


async def conectar_y_cargar(app):
    """Espera a MongoDB y carga los datos de ejemplo solo si la coleccion esta vacia."""
    for intento in range(1, 31):
        try:
            await app.state.cliente.admin.command("ping")
            if await app.state.coleccion.count_documents({}) == 0 and semilla:
                await app.state.coleccion.insert_many([dict(d) for d in semilla])
                print(f"Datos iniciales cargados en {config['recurso']}", flush=True)
            app.state.listo = True
            return
        except Exception:
            print(f"Esperando la base de datos ({intento}/30)", flush=True)
            await asyncio.sleep(2)
    print("No se pudo conectar a la base de datos", flush=True)


@asynccontextmanager
async def ciclo_de_vida(app):
    app.state.cliente = crear_cliente()
    app.state.coleccion = app.state.cliente[config["baseDeDatos"]][config["recurso"]]
    app.state.presupuestos = app.state.cliente[config["baseDeDatos"]]["presupuestos"]
    app.state.listo = False
    tarea = asyncio.create_task(conectar_y_cargar(app))
    yield
    tarea.cancel()
    app.state.cliente.close()


from contextlib import asynccontextmanager  # noqa: E402

app = FastAPI(
    title=config["nombre"],
    description="Servicio interno: solo lo llama api-bff. Contrato completo en docs/openapi.",
    lifespan=ciclo_de_vida,
)


@app.exception_handler(RequestValidationError)
async def manejar_error_validacion(request: Request, excepcion: RequestValidationError):
    if request.method == "PUT" and request.url.path.startswith("/presupuestos/"):
        return JSONResponse(
            {"error": "Anio invalido", "campos": ["anio"]},
            status_code=400,
        )
    return await request_validation_exception_handler(request, excepcion)


@app.middleware("http")
async def revisar_clave_interna(request: Request, siguiente):
    """Si se define CLAVE_INTERNA, solo se atienden peticiones que la envien (ADR-0013)."""
    if CLAVE_INTERNA and request.url.path not in RUTAS_LIBRES:
        if request.headers.get("x-clave-interna") != CLAVE_INTERNA:
            return JSONResponse({"error": "Clave interna invalida"}, status_code=401)
    return await siguiente(request)


def sin_base():
    return JSONResponse({"error": "Base de datos no disponible todavia"}, status_code=503)


@app.get("/ping")
async def ping():
    return {"servicio": config["nombre"], "estado": "ok"}


@app.get("/health")
async def health():
    try:
        await app.state.cliente.admin.command("ping")
        return {"servicio": config["nombre"], "estado": "ok", "baseDeDatos": "ok", "fecha": ahora()}
    except Exception:
        return JSONResponse(
            {"servicio": config["nombre"], "estado": "error", "baseDeDatos": "sin conexion"}, status_code=503
        )


@app.get(f"/{config['recurso']}")
async def listar(
    incidencia_id: str | None = None,
    incidencia_ids: list[str] | None = Query(default=None),
    proveedor_id: str | None = None,
    concepto: Literal["repuestos", "mano_de_obra"] | None = None,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
    pagina: int = Query(default=1, ge=1),
    limite: int = Query(default=20, ge=1, le=100),
):
    if not app.state.listo:
        return sin_base()

    condiciones = []
    if incidencia_id is not None:
        condiciones.append({"incidencia_id": incidencia_id})
    if incidencia_ids is not None:
        condiciones.append({"incidencia_id": {"$in": incidencia_ids}})
    if proveedor_id is not None:
        condiciones.append({"proveedor_id": proveedor_id})
    if concepto is not None:
        condiciones.append({"concepto": concepto})
    fecha = {}
    if fecha_desde is not None:
        fecha["$gte"] = fecha_desde.isoformat()
    if fecha_hasta is not None:
        fecha["$lte"] = fecha_hasta.isoformat()
    if fecha:
        condiciones.append({"fecha": fecha})

    filtro = {}
    if len(condiciones) == 1:
        filtro = condiciones[0]
    elif condiciones:
        filtro = {"$and": condiciones}

    facetas = {
        "gastos": [
            {"$sort": {"_id": 1}},
            {"$skip": (pagina - 1) * limite},
            {"$limit": limite},
        ],
        "totales": [{"$group": {"_id": None, "total_monto": {"$sum": "$monto"}}}],
    }
    if incidencia_ids is not None:
        facetas["total_por_incidencia"] = [
            {"$group": {"_id": "$incidencia_id", "monto": {"$sum": "$monto"}}}
        ]
    pipeline = [{"$match": filtro}, {"$facet": facetas}]
    try:
        agregado = None
        async for resultado in app.state.coleccion.aggregate(pipeline):
            agregado = resultado
            break
    except Exception:
        return sin_base()

    agregado = agregado or {}
    totales = agregado.get("totales", [])
    respuesta = {
        "gastos": [gasto_respuesta(documento) for documento in agregado.get("gastos", [])],
        "total_monto": totales[0]["total_monto"] if totales else 0,
    }
    if incidencia_ids is not None:
        respuesta["total_por_incidencia"] = {
            str(total["_id"]): total["monto"] for total in agregado.get("total_por_incidencia", [])
        }
    return respuesta


@app.get(f"/{config['recurso']}/{{gasto_id}}")
async def ver(gasto_id: str):
    if not app.state.listo:
        return sin_base()
    if not ObjectId.is_valid(gasto_id):
        return JSONResponse({"error": "Identificador invalido"}, status_code=400)
    try:
        documento = await app.state.coleccion.find_one({"_id": ObjectId(gasto_id)})
    except Exception:
        return sin_base()
    if documento is None:
        return JSONResponse({"error": "No encontrado"}, status_code=404)
    return gasto_respuesta(documento)


@app.post(f"/{config['recurso']}", status_code=201)
async def crear(request: Request):
    if not app.state.listo:
        return sin_base()
    try:
        cuerpo = await request.json()
    except Exception:
        cuerpo = None
    if not isinstance(cuerpo, dict):
        return JSONResponse(
            {"error": "El cuerpo debe ser un objeto JSON", "campos": ["cuerpo"]}, status_code=400
        )

    campos_invalidos = []
    for campo in config["camposRequeridos"]:
        valor = cuerpo.get(campo)
        if valor in (None, ""):
            campos_invalidos.append(campo)

    incidencia_id = cuerpo.get("incidencia_id")
    if "incidencia_id" in cuerpo and not isinstance(incidencia_id, str):
        campos_invalidos.append("incidencia_id")

    concepto = cuerpo.get("concepto")
    if "concepto" in cuerpo and concepto not in ("repuestos", "mano_de_obra"):
        campos_invalidos.append("concepto")

    monto = cuerpo.get("monto")
    if monto is not None and monto != "":
        try:
            monto_valido = (
                isinstance(monto, (int, float))
                and not isinstance(monto, bool)
                and math.isfinite(monto)
                and monto > 0
            )
        except OverflowError:
            monto_valido = False
        if not monto_valido:
            campos_invalidos.append("monto")

    for campo in ("descripcion", "proveedor_id"):
        valor = cuerpo.get(campo)
        if campo in cuerpo and not isinstance(valor, str):
            campos_invalidos.append(campo)

    fecha = cuerpo.get("fecha")
    if "fecha" in cuerpo:
        try:
            if not isinstance(fecha, str) or date.fromisoformat(fecha).isoformat() != fecha:
                raise ValueError
        except ValueError:
            campos_invalidos.append("fecha")

    if campos_invalidos:
        return JSONResponse(
            {"error": "Datos del gasto invalidos", "campos": list(dict.fromkeys(campos_invalidos))},
            status_code=400,
        )

    gasto = {
        "incidencia_id": incidencia_id,
        "concepto": concepto,
        "monto": monto,
        "fecha": fecha or date.today().isoformat(),
    }
    for campo in ("descripcion", "proveedor_id"):
        if campo in cuerpo:
            gasto[campo] = cuerpo[campo]

    try:
        resultado = await app.state.coleccion.insert_one(gasto)
    except Exception:
        return sin_base()

    return JSONResponse(gasto_respuesta(gasto, resultado.inserted_id), status_code=201)


@app.put("/presupuestos/{anio}")
async def definir_presupuesto(anio: int, request: Request):
    if not app.state.listo:
        return sin_base()
    try:
        cuerpo = await request.json()
    except Exception:
        cuerpo = None
    if not isinstance(cuerpo, dict):
        return JSONResponse(
            {"error": "El cuerpo debe ser un objeto JSON", "campos": ["cuerpo"]}, status_code=400
        )

    monto_total = cuerpo.get("monto_total")
    try:
        monto_valido = (
            isinstance(monto_total, (int, float))
            and not isinstance(monto_total, bool)
            and math.isfinite(monto_total)
        )
    except OverflowError:
        monto_valido = False
    if not monto_valido:
        return JSONResponse(
            {"error": "Monto total invalido", "campos": ["monto_total"]}, status_code=400
        )

    presupuesto_actualizado = ahora()
    try:
        presupuesto = await app.state.presupuestos.find_one({"anio": anio})
        if presupuesto is None:
            await app.state.presupuestos.insert_one(
                {
                    "anio": anio,
                    "monto_total": monto_total,
                    "vigente": True,
                    "definido_en": presupuesto_actualizado,
                    "historico": [],
                }
            )
        else:
            await app.state.presupuestos.update_one(
                {"_id": presupuesto["_id"]},
                {
                    "$set": {
                        "monto_total": monto_total,
                        "vigente": True,
                        "definido_en": presupuesto_actualizado,
                    },
                    "$push": {
                        "historico": {
                            "monto_total": presupuesto["monto_total"],
                            "definido_en": presupuesto.get("definido_en"),
                        }
                    },
                },
            )
    except Exception:
        return sin_base()

    return {"anio": anio, "monto_total": monto_total}


@app.get("/presupuestos/{anio}/ejecucion")
async def ejecucion_presupuesto(anio: int):
    if not app.state.listo:
        return sin_base()
    try:
        presupuesto = await app.state.presupuestos.find_one({"anio": anio})
        if presupuesto is None:
            return JSONResponse({"error": "No encontrado"}, status_code=404)

        inicio = f"{anio:04d}-01-01"
        fin = f"{anio + 1:04d}-01-01"
        pipeline = [
            {"$match": {"fecha": {"$gte": inicio, "$lt": fin}}},
            {
                "$facet": {
                    "total": [{"$group": {"_id": None, "monto": {"$sum": "$monto"}}}],
                    "mensual": [
                        {
                            "$group": {
                                "_id": {"$substr": ["$fecha", 5, 2]},
                                "monto": {"$sum": "$monto"},
                            }
                        },
                        {"$sort": {"_id": 1}},
                    ],
                }
            },
        ]
        agregado = None
        async for resultado in app.state.coleccion.aggregate(pipeline):
            agregado = resultado
            break
    except Exception:
        return sin_base()

    agregado = agregado or {}
    totales = agregado.get("total", [])
    gasto_acumulado = totales[0]["monto"] if totales else 0
    gasto_por_mes = {
        int(mes["_id"]): mes["monto"] for mes in agregado.get("mensual", [])
    }
    presupuesto_anual = presupuesto["monto_total"]
    porcentaje_ejecutado = (
        gasto_acumulado / presupuesto_anual * 100 if presupuesto_anual != 0 else 0
    )
    return {
        "anio": anio,
        "presupuesto_anual": presupuesto_anual,
        "gasto_acumulado": gasto_acumulado,
        "saldo_disponible": presupuesto_anual - gasto_acumulado,
        "porcentaje_ejecutado": porcentaje_ejecutado,
        "gasto_mensual": [
            {"mes": mes, "monto": gasto_por_mes.get(mes, 0)} for mes in range(1, 13)
        ],
    }
