import asyncio
from datetime import date

import pytest
from fastapi.testclient import TestClient
from mongomock_motor import AsyncMongoMockClient

import main


@pytest.fixture()
def cliente(monkeypatch):
    monkeypatch.setattr(main, "crear_cliente", lambda: AsyncMongoMockClient())
    monkeypatch.setattr(main, "CLAVE_INTERNA", "")
    with TestClient(main.app) as c:
        yield c


def esperar_base(cliente):
    for _ in range(50):
        if cliente.get("/" + main.config["recurso"]).status_code == 200:
            return
    raise AssertionError("La base de datos no quedo lista")


def test_ping(cliente):
    r = cliente.get("/ping")
    assert r.status_code == 200
    assert r.json() == {"servicio": main.config["nombre"], "estado": "ok"}


def test_health_con_base(cliente):
    esperar_base(cliente)
    r = cliente.get("/health")
    assert r.status_code == 200
    assert r.json()["baseDeDatos"] == "ok"


def test_lista_trae_datos_iniciales(cliente):
    esperar_base(cliente)
    r = cliente.get("/" + main.config["recurso"])
    assert r.status_code == 200
    assert len(r.json()["gastos"]) == len(main.semilla)
    assert r.json()["total_monto"] == sum(gasto["monto"] for gasto in main.semilla)


def test_listar_gastos_sin_resultados(cliente):
    esperar_base(cliente)
    r = cliente.get("/gastos", params={"incidencia_id": "sin-coincidencias"})
    assert r.status_code == 200
    assert r.json()["gastos"] == []
    assert r.json()["total_monto"] == 0


def test_listar_gastos_filtra_y_agrega_totales(cliente):
    esperar_base(cliente)
    gastos = [
        {
            "incidencia_id": "inc-a",
            "concepto": "repuestos",
            "monto": 20,
            "fecha": "2026-03-01",
            "proveedor_id": "prov-a",
        },
        {
            "incidencia_id": "inc-a",
            "concepto": "repuestos",
            "monto": 30,
            "fecha": "2026-04-01",
            "proveedor_id": "prov-a",
        },
        {
            "incidencia_id": "inc-b",
            "concepto": "repuestos",
            "monto": 50,
            "fecha": "2026-05-01",
            "proveedor_id": "prov-b",
        },
        {
            "incidencia_id": "inc-a",
            "concepto": "mano_de_obra",
            "monto": 70,
            "fecha": "2026-03-15",
            "proveedor_id": "prov-a",
        },
    ]
    for gasto in gastos:
        assert cliente.post("/gastos", json=gasto).status_code == 201

    params = [
        ("incidencia_ids", "inc-a"),
        ("incidencia_ids", "inc-b"),
        ("proveedor_id", "prov-a"),
        ("concepto", "repuestos"),
        ("fecha_desde", "2026-01-01"),
        ("fecha_hasta", "2026-12-31"),
        ("limite", "1"),
        ("pagina", "1"),
    ]
    primera_pagina = cliente.get("/gastos", params=params)
    assert primera_pagina.status_code == 200
    assert len(primera_pagina.json()["gastos"]) == 1
    assert primera_pagina.json()["total_monto"] == 50
    assert primera_pagina.json()["total_por_incidencia"] == {"inc-a": 50}

    params[-1] = ("pagina", "2")
    segunda_pagina = cliente.get("/gastos", params=params)
    assert segunda_pagina.status_code == 200
    assert len(segunda_pagina.json()["gastos"]) == 1
    assert segunda_pagina.json()["total_monto"] == 50

    por_incidencia = cliente.get(
        "/gastos", params={"incidencia_id": "inc-a", "concepto": "mano_de_obra"}
    )
    assert por_incidencia.status_code == 200
    assert por_incidencia.json()["total_monto"] == 70
    assert "total_por_incidencia" not in por_incidencia.json()


def test_listar_gastos_con_filtro_invalido(cliente):
    esperar_base(cliente)
    r = cliente.get("/gastos", params={"concepto": "materiales"})
    assert r.status_code == 422


def test_listar_gastos_si_falla_la_agregacion(cliente, monkeypatch):
    esperar_base(cliente)

    def falla_la_agregacion(pipeline):
        raise RuntimeError("conexión perdida")

    monkeypatch.setattr(main.app.state.coleccion, "aggregate", falla_la_agregacion)
    r = cliente.get("/gastos")
    assert r.status_code == 503
    assert r.json()["error"]


def test_crear_y_consultar(cliente):
    esperar_base(cliente)
    recurso = "/" + main.config["recurso"]
    datos = {
        "incidencia_id": "incidencia-123",
        "concepto": "repuestos",
        "monto": 125.5,
        "descripcion": "Cambio de repuesto",
        "proveedor_id": "proveedor-123",
        "campo_extra": "no guardar",
    }
    creado = cliente.post(recurso, json=datos)
    assert creado.status_code == 201
    gasto = creado.json()
    assert gasto["gasto_id"]
    assert gasto["incidencia_id"] == datos["incidencia_id"]
    assert gasto["concepto"] == datos["concepto"]
    assert gasto["monto"] == datos["monto"]
    assert gasto["descripcion"] == datos["descripcion"]
    assert gasto["proveedor_id"] == datos["proveedor_id"]
    assert "campo_extra" not in gasto
    assert gasto["fecha"] == date.today().isoformat()
    identificador = gasto["gasto_id"]
    consultado = cliente.get(f"{recurso}/{identificador}")
    assert consultado.status_code == 200
    assert consultado.json()["gasto_id"] == identificador
    assert "_id" not in consultado.json()


def test_crear_sin_campos_obligatorios(cliente):
    esperar_base(cliente)
    r = cliente.post("/" + main.config["recurso"], json={})
    assert r.status_code == 400
    assert set(r.json()["campos"]) == set(main.config["camposRequeridos"])


@pytest.mark.parametrize(
    ("cambios", "campo"),
    [
        ({"concepto": "materiales"}, "concepto"),
        ({"monto": 0}, "monto"),
        ({"monto": -1}, "monto"),
        ({"monto": "10"}, "monto"),
        ({"monto": True}, "monto"),
        ({"fecha": "11-12-2026"}, "fecha"),
        ({"fecha": None}, "fecha"),
        ({"descripcion": None}, "descripcion"),
        ({"incidencia_id": 123}, "incidencia_id"),
    ],
)
def test_crear_gasto_con_datos_invalidos(cliente, cambios, campo):
    esperar_base(cliente)
    datos = {"incidencia_id": "incidencia-123", "concepto": "repuestos", "monto": 10}
    datos.update(cambios)
    r = cliente.post("/gastos", json=datos)
    assert r.status_code == 400
    assert campo in r.json()["campos"]


def test_crear_gasto_si_falla_la_conexion_al_guardar(cliente, monkeypatch):
    esperar_base(cliente)

    async def falla_al_guardar(documento):
        raise RuntimeError("conexión perdida")

    monkeypatch.setattr(main.app.state.coleccion, "insert_one", falla_al_guardar)
    r = cliente.post(
        "/gastos",
        json={"incidencia_id": "incidencia-123", "concepto": "repuestos", "monto": 10},
    )
    assert r.status_code == 503
    assert r.json()["error"]


def test_identificador_invalido_y_no_encontrado(cliente):
    esperar_base(cliente)
    recurso = "/" + main.config["recurso"]
    assert cliente.get(recurso + "/abc").status_code == 400
    assert cliente.get(recurso + "/000000000000000000000000").status_code == 404


def test_consultar_gasto_si_falla_la_conexion(cliente, monkeypatch):
    esperar_base(cliente)

    async def falla_al_consultar(filtro):
        raise RuntimeError("conexión perdida")

    monkeypatch.setattr(main.app.state.coleccion, "find_one", falla_al_consultar)
    r = cliente.get("/gastos/000000000000000000000000")
    assert r.status_code == 503
    assert r.json()["error"]


def test_definir_presupuesto_y_conservar_historico(cliente):
    esperar_base(cliente)
    primero = cliente.put("/presupuestos/2026", json={"monto_total": 1000})
    assert primero.status_code == 200
    assert primero.json() == {"anio": 2026, "monto_total": 1000}

    segundo = cliente.put("/presupuestos/2026", json={"monto_total": 1200})
    assert segundo.status_code == 200
    assert segundo.json() == {"anio": 2026, "monto_total": 1200}

    presupuesto = asyncio.run(main.app.state.presupuestos.find_one({"anio": 2026}))
    assert presupuesto["monto_total"] == 1200
    assert presupuesto["vigente"] is True
    assert len(presupuesto["historico"]) == 1
    assert presupuesto["historico"][0]["monto_total"] == 1000


@pytest.mark.parametrize(
    ("ruta", "cuerpo", "campos"),
    [
        ("/presupuestos/2026", {}, ["monto_total"]),
        ("/presupuestos/2026", {"monto_total": "1000"}, ["monto_total"]),
        ("/presupuestos/2026", {"monto_total": True}, ["monto_total"]),
        ("/presupuestos/abc", {"monto_total": 1000}, ["anio"]),
    ],
)
def test_definir_presupuesto_con_datos_invalidos(cliente, ruta, cuerpo, campos):
    esperar_base(cliente)
    r = cliente.put(ruta, json=cuerpo)
    assert r.status_code == 400
    assert r.json()["campos"] == campos


def test_definir_presupuesto_si_falla_la_conexion(cliente, monkeypatch):
    esperar_base(cliente)

    async def falla_al_consultar(filtro):
        raise RuntimeError("conexión perdida")

    monkeypatch.setattr(main.app.state.presupuestos, "find_one", falla_al_consultar)
    r = cliente.put("/presupuestos/2026", json={"monto_total": 1000})
    assert r.status_code == 503
    assert r.json()["error"]


def test_consultar_ejecucion_presupuesto_anual(cliente):
    esperar_base(cliente)
    assert cliente.put("/presupuestos/2026", json={"monto_total": 1000}).status_code == 200
    gastos = [
        {"incidencia_id": "inc-a", "concepto": "repuestos", "monto": 200, "fecha": "2026-02-01"},
        {"incidencia_id": "inc-b", "concepto": "mano_de_obra", "monto": 300, "fecha": "2026-02-20"},
        {"incidencia_id": "inc-c", "concepto": "repuestos", "monto": 800, "fecha": "2026-12-31"},
        {"incidencia_id": "inc-d", "concepto": "repuestos", "monto": 500, "fecha": "2025-12-31"},
        {"incidencia_id": "inc-e", "concepto": "repuestos", "monto": 600, "fecha": "2027-01-01"},
    ]
    for gasto in gastos:
        assert cliente.post("/gastos", json=gasto).status_code == 201

    r = cliente.get("/presupuestos/2026/ejecucion")
    assert r.status_code == 200
    respuesta = r.json()
    assert set(respuesta) == {
        "anio",
        "presupuesto_anual",
        "gasto_acumulado",
        "saldo_disponible",
        "porcentaje_ejecutado",
        "gasto_mensual",
    }
    assert respuesta["anio"] == 2026
    assert respuesta["presupuesto_anual"] == 1000
    assert respuesta["gasto_acumulado"] == 1300
    assert respuesta["saldo_disponible"] == -300
    assert respuesta["porcentaje_ejecutado"] == 130
    assert len(respuesta["gasto_mensual"]) == 12
    assert respuesta["gasto_mensual"][1] == {"mes": 2, "monto": 500}
    assert respuesta["gasto_mensual"][11] == {"mes": 12, "monto": 800}


def test_consultar_ejecucion_sin_presupuesto(cliente):
    esperar_base(cliente)
    r = cliente.get("/presupuestos/2026/ejecucion")
    assert r.status_code == 404
    assert r.json()["error"] == "No encontrado"


def test_consultar_ejecucion_con_anio_invalido(cliente):
    esperar_base(cliente)
    assert cliente.get("/presupuestos/abc/ejecucion").status_code == 422


def test_consultar_ejecucion_si_falla_la_agregacion(cliente, monkeypatch):
    esperar_base(cliente)
    cliente.put("/presupuestos/2026", json={"monto_total": 1000})

    def falla_la_agregacion(pipeline):
        raise RuntimeError("conexión perdida")

    monkeypatch.setattr(main.app.state.coleccion, "aggregate", falla_la_agregacion)
    r = cliente.get("/presupuestos/2026/ejecucion")
    assert r.status_code == 503
    assert r.json()["error"]


def test_clave_interna(cliente, monkeypatch):
    monkeypatch.setattr(main, "CLAVE_INTERNA", "secreta")
    assert cliente.get("/ping").status_code == 200
    assert cliente.get("/" + main.config["recurso"]).status_code == 401
    assert cliente.get("/" + main.config["recurso"], headers={"x-clave-interna": "secreta"}).status_code in (200, 503)
