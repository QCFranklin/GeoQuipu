# GeoQuipuWeb — Guía Rápida de Pruebas Locales

Monorepo de la plataforma **GeoQuipu** (ETL INEI, capa semántica, armonización intercensal, motores estadísticos clásico/espacial, API FastAPI + QuipuBot SSE + MCP y frontend SvelteKit).

## 1. Seguridad de Configuración (Backend vs Frontend)

- **Todas las credenciales, contraseñas de base de datos y API keys LLM viven exclusivamente en el backend:** `GeoQuipuWeb/apps/api/.env` (archivo ignorado por `.gitignore` y `.dockerignore`).
- La plantilla versionada sin secretos del backend está en [apps/api/.env.example](apps/api/.env.example).
- La plantilla raíz [.env.example](.env.example) conserva únicamente puertos y parámetros no sensibles de Docker Compose.
- **Cero secretos en el frontend (`apps/web/`):** `apps/web/` no lee archivos `.env` con credenciales ni variables `PUBLIC_*` sensibles. Todas las llamadas del navegador van a `/api/*` en el mismo origen y se reenvían desde servidor (`hooks.server.ts` / proxy Vite) usando únicamente `INTERNAL_API_BASE` (por defecto `http://127.0.0.1:8000`).

## 2. Arranque para Pruebas Locales

Desde `GeoQuipuWeb/`:

1. **Preparar entorno backend local** (si aún no existe `apps/api/.env`):
   ```powershell
   Copy-Item apps/api/.env.example apps/api/.env
   ```
   Edita `apps/api/.env` con tus credenciales locales y proveedor LLM (por ejemplo `QUIPUBOT_MODEL_FAST`, `QUIPUBOT_MODEL_MAIN` y `GOOGLE_API_KEY`).

2. **Levantar ClickHouse y Valkey locales (Docker):**
   ```powershell
   just up
   ```

3. **Iniciar el backend FastAPI + QuipuBot SSE (terminal 1):**
   ```powershell
   just dev-api
   ```
   - Salud del servicio: `http://127.0.0.1:8000/api/v1/health`
   - Documentación OpenAPI: `http://127.0.0.1:8000/api/v1/docs`
   - MCP Streamable HTTP: `http://127.0.0.1:8000/mcp`

4. **Iniciar el frontend SvelteKit (terminal 2):**
   ```powershell
   just dev-web
   ```
   - Aplicación web local: `http://localhost:5173` (proxy automático `/api/*` → `http://127.0.0.1:8000`).

## 3. Verificación y Calidad

```powershell
just catalog-check   # Valida catálogo semántico YAML y exporta JSON Schemas
just lint            # ruff, pyright, import-linter, svelte-check y eslint
just test            # Suite Python (pytest) + Frontend (vitest) determinista
just eval-core       # Suite Inspect AI VER-02 (20 casos)
```
