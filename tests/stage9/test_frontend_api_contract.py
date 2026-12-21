"""Automated contract check verifying every frontend API URL matches a registered route."""

from __future__ import annotations

import re
from pathlib import Path

from app.config import Settings
from app.main import create_app


def test_every_frontend_api_call_matches_registered_openapi_route() -> None:
    """Scan frontend/src API calls and ensure zero 404 path or HTTP method mismatches."""
    repo_root = Path(__file__).resolve().parents[3]
    fe_root = repo_root / "frontend" / "src"
    if not fe_root.exists():
        return

    app = create_app(Settings(AUTH_REQUIRED=False))
    openapi = app.openapi()
    registered: list[tuple[str, re.Pattern[str], set[str]]] = []
    for path_tmpl, methods_map in openapi.get("paths", {}).items():
        pat = "^" + re.sub(r"\{[^}]+\}", r"[^/]+", path_tmpl) + "$"
        methods = {m.upper() for m in methods_map.keys()}
        registered.append((path_tmpl, re.compile(pat), methods))

    url_re = re.compile(r"""["`]((?:/api/v1/|/health|/metrics)[^"`?\s]*)["`]""")
    call_re = re.compile(
        r"""apiClient\.(get|post|put|patch|delete)(?:<[^>]*>)?\(\s*["`]([^"`?]+)""",
        re.DOTALL,
    )
    ev_re = re.compile(r"""new\s+EventSource\(\s*[`"](?:[^`"]*?)(\/api\/v1\/[^`"?]+)""", re.DOTALL)

    checked_urls = 0
    unmatched_urls: list[tuple[str, str]] = []
    method_mismatches: list[tuple[str, str, str]] = []

    for fp in sorted(fe_root.rglob("*")):
        if fp.suffix not in (".ts", ".tsx") or "test" in fp.parts:
            continue
        rel = str(fp.relative_to(fe_root))
        txt = fp.read_text(encoding="utf-8", errors="ignore")

        for m in url_re.finditer(txt):
            raw = m.group(1)
            # Trailing slash prefix checks inside interceptors (e.g., includes("/api/v1/auth/"))
            if raw.endswith("/"):
                continue
            candidates = (
                [raw.replace("${kind}", k) for k in ("verification", "reasoning", "documents")]
                if "${kind}" in raw
                else [raw]
            )
            for cand in candidates:
                norm = re.sub(r"\$\{[^}]+\}", "PARAM", cand)
                checked_urls += 1
                if not any(rx.match(norm) for _tp, rx, _m in registered):
                    unmatched_urls.append((rel, cand))

        for m in call_re.finditer(txt):
            method = m.group(1).upper()
            raw = m.group(2)
            if not raw.startswith("/"):
                continue
            candidates = (
                [raw.replace("${kind}", k) for k in ("verification", "reasoning", "documents")]
                if "${kind}" in raw
                else [raw]
            )
            for cand in candidates:
                norm = re.sub(r"\$\{[^}]+\}", "PARAM", cand)
                if not any(rx.match(norm) and method in methods for _tp, rx, methods in registered):
                    method_mismatches.append((rel, method, cand))

        for m in ev_re.finditer(txt):
            norm = re.sub(r"\$\{[^}]+\}", "PARAM", m.group(1))
            if not any(rx.match(norm) and "GET" in methods for _tp, rx, methods in registered):
                method_mismatches.append((rel, "GET", m.group(1)))

    assert checked_urls >= 70
    assert unmatched_urls == [], f"Unmatched frontend URLs: {unmatched_urls}"
    assert method_mismatches == [], f"Method/path mismatches: {method_mismatches}"
