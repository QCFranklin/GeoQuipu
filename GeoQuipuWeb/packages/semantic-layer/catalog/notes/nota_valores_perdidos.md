# Tratamiento de Valores Perdidos, No Aplica y NS/NR

En las bases censales del INEI (`CPV2017DI` y `CPV2025DI`):
- Los registros fuera del universo de pregunta (p. ej., menores de edad en preguntas educativas/laborales o viviendas desocupadas en servicios básicos) se codifican como `NULL` y **quedan excluidos tanto del numerador como del denominador**.
- Las respuestas explícitas *No sabe / No responde* (`NS/NR`) se excluyen del denominador en indicadores sobre población declarante (p. ej., autoidentificación étnica o lengua materna) y quedan documentadas en la procedencia (`n_excluded_or_missing`).
- Ninguna tasa se promedia entre territorios; las agregaciones superiores siempre suman primero `num` y `den` brutos.
