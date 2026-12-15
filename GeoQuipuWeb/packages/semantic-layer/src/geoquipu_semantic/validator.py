"""Validador integral del catálogo semántico contra AST SQLGlot y diccionarios INEI."""

from __future__ import annotations

import sqlglot
from sqlglot import exp

from geoquipu_semantic.loader import ENTITY_TO_INEI_TABLE
from geoquipu_semantic.schema.models import AnalysisUnit, SemanticCatalog

DERIVED_TABLE_COLUMNS: dict[AnalysisUnit, set[str]] = {
    AnalysisUnit.VIVIENDA: {
        "d_area",
        "d_es_vivienda_particular",
        "d_es_vivienda_ocupada_presentes",
        "n_personas",
    },
    AnalysisUnit.HOGAR: {
        "d_area",
        "d_es_vivienda_particular",
        "d_es_vivienda_ocupada_presentes",
        "n_ninos_6_12_no_asisten",
    },
    AnalysisUnit.PERSONA: {
        "d_area",
        "d_es_vivienda_particular",
        "d_es_vivienda_ocupada_presentes",
        "d_sexo",
        "d_grupo_quinquenal",
        "d_grupo_edad_funcional",
        "d_mayor_15",
        "d_es_alfabeta_15m",
    },
}

PARENT_ENTITIES: dict[AnalysisUnit, tuple[str, ...]] = {
    AnalysisUnit.VIVIENDA: (),
    AnalysisUnit.HOGAR: ("viviendas",),
    AnalysisUnit.PERSONA: ("viviendas", "hogares"),
}

_ALLOWED_SQL_NODES: tuple[type[exp.Expr], ...] = (
    exp.Add,
    exp.And,
    exp.Between,
    exp.Boolean,
    exp.Cast,
    exp.Coalesce,
    exp.Column,
    exp.DataType,
    exp.Div,
    exp.EQ,
    exp.GT,
    exp.GTE,
    exp.Identifier,
    exp.In,
    exp.Is,
    exp.LT,
    exp.LTE,
    exp.Literal,
    exp.Mul,
    exp.NEQ,
    exp.Not,
    exp.Null,
    exp.Nullif,
    exp.Or,
    exp.Paren,
    exp.Sub,
)


def parse_safe_predicate(sql_expr: str, *, context: str) -> tuple[exp.Expr, set[str]]:
    """Parsea un predicado SQL verificando AST seguro y retornando columnas referenciadas."""
    try:
        parsed_list = sqlglot.parse(sql_expr, read="duckdb")
    except sqlglot.ParseError as exc:
        raise ValueError(f"Error de sintaxis SQL en {context}: {exc}") from exc

    if len(parsed_list) != 1 or parsed_list[0] is None:
        raise ValueError(f"{context} debe contener exactamente una expresión SQL.")
    tree = parsed_list[0]

    columns: set[str] = set()
    for node in tree.walk():
        if not isinstance(node, _ALLOWED_SQL_NODES):
            raise ValueError(
                f"Nodo SQL no permitido `{type(node).__name__}` en {context}: `{sql_expr}`"
            )
        if isinstance(node, exp.Column):
            if node.table:
                raise ValueError(
                    f"Referencia calificada `{node.sql()}` no permitida en {context}; "
                    "las fórmulas deben operar sobre una sola tabla plana."
                )
            columns.add(node.name.strip().lower())

    return tree, columns


def validate_catalog(
    catalog: SemanticCatalog,
    *,
    dictionaries: dict[str, dict[str, set[str]]] | None = None,
    check_dictionaries: bool = True,
) -> list[str]:
    """Valida reglas estructurales, AST SQL y variables INEI del catálogo."""
    errors: list[str] = []

    for ds_id, census in catalog.censuses.items():
        for nota_id in census.nota_ids:
            if nota_id not in catalog.notes:
                errors.append(f"Censo `{ds_id}` referencia nota inexistente `{nota_id}`.")

    for metric_id, metric in catalog.metrics.items():
        for nota_id in metric.nota_ids:
            if nota_id not in catalog.notes:
                errors.append(f"Métrica `{metric_id}` referencia nota inexistente `{nota_id}`.")

        inei_table = ENTITY_TO_INEI_TABLE[metric.entity.value]
        derived_cols = DERIVED_TABLE_COLUMNS[metric.entity]
        parent_tables = PARENT_ENTITIES[metric.entity]

        for ds_id, avail in metric.datasets.items():
            if ds_id not in catalog.censuses:
                errors.append(f"Métrica `{metric_id}` declara dataset desconocido `{ds_id}`.")
                continue
            if not avail.disponible:
                continue
            ds_spec = catalog.censuses[ds_id]
            if avail.definicion_encuesta is not None:
                defn_s = avail.definicion_encuesta
                if ds_spec.dataset_kind != "encuesta":
                    errors.append(
                        f"{metric_id}.{ds_id}: `definicion_encuesta` solo aplica a "
                        "operativos tipo encuesta."
                    )
                survey_cols: set[str] = set()
                expr_parts: list[tuple[str, str]] = [
                    ("universe", defn_s.universe),
                    ("value_expr", defn_s.value_expr),
                ]
                if defn_s.denominator_expr:
                    expr_parts.append(("denominator_expr", defn_s.denominator_expr))
                if defn_s.weight_col:
                    expr_parts.append(("weight_col", defn_s.weight_col))
                for part_name, expr_text in expr_parts:
                    try:
                        _, cols = parse_safe_predicate(
                            expr_text,
                            context=f"{metric_id}.{ds_id}.{part_name}",
                        )
                        survey_cols.update(cols)
                    except ValueError as exc:
                        errors.append(str(exc))

                declared_s = set(defn_s.vars_required)
                undeclared_s = survey_cols - declared_s
                if undeclared_s:
                    errors.append(
                        f"{metric_id}.{ds_id}: columnas SQL de encuesta no declaradas en "
                        f"vars_required: {sorted(undeclared_s)}"
                    )
                if check_dictionaries:
                    ds_dict = (dictionaries or {}).get(ds_id)
                    if ds_dict is None:
                        errors.append(
                            f"{metric_id}.{ds_id}: falta diccionario de variables para `{ds_id}`."
                        )
                    else:
                        valid_mod_vars = ds_dict.get(defn_s.module, set())
                        for var_name in defn_s.vars_required:
                            if var_name not in valid_mod_vars:
                                errors.append(
                                    f"{metric_id}.{ds_id}: variable `{var_name}` no existe en "
                                    f"`{ds_id}.{defn_s.module}`."
                                )
                continue

            assert avail.definicion is not None
            defn = avail.definicion

            referenced_cols: set[str] = set()
            for part_name, expr_text in (
                ("universe", defn.universe),
                ("numerator", defn.numerator),
                ("denominator", defn.denominator),
            ):
                try:
                    _, cols = parse_safe_predicate(
                        expr_text,
                        context=f"{metric_id}.{ds_id}.{part_name}",
                    )
                    referenced_cols.update(cols)
                except ValueError as exc:
                    errors.append(str(exc))

            declared = set(defn.vars_required) | set(defn.inherited_vars)
            undeclared = referenced_cols - declared - derived_cols
            if undeclared:
                errors.append(
                    f"{metric_id}.{ds_id}: columnas SQL no declaradas en vars_required "
                    f"ni columnas derivadas: {sorted(undeclared)}"
                )
            unused = declared - referenced_cols
            if unused:
                errors.append(
                    f"{metric_id}.{ds_id}: variables declaradas sin uso en SQL: {sorted(unused)}"
                )

            if check_dictionaries:
                ds_dict = (dictionaries or {}).get(ds_id)
                if ds_dict is None:
                    errors.append(
                        f"{metric_id}.{ds_id}: falta diccionario de variables para `{ds_id}`."
                    )
                    continue
                valid_table_vars = ds_dict.get(inei_table, set())
                for var_name in defn.vars_required:
                    if var_name not in valid_table_vars:
                        errors.append(
                            f"{metric_id}.{ds_id}: variable `{var_name}` no existe en "
                            f"`{ds_id}.{inei_table}`."
                        )
                parent_vars = set().union(*(ds_dict.get(p, set()) for p in parent_tables))
                for var_name in defn.inherited_vars:
                    if var_name not in parent_vars:
                        errors.append(
                            f"{metric_id}.{ds_id}: variable heredada `{var_name}` no existe en "
                            f"tablas padre {parent_tables} de `{ds_id}`."
                        )

    for cw_id, cw in catalog.metric_crosswalks.items():
        if cw.from_dataset not in catalog.censuses:
            errors.append(f"Crosswalk `{cw_id}` referencia `from_dataset` inexistente.")
        if cw.to_dataset not in catalog.censuses:
            errors.append(f"Crosswalk `{cw_id}` referencia `to_dataset` inexistente.")

        mapped_ids: set[str] = set()
        for entry in cw.entries:
            mapped_ids.add(entry.metric_id)
            if entry.metric_id not in catalog.metrics:
                errors.append(
                    f"Crosswalk `{cw_id}` referencia métrica desconocida `{entry.metric_id}`."
                )
            for nota_id in entry.nota_ids:
                if nota_id not in catalog.notes:
                    errors.append(
                        f"Crosswalk `{cw_id}.{entry.metric_id}` referencia "
                        f"nota `{nota_id}` inexistente."
                    )

        census_metrics_in_pair = {
            m_id
            for m_id, m_spec in catalog.metrics.items()
            if (
                (cw.from_dataset in m_spec.datasets and m_spec.datasets[cw.from_dataset].disponible)
                or (cw.to_dataset in m_spec.datasets and m_spec.datasets[cw.to_dataset].disponible)
            )
        }
        missing_from_cw = sorted(census_metrics_in_pair - mapped_ids)
        if missing_from_cw:
            errors.append(
                f"Crosswalk `{cw_id}` no declara comparabilidad para métricas del catálogo: "
                f"{missing_from_cw}"
            )

    return errors


def assert_valid_catalog(
    catalog: SemanticCatalog,
    *,
    dictionaries: dict[str, dict[str, set[str]]] | None = None,
    check_dictionaries: bool = True,
) -> None:
    """Valida el catálogo y lanza ValueError detallado si hay inconsistencias."""
    errors = validate_catalog(
        catalog,
        dictionaries=dictionaries,
        check_dictionaries=check_dictionaries,
    )
    if errors:
        joined = "\n - ".join(errors)
        raise ValueError(f"Catálogo semántico inválido ({len(errors)} errores):\n - {joined}")
