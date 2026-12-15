"""Cliente HTTP y parser HTML de tablas del WebServer REDATAM (`CPV2025DI`)."""

from __future__ import annotations

import html as htmllib
import http.cookiejar
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass

CPV2025DI_ENDPOINT = "https://redatamcpv2025.inei.gob.pe/bininei/RpWebStats.exe"
CPV2025DI_ORIGIN = "https://redatamcpv2025.inei.gob.pe"

_UBIGEO_RE = re.compile(r"^\d{6}$")
_TR_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_TD_RE = re.compile(r"<t[dh][^>]*>(.*?)</t[dh]>", re.S | re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_IFRAME_SRC_RE = re.compile(r'src="([^"]+~tmp_[^"]+)"', re.I)


def _clean_cell_text(raw: str) -> str:
    no_tags = _TAG_RE.sub(" ", raw.replace("&nbsp;", " "))
    return " ".join(htmllib.unescape(no_tags).replace("\xa0", " ").split())


def _parse_int_cell(raw: str) -> int:
    cleaned = raw.replace(" ", "").replace("\xa0", "").replace(",", "").strip()
    if not cleaned or cleaned == "-":
        return 0
    return int(cleaned)


def parse_redatam_table_html(html_text: str) -> dict[str, dict[str, int]]:
    """Parsea una tabla HTML de salida de `RpWebStats.exe` preservando `ubigeo` textual."""
    rows_raw: list[list[str]] = []
    for tr_html in _TR_RE.findall(html_text):
        cells = [_clean_cell_text(c) for c in _TD_RE.findall(tr_html)]
        if any(cells):
            rows_raw.append(cells)

    code_col_idx: int | None = None
    col_headers: list[str] = []
    header_row_pos: int | None = None

    for r_idx, row in enumerate(rows_raw):
        for c_idx, cell in enumerate(row):
            if cell in {"Código", "Codigo"}:
                code_col_idx = c_idx
                trimmed = row[c_idx:]
                while trimmed and trimmed[-1] == "":
                    trimmed.pop()
                col_headers = trimmed
                header_row_pos = r_idx
                break
        if header_row_pos is not None:
            break

    if header_row_pos is None or code_col_idx is None:
        raise ValueError("No se encontró fila de cabecera (`Código`) en la salida HTML de REDATAM.")

    text_skip = {"Código", "Codigo", "Distrito:", "Distrito", "Provincia:", "Departamento:"}
    parsed: dict[str, dict[str, int]] = {}
    for row in rows_raw[header_row_pos + 1 :]:
        if len(row) <= code_col_idx:
            continue
        ubigeo = row[code_col_idx].strip()
        if not _UBIGEO_RE.fullmatch(ubigeo):
            continue
        values_slice = row[code_col_idx : code_col_idx + len(col_headers)]
        entry: dict[str, int] = {}
        for h_idx, col_name in enumerate(col_headers):
            if col_name in text_skip or not col_name:
                continue
            cell_val = values_slice[h_idx] if h_idx < len(values_slice) else ""
            entry[col_name] = _parse_int_cell(cell_val)
        parsed[ubigeo] = entry

    return parsed


@dataclass
class RedatamWebClient:
    """Cliente HTTP stdlib con sesión de cookies y reintentos sobre `RpWebStats.exe`."""

    base_url: str = CPV2025DI_ENDPOINT
    origin: str = CPV2025DI_ORIGIN
    timeout_s: float = 180.0
    max_retries: int = 3
    pause_s: float = 0.25

    def __post_init__(self) -> None:
        self._cj = http.cookiejar.CookieJar()
        self._opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self._cj))
        self._opener.addheaders = [("User-Agent", "Mozilla/5.0 (GeoQuipu-ETL/0.1)")]

    def _fetch_text(
        self,
        url: str,
        *,
        data: bytes | None = None,
        referer: str | None = None,
    ) -> str:
        headers: dict[str, str] = {}
        if referer is not None:
            headers["Referer"] = referer
        req = urllib.request.Request(url, data=data, headers=headers)
        with self._opener.open(req, timeout=self.timeout_s) as resp:
            return resp.read().decode("utf-8", errors="replace")

    def run_cmdset(self, spc: str) -> list[dict[str, dict[str, int]]]:
        """Ejecuta un programa SPC en `CmdSet` y devuelve una tabla parseada por cada `TABLE`."""
        form_url = f"{self.base_url}/CmdSet?BASE=CPV2025DI&ITEM=PROGRED&lang=esp"
        post_url = f"{self.base_url}/CmdSet?"
        payload = urllib.parse.urlencode(
            [
                ("MAIN", "WebServerMain.inl"),
                ("BASE", "CPV2025DI"),
                ("LANG", "esp"),
                ("CODIGO", "XXUSUARIOXX"),
                ("ITEM", "PROGRED"),
                ("MODE", "RUN"),
                ("CMDSET", spc),
                ("Submit", "Ejecutar"),
            ]
        ).encode("utf-8")

        last_err: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                self._fetch_text(form_url)
                outer = self._fetch_text(post_url, data=payload, referer=form_url)
                srcs = _IFRAME_SRC_RE.findall(outer)
                if not srcs:
                    raise RuntimeError(
                        "CmdSet de CPV2025DI no devolvió tablas HTML (posible error transitorio)."
                    )
                tables: list[dict[str, dict[str, int]]] = []
                for src in srcs:
                    rel = src if src.startswith("/") else f"/{src}"
                    tbl_html = self._fetch_text(f"{self.origin}{rel}", referer=post_url)
                    tables.append(parse_redatam_table_html(tbl_html))
                time.sleep(self.pause_s)
                return tables
            except Exception as exc:
                last_err = exc
                if attempt < self.max_retries:
                    time.sleep(1.5 * attempt)
        raise RuntimeError(f"Fallo ejecutando CmdSet tras {self.max_retries} intentos: {last_err}")

    def run_arealist(
        self,
        *,
        item: str,
        variable: str,
        selection: str = "ALL",
        universe: str = "",
        text_filter: str = "",
    ) -> dict[str, dict[str, int]]:
        """Ejecuta un listado `AreaList` a nivel `DISTRITO` y devuelve conteos por `ubigeo`."""
        form_url = f"{self.base_url}/AreaList?BASE=CPV2025DI&ITEM={item}&lang=esp"
        post_url = f"{self.base_url}/AreaList?"
        payload = urllib.parse.urlencode(
            [
                ("MAIN", "WebServerMain.inl"),
                ("BASE", "CPV2025DI"),
                ("LANG", "esp"),
                ("CODIGO", "XXUSUARIOXX"),
                ("ITEM", item),
                ("MODE", "RUN"),
                ("inputTitle", ""),
                ("VARIABLE", variable),
                ("OUTPUT", "DISTRITO"),
                ("SELECTION", selection),
                ("INLINESELECTION", ""),
                ("FORMAT", "HTML"),
                ("TOTCOL", "on"),
                ("UNIVERSE", universe),
                ("FILTER", ""),
                ("TEXT_FILTER", text_filter),
                ("Submit", "Ejecutar"),
            ]
        ).encode("utf-8")

        last_err: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                self._fetch_text(form_url)
                outer = self._fetch_text(post_url, data=payload, referer=form_url)
                srcs = _IFRAME_SRC_RE.findall(outer)
                if not srcs:
                    raise RuntimeError(f"AreaList `{variable}` no devolvió tabla HTML.")
                rel = srcs[0] if srcs[0].startswith("/") else f"/{srcs[0]}"
                tbl_html = self._fetch_text(f"{self.origin}{rel}", referer=post_url)
                time.sleep(self.pause_s)
                return parse_redatam_table_html(tbl_html)
            except Exception as exc:
                last_err = exc
                if attempt < self.max_retries:
                    time.sleep(1.5 * attempt)
        raise RuntimeError(
            f"Fallo ejecutando AreaList `{variable}` tras {self.max_retries} intentos: {last_err}"
        )
