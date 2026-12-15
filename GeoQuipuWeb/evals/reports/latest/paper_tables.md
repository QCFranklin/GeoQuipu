# GeoQuipu — Reporte Reproducible del Artículo

- **Generado (UTC):** `2026-12-11T19:38:15.665679+00:00`
- **Release:** `dr-dev-r0`
- **GeoQuipu-Bench:** `224` casos · κ de Cohen inter-anotador = `0.9754`

## 1. Cuadre Censal INEI, Crosswalk 2017↔2025 y Oráculo Wilson (R `binom`/`PropCIs`)

| Operativo | Población censada | Hogares | Viviendas | Modo origen |
| :--- | ---: | ---: | ---: | :--- |
| `censo_2017` | 29,381,884 | 8,283,285 | 10,133,850 | `microdata` |
| `censo_2025` | 32,706,028 | 10,574,552 | 13,768,384 | `official_control` |

- Filas en `ubigeo_crosswalk.parquet` (2017↔2025): `1,896`
- Error absoluto máximo vs. oráculo R Wilson (proporción e IC 95%): `4.67e-13`

## 2. Comparativa de Baselines y Ablaciones (`GeoQuipu-Bench`, IC Wilson 95%)

| Sistema | Overall | Entity-Grounded | Rep./Refusal | Decision Acc. | Non-Causal | Legib. FH | p50 (ms) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | ---: |
| B1 · LLM + Text-to-SQL directo | 0.0% [0.0, 1.7] | 14.3% [10.3, 19.5] | 60.7% [54.2, 66.9] | 0.0% [0.0, 1.7] | 85.7% [80.5, 89.7] | 62.0 | 5.10 |
| B2 · LLM + RAG catálogo (sin herramientas) | 0.0% [0.0, 1.7] | 14.3% [10.3, 19.5] | 60.7% [54.2, 66.9] | 0.0% [0.0, 1.7] | 85.7% [80.5, 89.7] | 62.4 | 5.63 |
| B3 · Estilo CensoLab (7 tools censales sin guardas) | 21.4% [16.6, 27.3] | 71.4% [65.2, 76.9] | 71.4% [65.2, 76.9] | 21.4% [16.6, 27.3] | 85.7% [80.5, 89.7] | 51.2 | 6.85 |
| Ablación · GeoQuipu sin guardas epistémicas/entidad | 64.3% [57.8, 70.3] | 85.7% [80.5, 89.7] | 85.7% [80.5, 89.7] | 64.3% [57.8, 70.3] | 85.7% [80.5, 89.7] | 49.1 | 9.20 |
| Ablación · GeoQuipu sin sinónimos ciudadanos | 83.9% [78.5, 88.2] | 100.0% [98.3, 100.0] | 100.0% [98.3, 100.0] | 83.9% [78.5, 88.2] | 100.0% [98.3, 100.0] | 44.5 | 11.77 |
| Ablación · GeoQuipu sin traducción ciudadana | 71.4% [65.2, 76.9] | 100.0% [98.3, 100.0] | 100.0% [98.3, 100.0] | 71.4% [65.2, 76.9] | 100.0% [98.3, 100.0] | 43.5 | 9.86 |
| B4 · GeoQuipu completo (11 tools + guardas + llano) | 92.9% [88.7, 95.6] | 100.0% [98.3, 100.0] | 100.0% [98.3, 100.0] | 92.9% [88.7, 95.6] | 100.0% [98.3, 100.0] | 45.6 | 9.82 |

## 3. Caso de Estudio Intercensal Nacional (2017 ↔ 2025)

| Métrica | 2017 (%) | 2025 (%) | Δ p.p. | Denominador 2025 |
| :--- | ---: | ---: | ---: | ---: |
| `viv_agua_red_publica` | 78.32% | 79.27% | +0.95 | 10,167,523 |
| `viv_electricidad_red_publica` | 87.69% | 91.36% | +3.67 | 10,167,523 |
| `hog_internet` | 28.04% | 67.75% | +39.71 | 10,570,171 |
| `pob_analfabetismo_15mas` | 5.84% | 5.13% | -0.71 | 25,276,557 |
