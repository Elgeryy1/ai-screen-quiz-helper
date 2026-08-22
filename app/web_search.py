"""Búsqueda web ligera para dar contexto real a la IA.

Usa DuckDuckGo (sin API key, vía el paquete ``ddgs``) y, como respaldo, la API
pública de Wikipedia. Todo es "best effort": si algo falla devuelve una lista
vacía y la app continúa sin contexto.

Incluye una caché LRU en memoria para no repetir la misma consulta durante una
sesión (la pantalla suele mostrar la misma pregunta varios ciclos seguidos).

Junto con Ollama en ``localhost``, es la única parte de la app que sale a
internet, y es opcional desde la interfaz.
"""

from __future__ import annotations

from collections import OrderedDict

import requests

from .utils import get_logger

log = get_logger("web")

try:
    from ddgs import DDGS

    _DDGS_AVAILABLE = True
except Exception:  # noqa: BLE001 - paquete opcional
    DDGS = None  # type: ignore[assignment]
    _DDGS_AVAILABLE = False

_USER_AGENT = "AI-Screen-Quiz-Helper/2.0 (educational demo)"
_MAX_SNIPPET_CHARS = 320
_CACHE_SIZE = 64


class WebSearcher:
    """Devuelve fragmentos de texto relevantes para una consulta."""

    def __init__(
        self,
        max_results: int = 4,
        timeout: float = 8.0,
        wikipedia_lang: str = "es",
    ) -> None:
        self.max_results = max_results
        self.timeout = timeout
        self.wikipedia_lang = wikipedia_lang
        self._cache: OrderedDict[str, list[str]] = OrderedDict()

    @property
    def backends(self) -> list[str]:
        """Backends disponibles, en orden de preferencia."""
        names = []
        if _DDGS_AVAILABLE:
            names.append("DuckDuckGo")
        names.append("Wikipedia")
        return names

    def search(self, query: str) -> list[str]:
        """Busca y devuelve una lista de fragmentos (puede estar vacía)."""
        query = (query or "").strip()
        if not query:
            return []

        cached = self._cache_get(query)
        if cached is not None:
            log.debug("Búsqueda web servida de caché: %r", query[:60])
            return cached

        snippets = self._search_ddg(query) or self._search_wikipedia(query)
        self._cache_put(query, snippets)

        if snippets:
            log.info("Búsqueda web: %d fragmentos para %r", len(snippets), query[:60])
        else:
            log.info("Búsqueda web sin resultados para %r", query[:60])
        return snippets

    # -- Caché --------------------------------------------------------------

    def _cache_get(self, query: str) -> list[str] | None:
        key = query.lower()
        if key not in self._cache:
            return None
        self._cache.move_to_end(key)
        return list(self._cache[key])

    def _cache_put(self, query: str, value: list[str]) -> None:
        key = query.lower()
        self._cache[key] = list(value)
        self._cache.move_to_end(key)
        while len(self._cache) > _CACHE_SIZE:
            self._cache.popitem(last=False)

    # -- Backends -----------------------------------------------------------

    def _search_ddg(self, query: str) -> list[str]:
        if not _DDGS_AVAILABLE or DDGS is None:
            return []
        try:
            results = DDGS().text(query, max_results=self.max_results)
        except Exception as exc:  # noqa: BLE001
            log.warning("Búsqueda DuckDuckGo falló: %s", exc)
            return []

        out: list[str] = []
        for r in results or []:
            title = str(r.get("title", "")).strip()
            body = str(r.get("body", "")).strip()
            if not body:
                continue
            text = f"{title}: {body}" if title else body
            out.append(text[:_MAX_SNIPPET_CHARS])
        return out

    def _search_wikipedia(self, query: str) -> list[str]:
        """Respaldo: busca en Wikipedia y devuelve extractos de introducción."""
        api = f"https://{self.wikipedia_lang}.wikipedia.org/w/api.php"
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

        titles = [str(hit.get("title", "")) for hit in hits if hit.get("title")]
        if not titles:
            return []

        # Una sola petición para todos los títulos, en vez de una por título.
        try:
            ex = requests.get(
                api,
                params={
                    "action": "query",
                    "prop": "extracts",
                    "exintro": 1,
                    "explaintext": 1,
                    "titles": "|".join(titles),
                    "format": "json",
                },
                timeout=self.timeout,
                headers=headers,
            )
            ex.raise_for_status()
            pages = ex.json().get("query", {}).get("pages", {})
        except Exception as exc:  # noqa: BLE001
            log.warning("Extractos de Wikipedia fallaron: %s", exc)
            return []

        out: list[str] = []
        for page in pages.values():
            extract = str(page.get("extract", "")).strip()
            if extract:
                out.append(f"{page.get('title', '')}: {extract[:_MAX_SNIPPET_CHARS]}")
        return out
