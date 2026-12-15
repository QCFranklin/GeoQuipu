"""Compilador SQLGlot AST sin concatenación de cadenas para métricas certificadas [SPEC-03 §1.2]."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Literal

import sqlglot
from sqlglot import exp

from geoquipu_core import (
    AnalysisPreconditionFailedError,
    DatasetNotFoundError,
    GeoLevel,
    MetricNotAvailableError,
    MetricNotFoundError,
    parse_geo_id,
)
from geoquipu_semantic.schema.models import (
    DEFAULT_SOURCE_TABLE,
    MetricSpec,
    MetricType,
    SemanticCatalog,
)
from geoquipu_semantic.validator import DERIVED_TABLE_COLUMNS, parse_safe_predicate

DialectName = Literal["clickhouse", "duckdb"]
QueryMode = Literal["auto", "microdata", "aggregated"]

_SAFE_TABLE_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
_MICRODATA_GEO_LEVELS: frozenset[GeoLevel] = frozenset(
    {
        GeoLevel.PAIS,
        GeoLevel.DEPARTAMENTO,
        GeoLevel.PROVINCIA,
        GeoLevel.DISTRITO,
    }
)


@dataclass(frozen=True, slots=True)
class CompiledQuery:
    """Resultado determinista de compilación AST para ClickHouse o DuckDB."""

    dataset_id: str
    metric_id: str
    geo_level: GeoLevel
    parent_geo_id: str | None
    mode: Literal["microdata", "aggregated"]
    dialect: DialectName
    source_table: str
    sql: str
    query_hash: str


def _parse_geo_level(geo_level: GeoLevel | str) -> GeoLevel:
    if isinstance(geo_level, GeoLevel):
        return geo_level
    try:
        return GeoLevel(geo_level)
    except ValueError as exc:
        raise AnalysisPreconditionFailedError(
            f"Nivel geográfico no soportado: `{geo_level}`."
        ) from exc


def _json_extract_ast(col_name: str, dialect: DialectName) -> exp.Expr:
    if dialect == "clickhouse":
        raw_str = exp.Anonymous(
            this="JSONExtractString",
            expressions=[exp.column("attrs_json"), exp.Literal.string(col_name)],
        )
        return exp.Anonymous(this="toInt64OrNull", expressions=[raw_str])

    raw_duck = exp.Anonymous(
        this="json_extract_string",
        expressions=[exp.column("attrs_json"), exp.Literal.string(f"$.{col_name}")],
    )
    return exp.TryCast(this=raw_duck, to=exp.DataType.build("BIGINT"))


def _rewrite_columns_for_attrs_json(
    tree: exp.Expr,
    derived_cols: set[str],
    dialect: DialectName,
) -> exp.Expr:
    def _transform(node: exp.Expr) -> exp.Expr:
        if isinstance(node, exp.Column):
            col_name = node.name.strip().lower()
            if col_name in derived_cols:
                return exp.column(col_name)
            return _json_extract_ast(col_name, dialect)
        return node

    return tree.transform(_transform)


def _geo_expressions_microdata(
    geo_level: GeoLevel,
    dialect: DialectName,
) -> tuple[exp.Expr, exp.Expr, list[exp.Expr]]:
    """Retorna (geo_id_expr, parent_geo_id_expr, group_by_exprs) sin joins."""
    if geo_level == GeoLevel.PAIS:
        geo_expr = exp.Literal.string("pais:PER")
        parent_expr: exp.Expr = exp.Null()
        return geo_expr, parent_expr, []

    if geo_level == GeoLevel.DEPARTAMENTO:
        geo_expr = exp.Concat(
            expressions=[exp.Literal.string("dpto:"), exp.column("ccdd")],
            safe=False,
        )
        parent_expr = exp.Literal.string("pais:PER")
        return geo_expr, parent_expr, [exp.column("ccdd")]

    if geo_level == GeoLevel.PROVINCIA:
        geo_expr = exp.Concat(
            expressions=[exp.Literal.string("prov:"), exp.column("cod_prov")],
            safe=False,
        )
        parent_expr = exp.Concat(
            expressions=[exp.Literal.string("dpto:"), exp.column("ccdd")],
            safe=False,
        )
        return geo_expr, parent_expr, [exp.column("cod_prov"), exp.column("ccdd")]

    if geo_level == GeoLevel.DISTRITO:
        geo_expr = exp.column("geo_id")
        parent_expr = exp.Concat(
            expressions=[exp.Literal.string("prov:"), exp.column("cod_prov")],
            safe=False,
        )
        return geo_expr, parent_expr, [exp.column("geo_id"), exp.column("cod_prov")]

    raise MetricNotAvailableError(
        f"La compilación sobre microdatos planos aún no soporta el nivel `{geo_level.value}`."
    )


def _parent_filter_microdata(parent_geo_id: str | None) -> exp.Expr | None:
    if parent_geo_id is None:
        return None
    try:
        parsed = parse_geo_id(parent_geo_id)
    except ValueError as exc:
        raise AnalysisPreconditionFailedError(str(exc)) from exc

    if parsed.geo_level == GeoLevel.PAIS:
        return None
    if parsed.geo_level == GeoLevel.DEPARTAMENTO:
        return exp.EQ(this=exp.column("ccdd"), expression=exp.Literal.string(parsed.code))
    if parsed.geo_level == GeoLevel.PROVINCIA:
        return exp.EQ(this=exp.column("cod_prov"), expression=exp.Literal.string(parsed.code))
    if parsed.geo_level == GeoLevel.DISTRITO:
        return exp.EQ(this=exp.column("geo_id"), expression=exp.Literal.string(parent_geo_id))

    raise AnalysisPreconditionFailedError(
        f"Filtro parent_geo_id no soportado en microdatos: `{parent_geo_id}`."
    )


def _case_one_or_zero(condition: exp.Expr) -> exp.Sum:
    case_expr = exp.Case(
        ifs=[exp.If(this=condition, true=exp.Literal.number(1))],
        default=exp.Literal.number(0),
    )
    return exp.Sum(this=case_expr)


def _build_microdata_select(
    *,
    dataset_id: str,
    metric: MetricSpec,
    geo_level: GeoLevel,
    parent_geo_id: str | None,
    source_table: str,
    dialect: DialectName,
) -> exp.Select:
    avail = metric.datasets[dataset_id]
    assert avail.definicion is not None
    defn = avail.definicion
    derived_cols = DERIVED_TABLE_COLUMNS[metric.entity]

    univ_ast, _ = parse_safe_predicate(
        defn.universe, context=f"{metric.metric_id}.{dataset_id}.universe"
    )
    num_ast, _ = parse_safe_predicate(
        defn.numerator, context=f"{metric.metric_id}.{dataset_id}.numerator"
    )
    den_ast, _ = parse_safe_predicate(
        defn.denominator, context=f"{metric.metric_id}.{dataset_id}.denominator"
    )

    univ_rw = _rewrite_columns_for_attrs_json(univ_ast, derived_cols, dialect)
    num_rw = _rewrite_columns_for_attrs_json(num_ast, derived_cols, dialect)
    den_rw = _rewrite_columns_for_attrs_json(den_ast, derived_cols, dialect)

    den_cond = exp.And(
        this=exp.Paren(this=univ_rw),
        expression=exp.Paren(this=den_rw),
    )
    if metric.type == MetricType.PROPORTION:
        num_cond = exp.And(
            this=exp.Paren(this=den_cond),
            expression=exp.Paren(this=num_rw),
        )
    else:
        num_cond = exp.And(
            this=exp.Paren(this=univ_rw),
            expression=exp.Paren(this=num_rw),
        )

    geo_expr, parent_expr, group_exprs = _geo_expressions_microdata(geo_level, dialect)

    num_sum = exp.Cast(this=_case_one_or_zero(num_cond), to=exp.DataType.build("DOUBLE"))
    den_sum = exp.Cast(this=_case_one_or_zero(den_cond), to=exp.DataType.build("DOUBLE"))
    total_rows = exp.Count(this=exp.Star())
    valid_den_rows = _case_one_or_zero(den_cond)
    excl_expr = exp.Sub(this=total_rows, expression=valid_den_rows)

    where_expr: exp.Expr = exp.EQ(
        this=exp.column("dataset_id"),
        expression=exp.Literal.string(dataset_id),
    )
    parent_pred = _parent_filter_microdata(parent_geo_id)
    if parent_pred is not None:
        where_expr = exp.And(this=where_expr, expression=parent_pred)

    select_stmt = (
        exp.select(
            exp.alias_(geo_expr, "geo_id"),
            exp.alias_(parent_expr, "parent_geo_id"),
            exp.alias_(num_sum, "num"),
            exp.alias_(den_sum, "den"),
            exp.alias_(excl_expr, "n_excluded"),
        )
        .from_(exp.table_(source_table))
        .where(where_expr)
    )
    if group_exprs:
        select_stmt = select_stmt.group_by(*group_exprs)
    return select_stmt.order_by(exp.column("geo_id"))


def _build_aggregated_select(
    *,
    dataset_id: str,
    metric: MetricSpec,
    geo_level: GeoLevel,
    parent_geo_id: str | None,
    source_table: str,
) -> exp.Select:
    if parent_geo_id is not None:
        try:
            parsed = parse_geo_id(parent_geo_id)
        except ValueError as exc:
            raise AnalysisPreconditionFailedError(str(exc)) from exc
    else:
        parsed = None

    predicates: list[exp.Expr] = [
        exp.EQ(this=exp.column("dataset_id"), expression=exp.Literal.string(dataset_id)),
        exp.EQ(this=exp.column("metric_id"), expression=exp.Literal.string(metric.metric_id)),
        exp.EQ(this=exp.column("geo_level"), expression=exp.Literal.string(geo_level.value)),
    ]
    if parent_geo_id is not None and parsed is not None:
        if parsed.geo_level == GeoLevel.PAIS:
            pass
        elif parsed.geo_level == geo_level:
            predicates.append(
                exp.EQ(
                    this=exp.column("geo_id"),
                    expression=exp.Literal.string(parent_geo_id),
                )
            )
        elif parsed.geo_level == GeoLevel.DEPARTAMENTO and geo_level == GeoLevel.DISTRITO:
            predicates.append(
                exp.Like(
                    this=exp.column("geo_id"),
                    expression=exp.Literal.string(f"dist:{parsed.code}%"),
                )
            )
        else:
            predicates.append(
                exp.EQ(
                    this=exp.column("parent_geo_id"),
                    expression=exp.Literal.string(parent_geo_id),
                )
            )

    where_expr = predicates[0]
    for pred in predicates[1:]:
        where_expr = exp.And(this=where_expr, expression=pred)

    return (
        exp.select(
            exp.column("geo_id"),
            exp.column("parent_geo_id"),
            exp.alias_(exp.Cast(this=exp.column("num"), to=exp.DataType.build("DOUBLE")), "num"),
            exp.alias_(exp.Cast(this=exp.column("den"), to=exp.DataType.build("DOUBLE")), "den"),
            exp.alias_(exp.column("n_excluded"), "n_excluded"),
        )
        .from_(exp.table_(source_table))
        .where(where_expr)
        .order_by(exp.column("geo_id"))
    )


def _assert_single_dataset_isolated_ast(stmt: exp.Select, dataset_id: str) -> None:
    """Garantiza invariante D-04: consulta de lectura, sin joins y aislada por dataset_id."""
    if list(stmt.find_all(exp.Join)):
        raise ValueError("Violación de invariante: las consultas compiladas no pueden usar JOIN.")
    where_clause = stmt.args.get("where")
    if where_clause is None:
        raise ValueError("Violación D-04: falta cláusula WHERE en consulta compilada.")

    found_dataset_filter = any(
        isinstance(eq.this, exp.Column)
        and eq.this.name.lower() == "dataset_id"
        and isinstance(eq.expression, exp.Literal)
        and eq.expression.this == dataset_id
        for eq in where_clause.find_all(exp.EQ)
    )
    if not found_dataset_filter:
        raise ValueError(
            f"Violación D-04: falta predicado `dataset_id = '{dataset_id}'` en WHERE."
        )


def compile_metric(
    catalog: SemanticCatalog,
    dataset_id: str,
    metric_id: str,
    geo_level: GeoLevel | str,
    parent_geo_id: str | None = None,
    *,
    dialect: DialectName = "clickhouse",
    mode: QueryMode = "auto",
) -> CompiledQuery:
    """Compila una métrica del catálogo a SQL AST verificado para ClickHouse o DuckDB."""
    census = catalog.get_census(dataset_id)
    if census is None:
        raise DatasetNotFoundError(f"Operativo no encontrado en catálogo: `{dataset_id}`.")

    metric = catalog.get_metric(metric_id)
    if metric is None:
        raise MetricNotFoundError(f"Métrica no encontrada en catálogo: `{metric_id}`.")

    avail = metric.datasets.get(dataset_id)
    if avail is None or not avail.disponible or avail.definicion is None:
        motivo = (
            avail.motivo_no_disponible if avail and avail.motivo_no_disponible else "no declarada"
        )
        raise MetricNotAvailableError(
            f"La métrica `{metric_id}` no está disponible para `{dataset_id}` ({motivo})."
        )

    level = _parse_geo_level(geo_level)
    allowed_levels = avail.niveles_habilitados or census.niveles_geograficos
    if level not in allowed_levels:
        raise MetricNotAvailableError(
            f"Nivel `{level.value}` no habilitado para `{metric_id}` en `{dataset_id}`."
        )

    resolved_mode: Literal["microdata", "aggregated"]
    if mode == "auto":
        if (
            level in _MICRODATA_GEO_LEVELS
            or census.microdata_status == "pending_offline_bundle"
        ):
            resolved_mode = "aggregated"
        else:
            resolved_mode = "microdata"
    else:
        resolved_mode = mode

    if resolved_mode == "microdata":
        source_table = (
            avail.definicion.source_table
            or census.tablas_microdatos.get(metric.entity.value)
            or DEFAULT_SOURCE_TABLE[metric.entity]
        )
        if not _SAFE_TABLE_RE.match(source_table):
            raise ValueError(f"Nombre de tabla inválido: `{source_table}`")
        stmt = _build_microdata_select(
            dataset_id=dataset_id,
            metric=metric,
            geo_level=level,
            parent_geo_id=parent_geo_id,
            source_table=source_table,
            dialect=dialect,
        )
    else:
        source_table = census.tabla_agregados
        if not _SAFE_TABLE_RE.match(source_table):
            raise ValueError(f"Nombre de tabla inválido: `{source_table}`")
        stmt = _build_aggregated_select(
            dataset_id=dataset_id,
            metric=metric,
            geo_level=level,
            parent_geo_id=parent_geo_id,
            source_table=source_table,
        )

    _assert_single_dataset_isolated_ast(stmt, dataset_id)
    sql = stmt.sql(dialect=dialect)
    # Re-parsear el SQL emitido garantiza ausencia de sintaxis inválida o sentencias múltiples.
    reparsed = sqlglot.parse(sql, read=dialect)
    if len(reparsed) != 1 or not isinstance(reparsed[0], exp.Select):
        raise ValueError("El compilador debe emitir exactamente una sentencia SELECT.")

    query_hash = hashlib.sha256(sql.encode("utf-8")).hexdigest()[:16]
    return CompiledQuery(
        dataset_id=dataset_id,
        metric_id=metric_id,
        geo_level=level,
        parent_geo_id=parent_geo_id,
        mode=resolved_mode,
        dialect=dialect,
        source_table=source_table,
        sql=sql,
        query_hash=query_hash,
    )
