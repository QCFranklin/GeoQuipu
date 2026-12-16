# GeoQuipu

**Plataforma interactiva y asistente conversacional para el análisis verificable de datos censales 2017–2025 en el Perú**  
*Interactive platform and conversational assistant for verifiable analysis of 2017–2025 census data in Peru*

[![License: Apache-2.0](https://img.shields.io/badge/Code-Apache%202.0-0F766E)](LICENSE)
[![Catalog & Benchmark: CC-BY-4.0](https://img.shields.io/badge/Catalog%20%26%20Benchmark-CC%20BY%204.0-1E3A5F)](LICENSE)

- **Demostración web en vivo:** http://162.243.230.251
- **Guía paso a paso de ejecución local:** [EJECUCION_LOCAL.md](EJECUCION_LOCAL.md) y [GeoQuipuWeb/README.md](GeoQuipuWeb/README.md)

---

## Descripción general

**GeoQuipu** acerca las estadísticas públicas de los Censos Nacionales del Perú de **2017** y **2025** publicados por el Instituto Nacional de Estadística e Informática (**INEI**) mediante visualización cartográfica vectorial sincronizada y el asistente conversacional **QuipuBot** en español cotidiano, preservando exactitud aritmética, continuidad territorial a fronteras constantes y trazabilidad metodológica en cada cifra.

### Componentes verificados (`release dr-dev-r0`)

- **Armonización intercensal 2017–2025:** tabla de equivalencia territorial `ubigeo_crosswalk` con **1,896** correspondencias distritales a fronteras constantes (incluyendo recodificaciones administrativas como Lima Región `26` y Lima Metropolitana `27`, y escisiones distritales con conservación exacta de numeradores y denominadores).
- **Catálogo semántico en lenguaje cotidiano:** **30** indicadores censales certificados en siete dominios temáticos (12 de equivalencia *exacta*, 17 *homologados con cautela* y 1 *no comparable* con bloqueo automático de resta intercensal), compilados mediante árboles sintácticos (AST) con `SQLGlot` sobre `ClickHouse` en modo de solo lectura.
- **Rigor estadístico clásico y espacial:** intervalos de confianza de Wilson al 95 %, advertencias automáticas en denominadores pequeños (`n < 30`) y supresión por secreto estadístico, suavizamiento empírico de Bayes e indicadores espaciales (I de Moran global y clústeres LISA con control FDR de Benjamini-Hochberg sobre matrices tipo reina/`knn1`).
- **Asistente QuipuBot con auditoría determinista:** orquestado sobre **11 funciones tipadas** (con ejecución de SQL libre desactivada por diseño) y un filtro posterior que audita coincidencia numérica, año, atribución cifra-entidad, desambiguación de distritos homónimos, honestidad de alcance censal y adherencia no causal.
- **Evaluación reproducible (`GeoQuipu-Bench`):** conjunto abierto de **224** consultas ciudadanas en siete categorías para contrastar líneas base, ablaciones controladas y la arquitectura completa.

> **Alcance actual:** la versión `v0.1.0` (`dr-dev-r0`) cubre los Censos Nacionales 2017 y 2025 del INEI a escala nacional, departamental, provincial y distrital. La incorporación de encuestas muestrales de hogares (ENAHO/ENDES) y cartografía subdistrital a nivel de manzana corresponde a extensiones futuras.

---

## Estructura del repositorio

```text
GeoQuipu/
├── GeoQuipuWeb/
│   ├── apps/
│   │   ├── api/                 # FastAPI + Arrow IPC + QuipuBot (PydanticAI SSE) + MCP
│   │   └── web/                 # SvelteKit (Svelte 5) + MapLibre GL JS + PMTiles + deck.gl
│   ├── packages/
│   │   ├── core/                # Contratos tipados, configuración y AnalysisProvenance
│   │   ├── etl-inei/            # Pipeline ETL particionado, validación Pandera y carga OLAP
│   │   ├── harmonization/       # Reagregación intercensal a fronteras constantes
│   │   ├── semantic-layer/      # Catálogo YAML de 30 indicadores y compilador AST SQLGlot
│   │   ├── stats-classic/       # Intervalos de Wilson y suavizamiento empírico de Bayes
│   │   └── stats-spatial/       # Matrices espaciales .gal, Moran global y LISA con FDR
│   ├── evals/                   # GeoQuipu-Bench (224 casos), suite Inspect AI y ablaciones
│   ├── scripts/
│   │   ├── reproduce_paper.py   # Reproducción de cuadratura INEI, tablas y casos del artículo
│   │   ├── verify_e2e.py        # Verificación E2E y accesibilidad WCAG 2.2 AA (Playwright)
│   │   └── verify_rnf_load.py   # Prueba de concurrencia (50 usuarios simultáneos)
│   ├── tests/                   # Pruebas unitarias, dorados estadísticos e integración
│   └── infra/                   # Dockerfiles, Caddyfile, ClickHouse y docker-compose.prod.yml
├── CITATION.cff                 # Metadatos formales de citación científica
├── CONTRIBUTING.md              # Guía de contribución y controles de calidad
├── EJECUCION_LOCAL.md           # Instrucciones detalladas de instalación local
└── LICENSE                      # Apache-2.0 (código) y CC-BY-4.0 (catálogo y benchmark)
```

---

## Reproducción de pruebas y resultados del artículo

Requisitos: **Python 3.12** (`uv`), **Node.js 22** (`pnpm`) y **Docker** (opcional para levantar `ClickHouse` y `Valkey` en local).

```bash
cd GeoQuipuWeb

# 1. Instalar dependencias bloqueadas (uv.lock y pnpm-lock.yaml)
uv sync --frozen --all-packages
pnpm install --frozen-lockfile

# 2. Validar el catálogo semántico de 30 indicadores y contratos de arquitectura
uv run python -m geoquipu_semantic.cli check
uv run pytest
pnpm --filter @geoquipu/web test

# 3. Ejecutar GeoQuipu-Bench (224 consultas: líneas base B1-B3, ablaciones y B4)
uv run python evals/baselines.py

# 4. Reproducir tablas de cuadratura INEI, métricas experimentales y casos territoriales
uv run python scripts/reproduce_paper.py
```

---

## Licencia y atribución de fuentes

- **Código fuente y motores analíticos:** [Apache License 2.0](LICENSE).
- **Catálogo semántico y conjunto `GeoQuipu-Bench`:** [Creative Commons Attribution 4.0 International (CC-BY-4.0)](LICENSE).
- **Datos estadísticos primarios:** provenientes de fuentes públicas oficiales del **Instituto Nacional de Estadística e Informática (INEI, Perú)**. El repositorio no redistribuye microdatos individuales identificables.

## Cómo citar

Consulta [CITATION.cff](CITATION.cff) o emplea la siguiente referencia:

> Queccara Condori, F., & Torres Cruz, F. (2026). *GeoQuipu como plataforma interactiva y asistente conversacional para el análisis verificable de datos censales 2017–2025 en el Perú* [Software]. Universidad Nacional del Altiplano. https://github.com/QCFranklin/GeoQuipu
