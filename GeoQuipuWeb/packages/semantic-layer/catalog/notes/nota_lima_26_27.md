# Codificación Especial de Lima en Censo 2025 (CCDD 26 y 27)

En los tabulados y cartografía de `censo_2025`, el INEI separa el ámbito departamental `15` (Lima) en dos códigos operativos `CCDD`:
- `26`: Lima Provincias (Región Lima, provincias `1502`–`1510`).
- `27`: Lima Metropolitana (provincia `1501` — 43 distritos).

Ambos ámbitos conservan sus códigos `UBIGEO` distritales `15xxxx` intactos. En la armonización intercensal `2017 ↔ 2025` y en las agregaciones departamentales estándar (`dpto:15`), `packages/harmonization` unifica automáticamente `26` y `27` hacia el departamento `15`.
