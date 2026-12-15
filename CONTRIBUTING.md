# Guía de Contribución (`CONTRIBUTING.md`)

¡Gracias por contribuir a **GeoQuipu**! Toda contribución debe respetar las reglas de rigor estadístico, privacidad y arquitectura descritas en [AGENTS.md](AGENTS.md) y en `SDD/`.

## 1. Requisitos de Entorno

- **Python 3.12 + `uv`:** `cd GeoQuipuWeb && uv sync --all-packages`
- **Frontend (`pnpm`):** `cd GeoQuipuWeb && pnpm install --frozen-lockfile`
- **Pre-commit / Linters:** `just lint` (`ruff`, `pyright`, `import-linter`, `svelte-check`, `eslint`)

## 2. Cómo Añadir Nuevas Métricas al Catálogo Semántico

1. Edita el YAML del dominio correspondiente en `GeoQuipuWeb/packages/semantic-layer/catalog/metrics/`.
2. Incluye obligatoriamente `sinonimos`, `plain_explanation`, `decision_use_cases` y `interpretation_warnings` en español ciudadano claro.
3. Si la métrica corresponde a encuesta (`enaho_*`), especifica `definicion_encuesta` y habilita **únicamente** los niveles `pais` y `departamento`.
4. Ejecuta `just catalog-check` y `uv run pytest tests/unit/test_semantic_layer.py`.

## 3. Cómo Añadir Casos de Regresión a `GeoQuipu-Bench`

1. Toda falla detectada en producción o en auditorías humanas se registra como nuevo caso en `GeoQuipuWeb/evals/datasets/` con doble etiquetado independiente (`annotator_1`, `annotator_2`).
2. Verifica con `just eval-core` y `just eval-bench`.

## 4. Reproducibilidad de Tablas Científicas

```powershell
cd GeoQuipuWeb
just lint
just test
just eval-core
just reproduce-paper
```

Los reportes generados se escriben en `GeoQuipuWeb/evals/reports/latest/`.
