# Secreto Estadístico y Confidencialidad Territorial

Para resguardar el secreto estadístico establecido por la Ley del Sistema Estadístico Nacional del Perú (D.L. 604) y prevenir la reidentificación de personas u hogares en unidades subdistritales (centros poblados, zonas o manzanas censales), GeoQuipu suprime cualquier celda cuyo denominador o conteo válido sea inferior a `GEOQUIPU_MIN_CELL` (por defecto `10`).

Cuando una celda se marca como `suppressed`:
- No se muestran tasas, conteos exactos ni intervalos de confianza para esa unidad.
- Si el denominador se ubica entre `GEOQUIPU_MIN_CELL` y `29` (`< 30`), se agrega además la bandera `low_reliability` como advertencia interpretativa de alta varianza muestral/binomial en área pequeña.
