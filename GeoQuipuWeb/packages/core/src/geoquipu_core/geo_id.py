"""Validación, formateo y jerarquía de identificadores territoriales `geo_id` y `UBIGEO` INEI."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal


class GeoLevel(StrEnum):
    """Niveles geográficos oficiales de GeoQuipu (CONV-00 §3.2)."""

    PAIS = "pais"
    DEPARTAMENTO = "departamento"
    PROVINCIA = "provincia"
    DISTRITO = "distrito"
    CENTRO_POBLADO = "centro_poblado"
    ZONA = "zona"
    MANZANA = "manzana"
    H3_R6 = "h3_r6"
    H3_R7 = "h3_r7"
    H3_R8 = "h3_r8"
    H3_R9 = "h3_r9"
    ARMONIZADA = "armonizada"


_GEO_PREFIXES: dict[GeoLevel, str] = {
    GeoLevel.PAIS: "pais",
    GeoLevel.DEPARTAMENTO: "dpto",
    GeoLevel.PROVINCIA: "prov",
    GeoLevel.DISTRITO: "dist",
    GeoLevel.CENTRO_POBLADO: "ccpp",
    GeoLevel.ZONA: "zona",
    GeoLevel.MANZANA: "mzn",
    GeoLevel.H3_R6: "h3",
    GeoLevel.H3_R7: "h3",
    GeoLevel.H3_R8: "h3",
    GeoLevel.H3_R9: "h3",
    GeoLevel.ARMONIZADA: "harm",
}

_UBIGEO_LEVEL_LENGTHS: dict[str, int] = {
    "departamento": 2,
    "provincia": 4,
    "distrito": 6,
    "centro_poblado": 10,
}

_REGEX_DIGITS_2 = re.compile(r"^\d{2}$")
_REGEX_DIGITS_4 = re.compile(r"^\d{4}$")
_REGEX_DIGITS_6 = re.compile(r"^\d{6}$")
_REGEX_DIGITS_10 = re.compile(r"^\d{10}$")
_REGEX_ZONA = re.compile(r"^\d{11}$")
_REGEX_MANZANA = re.compile(r"^\d{11}[A-Z0-9]{3,4}$")
_REGEX_H3 = re.compile(r"^[0-9a-f]{15}$")
_REGEX_HARM = re.compile(r"^([a-z0-9_]+):(\d{2,6})$")


@dataclass(frozen=True, slots=True)
class ParsedGeoId:
    """Resultado estructurado de descomponer un identificador `geo_id`."""

    geo_id: str
    geo_level: GeoLevel
    code: str
    ccdd: str | None = None
    provincia: str | None = None
    ubigeo: str | None = None
    crosswalk_id: str | None = None


def ensure_text_code(raw: object, *, label: str = "codigo") -> str:
    """Garantiza que todo código territorial sea texto (`str`), nunca entero (`RNF-12`)."""
    if isinstance(raw, bool) or not isinstance(raw, str):
        raise TypeError(
            f"{label} debe ser texto (str) para preservar ceros a la izquierda; "
            f"se recibió {type(raw).__name__}."
        )
    value = raw.strip()
    if not value:
        raise ValueError(f"{label} no puede estar vacío.")
    return value


def normalize_ubigeo(
    raw: str,
    *,
    level: Literal["departamento", "provincia", "distrito", "centro_poblado"] = "distrito",
) -> str:
    """Valida un código INEI de departamento/provincia/distrito/CCPP como texto exacto."""
    value = ensure_text_code(raw, label=f"ubigeo ({level})")
    expected_len = _UBIGEO_LEVEL_LENGTHS[level]
    if not value.isdigit() or len(value) != expected_len:
        raise ValueError(
            f"El código {level} INEI debe tener exactamente {expected_len} dígitos "
            f"(se recibió {value!r})."
        )
    return value


def format_geo_id(level: GeoLevel, code: str) -> str:
    """Formatea un código textual validado en un `geo_id` canónico."""
    text_code = ensure_text_code(code, label=f"código para {level.value}")
    if level == GeoLevel.PAIS:
        if text_code != "PER":
            raise ValueError(f"El código de país debe ser 'PER' (recibido {text_code!r}).")
    elif level == GeoLevel.DEPARTAMENTO:
        if not _REGEX_DIGITS_2.match(text_code):
            raise ValueError(f"Código de departamento inválido: {text_code!r}.")
    elif level == GeoLevel.PROVINCIA:
        if not _REGEX_DIGITS_4.match(text_code):
            raise ValueError(f"Código de provincia inválido: {text_code!r}.")
    elif level == GeoLevel.DISTRITO:
        if not _REGEX_DIGITS_6.match(text_code):
            raise ValueError(f"Código de distrito (UBIGEO) inválido: {text_code!r}.")
    elif level == GeoLevel.CENTRO_POBLADO:
        if not _REGEX_DIGITS_10.match(text_code):
            raise ValueError(f"Código de centro poblado inválido: {text_code!r}.")
    elif level == GeoLevel.ZONA:
        if not _REGEX_ZONA.match(text_code):
            raise ValueError(f"Código de zona censal inválido: {text_code!r}.")
    elif level == GeoLevel.MANZANA:
        text_code = text_code.upper()
        if not _REGEX_MANZANA.match(text_code):
            raise ValueError(f"Código de manzana censal inválido: {text_code!r}.")
    elif level in {GeoLevel.H3_R6, GeoLevel.H3_R7, GeoLevel.H3_R8, GeoLevel.H3_R9}:
        text_code = text_code.lower()
        if not _REGEX_H3.match(text_code):
            raise ValueError(f"Índice H3 inválido: {text_code!r}.")
    elif level == GeoLevel.ARMONIZADA and not _REGEX_HARM.match(text_code):
        raise ValueError(
            "El código armonizado debe tener formato '<crosswalk_id>:<ubigeo>' "
            f"(recibido {text_code!r})."
        )
    return f"{_GEO_PREFIXES[level]}:{text_code}"


def _infer_h3_level(h3_hex: str) -> GeoLevel:
    """Determina la resolución H3 (6..9) a partir del segundo nibble del índice hexadecimal."""
    if not _REGEX_H3.match(h3_hex):
        raise ValueError(f"Índice H3 inválido: {h3_hex!r}.")
    res_nibble = h3_hex[1]
    mapping = {
        "6": GeoLevel.H3_R6,
        "7": GeoLevel.H3_R7,
        "8": GeoLevel.H3_R8,
        "9": GeoLevel.H3_R9,
    }
    if res_nibble not in mapping:
        raise ValueError(
            f"Solo se admiten resoluciones H3 6..9 en GeoQuipu (recibido {h3_hex!r})."
        )
    return mapping[res_nibble]


def parse_geo_id(geo_id: str) -> ParsedGeoId:
    """Descompone y valida un `geo_id` según `CONV-00 §3.2`."""
    value = ensure_text_code(geo_id, label="geo_id")
    if ":" not in value:
        raise ValueError(f"geo_id debe incluir prefijo '<tipo>:<codigo>': {value!r}.")
    prefix, raw_code = value.split(":", maxsplit=1)

    if prefix == "pais":
        if raw_code != "PER":
            raise ValueError(f"geo_id de país inválido: {value!r}.")
        return ParsedGeoId(geo_id=value, geo_level=GeoLevel.PAIS, code="PER")

    if prefix == "dpto":
        if not _REGEX_DIGITS_2.match(raw_code):
            raise ValueError(f"geo_id de departamento inválido: {value!r}.")
        return ParsedGeoId(
            geo_id=value,
            geo_level=GeoLevel.DEPARTAMENTO,
            code=raw_code,
            ccdd=raw_code,
        )

    if prefix == "prov":
        if not _REGEX_DIGITS_4.match(raw_code):
            raise ValueError(f"geo_id de provincia inválido: {value!r}.")
        return ParsedGeoId(
            geo_id=value,
            geo_level=GeoLevel.PROVINCIA,
            code=raw_code,
            ccdd=raw_code[:2],
            provincia=raw_code,
        )

    if prefix == "dist":
        if not _REGEX_DIGITS_6.match(raw_code):
            raise ValueError(f"geo_id de distrito inválido: {value!r}.")
        return ParsedGeoId(
            geo_id=value,
            geo_level=GeoLevel.DISTRITO,
            code=raw_code,
            ccdd=raw_code[:2],
            provincia=raw_code[:4],
            ubigeo=raw_code,
        )

    if prefix == "ccpp":
        if not _REGEX_DIGITS_10.match(raw_code):
            raise ValueError(f"geo_id de centro poblado inválido: {value!r}.")
        return ParsedGeoId(
            geo_id=value,
            geo_level=GeoLevel.CENTRO_POBLADO,
            code=raw_code,
            ccdd=raw_code[:2],
            provincia=raw_code[:4],
            ubigeo=raw_code[:6],
        )

    if prefix == "zona":
        if not _REGEX_ZONA.match(raw_code):
            raise ValueError(f"geo_id de zona censal inválido: {value!r}.")
        return ParsedGeoId(
            geo_id=value,
            geo_level=GeoLevel.ZONA,
            code=raw_code,
            ccdd=raw_code[:2],
            provincia=raw_code[:4],
            ubigeo=raw_code[:6],
        )

    if prefix == "mzn":
        upper_code = raw_code.upper()
        if not _REGEX_MANZANA.match(upper_code):
            raise ValueError(f"geo_id de manzana censal inválido: {value!r}.")
        return ParsedGeoId(
            geo_id=f"mzn:{upper_code}",
            geo_level=GeoLevel.MANZANA,
            code=upper_code,
            ccdd=upper_code[:2],
            provincia=upper_code[:4],
            ubigeo=upper_code[:6],
        )

    if prefix == "h3":
        lower_code = raw_code.lower()
        level = _infer_h3_level(lower_code)
        return ParsedGeoId(geo_id=f"h3:{lower_code}", geo_level=level, code=lower_code)

    if prefix == "harm":
        match = _REGEX_HARM.match(raw_code)
        if not match:
            raise ValueError(f"geo_id armonizado inválido: {value!r}.")
        crosswalk_id, harm_code = match.groups()
        ubigeo = harm_code if len(harm_code) == 6 else None
        prov = harm_code[:4] if len(harm_code) >= 4 else None
        return ParsedGeoId(
            geo_id=value,
            geo_level=GeoLevel.ARMONIZADA,
            code=raw_code,
            ccdd=harm_code[:2],
            provincia=prov,
            ubigeo=ubigeo,
            crosswalk_id=crosswalk_id,
        )

    raise ValueError(f"Prefijo geo_id desconocido: {prefix!r}.")


def parent_geo_id(geo_id: str) -> str | None:
    """Devuelve el `geo_id` del territorio padre inmediato en la jerarquía oficial INEI."""
    parsed = parse_geo_id(geo_id)
    if parsed.geo_level == GeoLevel.MANZANA:
        return f"zona:{parsed.code[:11]}"
    if parsed.geo_level in {GeoLevel.ZONA, GeoLevel.CENTRO_POBLADO}:
        assert parsed.ubigeo is not None
        return f"dist:{parsed.ubigeo}"
    if parsed.geo_level == GeoLevel.DISTRITO:
        assert parsed.provincia is not None
        return f"prov:{parsed.provincia}"
    if parsed.geo_level == GeoLevel.PROVINCIA:
        assert parsed.ccdd is not None
        return f"dpto:{parsed.ccdd}"
    if parsed.geo_level == GeoLevel.DEPARTAMENTO:
        return "pais:PER"
    return None


def extract_ubigeo(geo_id: str) -> str | None:
    """Extrae el código UBIGEO distrital de 6 dígitos si el `geo_id` pertenece a un distrito."""
    return parse_geo_id(geo_id).ubigeo
