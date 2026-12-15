"""Contratos Pandera sobre Polars para validar extracciones e invariantes INEI (`VER-01`)."""

from geoquipu_etl.contracts.schemas import (
    AGREGADOS_SCHEMA,
    CODIGOS_VARIABLES_SCHEMA,
    CONTROL_DISTRITOS_SCHEMA,
    DICCIONARIO_GEOGRAFICO_SCHEMA,
    HOGARES_STAGING_SCHEMA,
    PERSONAS_STAGING_SCHEMA,
    SURVEY_ESTIMATES_SCHEMA,
    VIVIENDAS_STAGING_SCHEMA,
    ContractValidationError,
    assert_code_columns_string,
    get_microdata_schema,
    validate_contract,
)

__all__ = [
    "AGREGADOS_SCHEMA",
    "CODIGOS_VARIABLES_SCHEMA",
    "CONTROL_DISTRITOS_SCHEMA",
    "DICCIONARIO_GEOGRAFICO_SCHEMA",
    "HOGARES_STAGING_SCHEMA",
    "PERSONAS_STAGING_SCHEMA",
    "SURVEY_ESTIMATES_SCHEMA",
    "VIVIENDAS_STAGING_SCHEMA",
    "ContractValidationError",
    "assert_code_columns_string",
    "get_microdata_schema",
    "validate_contract",
]
