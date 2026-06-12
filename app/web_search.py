"""Búsqueda web ligera para dar contexto real a la IA.

Usa DuckDuckGo (sin API key, vía el paquete `ddgs`) y, como respaldo, la API
pública de Wikipedia. Todo es "best-effort": si algo falla, devuelve una lista
vacía y la app continúa sin contexto (no rompe el ciclo).

Es la ÚNICA parte de la app, además de Ollama, que sale a internet. Es opcional
y se activa/desactiva desde la interfaz.
"""

from __future__ import annotations

from typing import List

import requests

from .utils import get_logger

log = get_logger("web_search")

try:
    from ddgs import DDGS

    _DDGS_AVAILABLE = True
except Exception:  # noqa: BLE001 - paquete opcional
    DDGS = None  # type: ignore[assignment]
    _DDGS_AVAILABLE = False

_USER_AGENT = "AI-Screen-Quiz-Helper/1.0 (educational demo)"
_MAX_SNIPPET_CHARS = 320


class WebSearcher:
    """Devuelve fragmentos de texto relevantes para una consulta."""

    def __init__(self, max_results: int = 4, timeout: float = 8.0) -> None:
        self.max_results = max_results
        self.timeout = timeout

    def available(self) -> bool:
        """¿Está disponible algún backend de búsqueda?"""
        return _DDGS_AVAILABLE or True  # Wikipedia siempre como respaldo

    def search(self, query: str) -> List[str]:
        """Busca y devuelve una lista de fragmentos de texto (puede ser vacía)."""
        query = (query or "").strip()
        if not query:
            return []

        snippets = self._search_ddg(query)
        if not snippets:
            snippets = self._search_wikipedia(query)
        if snippets:
            log.info("Búsqueda web: %d fragmentos para %r", len(snippets), query[:60])
        else:
            log.info("Búsqueda web sin resultados para %r", query[:60])
        return snippets

    # -- Backends -----------------------------------------------------------

    def _search_ddg(self, query: str) -> List[str]:
        if not _DDGS_AVAILABLE or DDGS is None:
            return []
        try:
            results = DDGS().text(query, max_results=self.max_results)
            out: List[str] = []
            for r in results:
                title = str(r.get("title", "")).strip()
                body = str(r.get("body", "")).strip()
                if not body:
                    continue
                text = f"{title}: {body}" if title else body
                out.append(text[:_MAX_SNIPPET_CHARS])
            return out
        except Exception as exc:  # noqa: BLE001
            log.warning("Búsqueda DuckDuckGo falló: %s", exc)
            return []

    def _search_wikipedia(self, query: str) -> List[str]:
        """Respaldo: busca en Wikipedia (es) y devuelve extractos de intro."""
        api = "https://es.wikipedia.org/w/api.php"
        headers = {"User-Agent": _USER_AGENT}
        try:
            resp = requests.get(
                api,
                params={
                    "action": "query",
                    "list": "search",
                    "srsearch": query,
                    "srlimit": 3,
                    "format": "json",
                },
                timeout=self.timeout,
                headers=headers,
            )
            resp.raise_for_status()
            hits = resp.json().get("query", {}).get("search", [])
        except Exception as exc:  # noqa: BLE001
            log.warning("Búsqueda Wikipedia falló: %s", exc)
            return []

        out: List[str] = []
        for hit in hits:
            title = hit.get("title", "")
            try:
                ex = requests.get(
                    api,
                    params={
                        "action": "query",
                        "prop": "extracts",
                        "exintro": 1,
                        "explaintext": 1,
                        "titles": title,
                        "format": "json",
                    },
                    timeout=self.timeout,
                    headers=headers,
                )
                ex.raise_for_status()
                pages = ex.json().get("query", {}).get("pages", {})
                for page in pages.values():
                    extract = str(page.get("extract", "")).strip()
                    if extract:
                        out.append(f"{title}: {extract[:_MAX_SNIPPET_CHARS]}")
            except Exception as exc:  # noqa: BLE001
                log.debug("Extracto Wikipedia falló para %r: %s", title, exc)
        return out
