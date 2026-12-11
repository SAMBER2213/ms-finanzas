# ms-finanzas

**Bounded Context:** Finanzas y Presupuesto

## Responsabilidades

- Gastos de las reparaciones (repuestos o mano de obra) y presupuesto anual de mantenimiento.
- Un solo presupuesto vigente por año; el anterior queda como histórico (RNF-17).
- Permite que los gastos superen el presupuesto: Q-13 muestra un porcentaje ejecutado mayor a 100 (H-06).

## Datos

Base de datos lógica: `finanzas_db` (MongoDB Atlas, ADR-0006). Colecciones:

- `gastos`: gasto con referencia a la incidencia
- `presupuestos`: presupuesto por año con indicador de vigencia

El detalle de campos e índices está en la sección «Modelado de datos» de [Event Storming](https://github.com/SAMBER2213/GESTION-DE-INCIDENCIAS-Y-MANTENIMIENTO/blob/main/docs/EventStorming/event-storming.md).

## Operaciones

Contratos funcionales en [queries-actions.md](https://github.com/SAMBER2213/GESTION-DE-INCIDENCIAS-Y-MANTENIMIENTO/blob/main/docs/queries-actions.md). Los endpoints son internos: solo `api-bff` los llama.

| Operación | Endpoint interno |
|-----------|------------------|
| A-16 Registrar gasto de una reparación | `POST /gastos` |
| A-17 Definir presupuesto anual | `PUT /presupuestos/{anio}` |
| Q-13 Comparar gastos con el presupuesto anual | `GET /presupuestos/{anio}/ejecucion` |
| Q-14 Consultar gastos de mantenimiento | `GET /gastos` (acepta una lista de incidencias) |

## Dependencias

No llama a ningún otro servicio.

## Variables de entorno

- `PORT`
- `MONGODB_URI` (de `finanzas_db`)

Cada servicio publica un `.env.example` y los archivos `.env` se excluyen con `.gitignore` (RNF-06).

## Tecnología definida (ADR-0012)

- **Lenguaje y framework:** Python 3.12 + FastAPI.
- **Responsabilidad que justifica el stack:** Gastos, presupuesto y cálculos de ejecución.
- **Librerías:** fastapi, uvicorn, motor.
- **Base lógica:** MongoDB (`finanzas_db`), base lógica propia del servicio, con Motor.
- **Arranque en Docker/Render:** `uvicorn main:app --host 0.0.0.0 --port $PORT`.

## Cómo ejecutarlo

Con Docker, desde esta carpeta:

```
docker compose up -d --build
```

El servicio queda en http://localhost:5004. Verifica con `/ping`, `/health` y `/gastos`. FastAPI publica además su propia documentación en `/docs`.

Sin Docker (necesita una MongoDB en `MONGODB_URI`):

```
pip install -r requirements.txt
uvicorn main:app --port 3004
```

Pruebas (no necesitan MongoDB):

```
pip install -r requirements-dev.txt
pytest
```

## Estado

Esta es la versión base: `/ping`, `/health` y las operaciones simples de listar, consultar por identificador y crear sobre `/gastos`. Las reglas de negocio y el resto de operaciones están definidos en [`openapi.yaml`](openapi.yaml) y se construyen sobre esta base.

## Contrato OpenAPI

Los endpoints de este servicio están definidos en [`openapi.yaml`](openapi.yaml). Cada operación indica en `x-estado` si ya está `implementado`, si es un `esqueleto` o si está `planificado`.
