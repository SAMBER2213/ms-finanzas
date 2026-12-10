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
- **Librerías:** fastapi, uvicorn, motor, pydantic, python-dotenv.
- **Base lógica:** MongoDB, base lógica propia del servicio; Mongoose para Node.js o Motor/Pydantic para Python.
- **Arranque en Docker/Render:** `uvicorn main:app --host 0.0.0.0 --port $PORT`.


## Implementación ejecutable actual

Este repositorio actualmente está implementado en **Node.js 20 + Express**, con MongoDB. Para levantarlo localmente, copia .env.example a .env si necesitas personalizar variables y ejecuta docker compose up -d --build. El servicio queda publicado en http://localhost:5004; verifica con /health y /gastos.

La sección de arquitectura de arriba refleja el diseño previsto; el código y los archivos Docker incluidos son la referencia para ejecutar esta versión.

