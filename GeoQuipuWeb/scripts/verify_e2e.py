"""Verificación E2E, consola sin errores y chequeo WCAG en navegador real [VER-01 §3.4]."""

from __future__ import annotations

import argparse
import contextlib
import glob
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx
from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]

ROOT_DIR = Path(__file__).resolve().parents[1]
WEB_BUILD_ENTRY = ROOT_DIR / "apps" / "web" / "build" / "index.js"


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_http_ok(url: str, timeout_s: float = 35.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            resp = httpx.get(url, timeout=3.0)
            if resp.status_code < 400:
                return
        except Exception:
            pass
        time.sleep(0.3)
    raise RuntimeError(f"Servicio no disponible a tiempo en {url}")


def _resolve_api_python() -> str:
    win_venv = ROOT_DIR / ".venv" / "Scripts" / "python.exe"
    if win_venv.is_file():
        return str(win_venv)
    posix_venv = ROOT_DIR / ".venv" / "bin" / "python"
    if posix_venv.is_file():
        return str(posix_venv)
    return sys.executable


def _resolve_chromium_executable() -> str | None:
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    if local_app_data:
        candidates = sorted(
            glob.glob(
                os.path.join(
                    local_app_data,
                    "ms-playwright",
                    "chromium-*",
                    "chrome-win*",
                    "chrome.exe",
                )
            ),
            reverse=True,
        )
        if candidates:
            return candidates[0]
    return None


def _audit_accessibility_and_layout(page: Any) -> dict[str, Any]:
    return page.evaluate(
        """() => {
            const violations = [];
            const htmlLang = document.documentElement.getAttribute('lang') || '';
            if (!htmlLang.toLowerCase().startsWith('es')) {
                violations.push(`html[lang] esperado 'es*', recibido '${htmlLang}'`);
            }
            if (!document.title || !document.title.trim()) {
                violations.push('Documento sin <title> visible');
            }
            const h1List = Array.from(document.querySelectorAll('h1'));
            if (h1List.length === 0) {
                violations.push('Falta encabezado principal <h1>');
            }
            const buttons = Array.from(document.querySelectorAll('button'));
            const unlabeledButtons = buttons.filter((btn) => {
                const style = window.getComputedStyle(btn);
                if (style.display === 'none' || style.visibility === 'hidden') return false;
                const name = (
                    btn.innerText ||
                    btn.getAttribute('aria-label') ||
                    btn.getAttribute('title') ||
                    ''
                ).trim();
                return !name;
            });
            if (unlabeledButtons.length > 0) {
                violations.push(`Botones sin nombre accesible: ${unlabeledButtons.length}`);
            }
            const unlabeledLinks = Array.from(document.querySelectorAll('a[href]')).filter((a) => {
                const style = window.getComputedStyle(a);
                if (style.display === 'none' || style.visibility === 'hidden') return false;
                const name = (
                    a.innerText ||
                    a.getAttribute('aria-label') ||
                    a.getAttribute('title') ||
                    ''
                ).trim();
                return !name;
            });
            if (unlabeledLinks.length > 0) {
                violations.push(`Enlaces sin nombre accesible: ${unlabeledLinks.length}`);
            }
            const controls = Array.from(document.querySelectorAll('input, select, textarea'));
            const unlabeledControls = controls.filter((el) => {
                if (el.type === 'hidden') return false;
                const id = el.getAttribute('id');
                const labelSel = id ? `label[for="${CSS.escape(id)}"]` : '';
                const hasFor = labelSel ? Boolean(document.querySelector(labelSel)) : false;
                const wrapped = Boolean(el.closest('label'));
                const aria = Boolean(
                    el.getAttribute('aria-label') || el.getAttribute('aria-labelledby')
                );
                return !(hasFor || wrapped || aria);
            });
            if (unlabeledControls.length > 0) {
                violations.push(`Controles sin etiqueta accesible: ${unlabeledControls.length}`);
            }
            const missingAlt = Array.from(document.querySelectorAll('img')).filter(
                (img) => img.getAttribute('alt') === null
            );
            if (missingAlt.length > 0) {
                violations.push(`Imágenes sin atributo alt: ${missingAlt.length}`);
            }
            const overflowPx = Math.round(
                document.documentElement.scrollWidth - window.innerWidth
            );
            if (overflowPx > 2) {
                violations.push(`Desbordamiento horizontal de ${overflowPx}px en viewport`);
            }
            return {
                title: document.title,
                h1Text: h1List[0] ? h1List[0].innerText.trim() : '',
                overflowPx,
                violations,
            };
        }"""
    )


def run_e2e_checks(web_url: str) -> dict[str, Any]:
    routes = [
        {"path": "/", "expect_text": "GeoQuipu"},
        {"path": "/explorar", "expect_text": "Explorador"},
        {
            "path": "/explorar?dataset=censo_2025&level=distrito",
            "expect_text": "Explorador geoestadístico INEI",
        },
        {"path": "/comparar", "expect_text": "Compar"},
        {"path": "/laboratorio", "expect_text": "Laboratorio"},
        {"path": "/territorio/dpto-08", "expect_text": "Indicadores Censales Multidimensionales"},
        {"path": "/metodologia", "expect_text": "Catálogo"},
        {"path": "/acerca", "expect_text": "Términos de uso de datos INEI"},
    ]
    console_errors: list[dict[str, str]] = []
    page_errors: list[dict[str, str]] = []
    http_5xx: list[dict[str, Any]] = []
    route_results: list[dict[str, Any]] = []

    exe = _resolve_chromium_executable()
    launch_kwargs: dict[str, Any] = {"headless": True}
    if exe:
        launch_kwargs["executable_path"] = exe

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(**launch_kwargs)
        except Exception:
            browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 800}, locale="es-PE")
        page = context.new_page()

        current_route = "/"
        page.on(
            "console",
            lambda msg: console_errors.append({"route": current_route, "text": msg.text})
            if msg.type == "error"
            and "webgl" not in msg.text.lower()
            and "failed to initialize webgl" not in msg.text.lower()
            else None,
        )
        page.on(
            "pageerror",
            lambda exc: page_errors.append({"route": current_route, "error": str(exc)}),
        )
        page.on(
            "response",
            lambda resp: http_5xx.append(
                {"route": current_route, "url": resp.url, "status": resp.status}
            )
            if resp.status >= 500
            else None,
        )

        for item in routes:
            current_route = item["path"]
            t0 = time.perf_counter()
            resp = page.goto(f"{web_url}{current_route}", wait_until="networkidle", timeout=30000)
            status = resp.status if resp else 0
            page.wait_for_timeout(400)
            body_text = page.inner_text("body")
            has_expected = item["expect_text"].lower() in body_text.lower()
            audit = _audit_accessibility_and_layout(page)
            load_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            route_results.append(
                {
                    "path": current_route,
                    "status": status,
                    "load_ms": load_ms,
                    "has_expected_text": has_expected,
                    "title": audit["title"],
                    "h1": audit["h1Text"],
                    "overflow_px": audit["overflowPx"],
                    "violations": audit["violations"],
                }
            )

        # Verifica interacción UI en /explorar: navegación teclado + apertura del cajón QuipuBot
        current_route = "/explorar#interactive"
        page.goto(f"{web_url}/explorar", wait_until="networkidle", timeout=30000)
        page.keyboard.press("Tab")
        active_tag = page.evaluate("() => document.activeElement?.tagName || ''")
        quipubot_btn = page.get_by_role("button", name="QuipuBot").first
        drawer_opened = False
        citizen_mode_active = False
        if quipubot_btn.is_visible():
            quipubot_btn.click()
            page.wait_for_timeout(300)
            drawer_opened = page.locator("textarea, input[type='text']").count() > 0
            citizen_mode_active = page.get_by_label("Perfil de lectura").is_visible()

        # Verifica vista móvil sin desbordamiento horizontal en / y /acerca
        page.set_viewport_size({"width": 390, "height": 844})
        mobile_overflows: dict[str, int] = {}
        for mob_route in ("/", "/acerca"):
            current_route = f"{mob_route}#mobile"
            page.goto(f"{web_url}{mob_route}", wait_until="networkidle", timeout=30000)
            page.wait_for_timeout(200)
            mobile_overflows[mob_route] = int(
                page.evaluate(
                    "() => Math.round(document.documentElement.scrollWidth - window.innerWidth)"
                )
            )

        browser.close()

    total_violations = sum(len(r["violations"]) for r in route_results)
    failed_routes = [
        r for r in route_results if r["status"] >= 400 or not r["has_expected_text"]
    ]
    bad_mobile = {k: v for k, v in mobile_overflows.items() if v > 2}
    return {
        "web_url": web_url,
        "routes_checked": len(route_results),
        "routes": route_results,
        "keyboard_first_focus_tag": active_tag,
        "quipubot_drawer_opened": drawer_opened,
        "citizen_mode_active": citizen_mode_active,
        "mobile_overflow_px": mobile_overflows,
        "console_errors": console_errors,
        "page_errors": page_errors,
        "http_5xx": http_5xx,
        "total_wcag_violations": total_violations,
        "failed_routes_count": len(failed_routes),
        "ok": (
            not failed_routes
            and not console_errors
            and not page_errors
            and not http_5xx
            and total_violations == 0
            and not bad_mobile
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verificación E2E Playwright para GeoQuipu")
    parser.add_argument("--web-url", default="", help="URL base web existente (opcional)")
    args = parser.parse_args()

    api_proc: subprocess.Popen[str] | None = None
    web_proc: subprocess.Popen[str] | None = None
    api_log_file: Any = None
    web_log_file: Any = None
    temp_logs: list[Path] = []
    web_url = args.web_url.strip().rstrip("/")

    try:
        if not web_url:
            if not WEB_BUILD_ENTRY.is_file():
                raise RuntimeError(
                    f"No existe compilación SvelteKit en `{WEB_BUILD_ENTRY}`. "
                    "Ejecuta `pnpm --filter @geoquipu/web build` primero."
                )
            api_port = _find_free_port()
            web_port = _find_free_port()
            api_url = f"http://127.0.0.1:{api_port}"
            web_url = f"http://127.0.0.1:{web_port}"

            with tempfile.NamedTemporaryFile(
                prefix="geoquipu_e2e_api_", suffix=".log", delete=False
            ) as f_api:
                api_log_path = Path(f_api.name)
            with tempfile.NamedTemporaryFile(
                prefix="geoquipu_e2e_web_", suffix=".log", delete=False
            ) as f_web:
                web_log_path = Path(f_web.name)
            temp_logs.extend([api_log_path, web_log_path])
            api_log_file = api_log_path.open("w", encoding="utf-8")
            web_log_file = web_log_path.open("w", encoding="utf-8")

            api_env = os.environ.copy()
            api_env.pop("PYTHONPATH", None)
            api_proc = subprocess.Popen(
                [
                    _resolve_api_python(),
                    "-m",
                    "uvicorn",
                    "geoquipu_api.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(api_port),
                    "--log-level",
                    "warning",
                ],
                cwd=str(ROOT_DIR),
                env=api_env,
                stdout=api_log_file,
                stderr=subprocess.STDOUT,
                text=True,
            )
            _wait_http_ok(f"{api_url}/health")

            web_env = os.environ.copy()
            web_env.pop("PYTHONPATH", None)
            web_env["PORT"] = str(web_port)
            web_env["HOST"] = "127.0.0.1"
            web_env["INTERNAL_API_BASE"] = api_url
            web_env["ORIGIN"] = web_url
            web_proc = subprocess.Popen(
                ["node", str(WEB_BUILD_ENTRY)],
                cwd=str(ROOT_DIR / "apps" / "web"),
                env=web_env,
                stdout=web_log_file,
                stderr=subprocess.STDOUT,
                text=True,
            )
            _wait_http_ok(f"{web_url}/acerca")

        summary = run_e2e_checks(web_url)
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return 0 if summary["ok"] else 1
    except Exception:
        for lp in temp_logs:
            if lp.is_file():
                sys.stderr.write(f"\n--- {lp.name} ---\n")
                sys.stderr.write(lp.read_text(encoding="utf-8", errors="replace")[-2500:])
        raise
    finally:
        for proc in (web_proc, api_proc):
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)
        for handle in (web_log_file, api_log_file):
            if handle is not None:
                handle.close()
        for lp in temp_logs:
            with contextlib.suppress(OSError):
                lp.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
