"""Respaldo SQL SELECT validado por AST (`execute_safe_sql`) [SPEC-03 §5]."""

from __future__ import annotations

import time
from typing import Any

import sqlglot
from sqlglot import exp

from geoquipu_api.deps import AppContainer
from geoquipu_core import AnalysisPreconditionFailedError, AnalysisProvenance

_SAFE_SQL_TABLES: frozenset[str] = frozenset(
    {
        "agregados_territoriales",
        "metric_agregados",
        "ubigeo_crosswalk",
        "dict_territorios",
        "dict_codigos_variables",
    }
)
_DISALLOWED_SQL_NODES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Create,
    exp.Alter,
    exp.Command,
)
_SAFE_SQL_MAX_LIMIT = 500


def execute_safe_sql(container: AppContainer, sql: str) -> dict[str, Any]:
    """Respaldo SQL AST-validado de solo lectura; deshabilitado por defecto [SPEC-03 §5]."""
    if not container.settings.quipubot_sql_fallback:
        raise AnalysisPreconditionFailedError(
            "La herramienta `execute_safe_sql` está deshabilitada por política de seguridad "
            "(QUIPUBOT_SQL_FALLBACK=false)."
        )
    if container.clickhouse_client is None:
        raise AnalysisPreconditionFailedError("ClickHouse no está disponible.")

    try:
        parsed = sqlglot.parse(sql, read="clickhouse")
    except Exception as exc:
        raise AnalysisPreconditionFailedError(f"SQL inválido: {exc}") from exc

    if len(parsed) != 1 or parsed[0] is None:
        raise AnalysisPreconditionFailedError("Solo se permite una sentencia SELECT única.")
    stmt = parsed[0]
    if not isinstance(stmt, exp.Select):
        raise AnalysisPreconditionFailedError("Solo se permiten consultas SELECT de solo lectura.")
    for disallowed in _DISALLOWED_SQL_NODES:
        if stmt.find(disallowed) is not None:
            raise AnalysisPreconditionFailedError("La consulta contiene operaciones prohibidas.")

    cte_names = {cte.alias_or_name for cte in stmt.ctes if cte.alias_or_name}
    referenced = {
        tbl.name for tbl in stmt.find_all(exp.Table) if tbl.name and tbl.name not in cte_names
    }
    if not referenced or not referenced.issubset(_SAFE_SQL_TABLES):
        disallowed_tables = sorted(referenced - _SAFE_SQL_TABLES)
        raise AnalysisPreconditionFailedError(
            f"Tablas fuera de lista blanca permitida: {', '.join(disallowed_tables)}."
        )

    limit_node = stmt.args.get("limit")
    applied_limit = _SAFE_SQL_MAX_LIMIT
    if isinstance(limit_node, exp.Limit) and isinstance(limit_node.expression, exp.Literal):
        try:
            applied_limit = min(int(limit_node.expression.this), _SAFE_SQL_MAX_LIMIT)
        except ValueError:
            applied_limit = _SAFE_SQL_MAX_LIMIT
    safe_stmt = stmt.limit(applied_limit)
    rendered_sql = safe_stmt.sql(dialect="clickhouse")

    t0 = time.perf_counter()
    res = container.clickhouse_client.query(rendered_sql)
    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    cols = list(res.column_names)
    rows = [dict(zip(cols, r, strict=True)) for r in res.result_rows]
    provenance = AnalysisProvenance(
        release_id=container.settings.geoquipu_data_release,
        catalog_version=container.catalog.catalog_version,
        dataset_id="censo_2017",
        metric_id="sql_fallback",
        metric_version=1,
        geo_level="personalizado",
        territory_scope="pais:PER",
        source_table=",".join(sorted(referenced)),
        n_units=len(rows),
        n_units_suppressed=0,
        n_observations_valid=len(rows),
        n_excluded_or_missing=0,
        statistical_methods=["sql_read_only_ast"],
        warnings=["Resultado vía fallback SQL validado por AST; prefiera métricas del catálogo."],
        citation="INEI — Censos Nacionales",
        execution_ms=max(0, elapsed_ms),
    )
    return {
        "sql": rendered_sql,
        "columns": cols,
        "rows": rows,
        "provenance": provenance.model_dump(mode="json"),
    }
