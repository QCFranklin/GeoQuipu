# Guía de Ejecución Manual en Local — GeoQuipu

Pasos para levantar manualmente **GeoQuipu** en tu máquina local (Windows 11 PowerShell o terminal Linux/WSL2). Todo el código ejecutable, los datos del release `dr-dev-r0` y la configuración de servicios viven dentro de [`GeoQuipuWeb/`](GeoQuipuWeb/).

> **Nota rápida:** Si necesitas el flujo corto orientado a pruebas, también puedes consultar [`GeoQuipuWeb/README.md`](GeoQuipuWeb/README.md). En esta guía encontrarás tanto los **comandos manuales directos** (`docker compose`, `uv`, `pnpm`) como los atajos equivalentes con `just`.

---

## 1. Requisitos Previos

- **Docker Desktop** encendido y funcionando (`docker compose` habilitado).
- **Python 3.12** administrado con **`uv`**.
- **Node.js 22+** y **`pnpm` (`9.9.0`)**.
- *(Opcional)* **`just`** para usar los alias definidos en [`GeoQuipuWeb/justfile`](GeoQuipuWeb/justfile).

Comprueba tus herramientas desde PowerShell:

```powershell
docker --version
uv --version
pnpm --version
node --version
```

---

## 2. Regla de Seguridad y Archivo `.env` (Solo Backend)

Por seguridad, **ninguna clave API, contraseña de base de datos ni secreto se coloca en el frontend** (`GeoQuipuWeb/apps/web/`). Toda configuración sensible reside exclusivamente en **`GeoQuipuWeb/apps/api/.env`** (ignorado por Git y excluido del contexto Docker).

1. Si aún no existe `GeoQuipuWeb/apps/api/.env`, créalo desde la plantilla [`GeoQuipuWeb/apps/api/.env.example`](GeoQuipuWeb/apps/api/.env.example):

   ```powershell
   cd GeoQuipuWeb
   if (-not (Test-Path apps/api/.env)) { Copy-Item apps/api/.env.example apps/api/.env }
   ```

2. Edita `GeoQuipuWeb/apps/api/.env` según lo que vayas a probar:
   - ClickHouse y Valkey locales ya traen valores por defecto compatibles con [`GeoQuipuWeb/compose.yml`](GeoQuipuWeb/compose.yml) (`CLICKHOUSE_HOST=127.0.0.1`, `CLICKHOUSE_PORT=8123`, `VALKEY_URL=redis://127.0.0.1:6379/0`).
   - **QuipuBot (opcional):** si quieres respuestas del asistente con Gemini, completa `QUIPUBOT_MODEL_FAST`, `QUIPUBOT_MODEL_MAIN` y `GOOGLE_API_KEY` solo en `apps/api/.env`. Si quedan vacíos, el resto de la web (mapas, explorador, comparador, laboratorio, fichas y metodología) funciona normalmente.
   - **API de respaldo para QuipuBot (opcional):** si la primera clave se queda sin tokens/cuota o devuelve error de API, QuipuBot cambia automáticamente usando `QUIPUBOT_FALLBACK_API_KEY` en `apps/api/.env` (si dejas `QUIPUBOT_MODEL_FALLBACK=` vacío reutiliza el mismo modelo principal con la segunda clave; si cambias a otro proveedor como `openai:gpt-4o-mini`, `anthropic:...`, `openrouter:...` o `deepseek:...`, indícalo en `QUIPUBOT_MODEL_FALLBACK` y pega su clave en `QUIPUBOT_FALLBACK_API_KEY` o en la variable del proveedor).
   - El frontend envía todas sus peticiones a `/api/*` en el mismo origen y las redirige por servidor hacia `INTERNAL_API_BASE` (por defecto `http://127.0.0.1:8000` en desarrollo vía [`vite.config.ts`](GeoQuipuWeb/apps/web/vite.config.ts), o hacia `http://api:8000` en Docker vía [`hooks.server.ts`](GeoQuipuWeb/apps/web/src/hooks.server.ts)).

---

## 3. Instalación de Dependencias (Primera Vez)

Desde la carpeta `GeoQuipuWeb/`:

```powershell
cd GeoQuipuWeb
uv sync --all-packages
pnpm install --frozen-lockfile
```

*(Equivalente con `just`: `just setup`)*

---

## 4. Opción A · Ejecución Manual en Modo Desarrollo (Recomendada)

Esta modalidad levanta la base analítica en Docker y ejecuta la API y la web de forma nativa para iniciar rápido y ver cambios al instante. Necesitarás **2 o 3 terminales** abiertas dentro de `GeoQuipuWeb/`.

### Paso 4.1 — Levantar ClickHouse y Valkey (Docker)

```powershell
cd GeoQuipuWeb
docker compose up -d clickhouse valkey
```

*(Equivalente: `just up`)*

Verifica que ambos contenedores estén saludables (`healthy`):

```powershell
docker ps --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"
```

Debes ver `geoquipu-clickhouse` (`8123`, `9009`) y `geoquipu-valkey` (`6379`).

> [!NOTE]
> **Solo si levantas un volumen nuevo de ClickHouse desde cero** (por ejemplo, tras borrar volúmenes con `docker compose down -v`), carga las tablas y diccionarios de cada operativo del release [`dr-dev-r0`](GeoQuipuWeb/data/release/dr-dev-r0/manifest.json) usando el perfil ETL (y opcionalmente el crosswalk intercensal `ubigeo_crosswalk` hacia ClickHouse):
>
> ```powershell
> docker compose --profile etl run --rm etl load-olap --dataset censo_2017
> docker compose --profile etl run --rm etl load-olap --dataset censo_2025
> docker compose --profile etl run --rm etl harmonize --dataset censo_2017 --target-dataset censo_2025 --skip-tiles
> ```
> *(Los microdatos fila por fila son un paquete offline separado; ver [`IMPL-01 §4`](SDD/04_implementacion/01_etapa1_fundacion_y_etl_inei.md#4-recordatorio-operativo-descarga-de-microdatos-offline-pending_offline_bundle)).*

### Paso 4.2 — Iniciar el Backend FastAPI + QuipuBot SSE (Terminal 1)

```powershell
cd GeoQuipuWeb
uv run uvicorn geoquipu_api.main:app --reload --host 0.0.0.0 --port 8000
```

*(Equivalente: `just dev-api`)*

Verificaciones rápidas de la API:
- Salud del servicio (ClickHouse + Valkey + release): `http://127.0.0.1:8000/api/v1/health`
- Documentación interactiva OpenAPI: `http://127.0.0.1:8000/api/v1/docs`
- Métricas Prometheus/OpenMetrics: `http://127.0.0.1:8000/metrics`
- Servidor MCP Streamable HTTP: `http://127.0.0.1:8000/mcp`

### Paso 4.3 — Iniciar el Frontend SvelteKit (Terminal 2)

```powershell
cd GeoQuipuWeb
pnpm --filter @geoquipu/web dev
```

*(Equivalente: `just dev-web`)*

Abre tu navegador en:
- **Web local (Vite dev):** `http://localhost:5173`

### Paso 4.4 — Worker Dramatiq en Segundo Plano *(Opcional, Terminal 3)*

Cuando `Valkey` está activo, los análisis pesados que exceden el umbral síncrono y pasan a cola asíncrona (`HTTP 202` + consulta por `job_id`) los consume el worker Dramatiq. Para probar esa cola localmente en modo nativo:

```powershell
cd GeoQuipuWeb
uv run dramatiq geoquipu_api.jobs.actors --processes 1 --threads 2
```

*(En Windows, si prefieres no abrir una tercera terminal nativa para tareas pesadas en cola, puedes usar el contenedor Linux del worker con `docker compose --profile app up -d worker` o directamente la Opción B).*

---

## 5. Opción B · Todo Compilado con Docker Compose (`--profile app`)

Si prefieres ejecutar **toda la plataforma en contenedores** tal como se construye para producción (`clickhouse`, `valkey`, `api`, `worker` y `web` SvelteKit compilado con `@sveltejs/adapter-node`):

```powershell
cd GeoQuipuWeb
docker compose --profile app up -d --build
```

Una vez todos los servicios estén activos:
- **Web completa:** `http://localhost:3000`
- **API directa:** `http://127.0.0.1:8000/api/v1/health`

Para ver registros en vivo si algo falla:

```powershell
docker compose --profile app logs -f api web worker
```

---

## 6. Rutas Principales para Verificar en el Navegador

Con la web corriendo en `http://localhost:5173` (Opción A) o `http://localhost:3000` (Opción B), puedes recorrer las rutas principales:

- `/` — Portada y acceso rápido por territorios e indicadores.
- `/explorar` — Explorador nacional multi-escala (MapLibre + PMTiles + tabla sincronizada + gráficos).
- `/comparar` — Comparador intercensal armonizado `2017 ↔ 2025` (bloquea métricas `no_comparable`).
- `/laboratorio` — Laboratorio estadístico clásico y espacial (Wilson, Bayes empírico, Moran, LISA con FDR).
- `/territorio/dpto-08` — Ficha territorial oficial (por ejemplo, Cusco).
- `/metodologia` — Catálogo semántico de 30 métricas y notas metodológicas.
- `/acerca` — Fuentes INEI, términos de uso (`SUP-07`), citas APA/BibTeX, estado del release `dr-dev-r0` y licencias.
- Botón lateral **QuipuBot** — Cajón conversacional por SSE (requiere `GOOGLE_API_KEY` y modelos configurados en `GeoQuipuWeb/apps/api/.env`).

---

## 7. Comprobaciones Rápidas y Detención de Servicios

### Verificar salud y calidad manualmente

```powershell
# Respuesta esperada: status "ok", clickhouse_ok: true, valkey_ok: true
curl.exe http://127.0.0.1:8000/api/v1/health
```

Comandos útiles desde `GeoQuipuWeb/`:

```powershell
just catalog-check   # Valida el catálogo semántico YAML
just lint            # ruff, pyright, import-linter, svelte-check y eslint
just test            # pytest + vitest
just eval-core       # Evaluación determinista Inspect AI de QuipuBot (20 casos)
```

### Detener todo ordenadamente

1. En las terminales donde corren `uvicorn`, `vite dev` o `dramatiq`, presiona `Ctrl + C`.
2. Detén los contenedores Docker (conservando los datos cargados en ClickHouse):

   - **Si usaste Opción A:**
     ```powershell
     cd GeoQuipuWeb
     docker compose down
     ```
     *(Equivalente: `just down`)*

   - **Si usaste Opción B:**
     ```powershell
     cd GeoQuipuWeb
     docker compose --profile app down
     ```
