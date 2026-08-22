"""Índice de apuntes locales (RAG ligero, sin embeddings).

Extrae el texto de los PDF/TXT/MD de las carpetas configuradas, los trocea en
pasajes y recupera los más relevantes para una pregunta mediante BM25. Todo es
local y rápido: no requiere descargar ningún modelo.

El índice se cachea en disco (``%APPDATA%/.../theory_index.json``) y solo se
reconstruye si cambia algún fichero (ruta, tamaño o fecha de modificación), de
modo que arrancar la app con muchos apuntes es instantáneo.
"""

from __future__ import annotations

import glob
import json
import math
import os
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .config import TheorySettings, user_data_dir
from .utils import get_logger

log = get_logger("theory")

try:
    from pypdf import PdfReader

    _PYPDF_AVAILABLE = True
except Exception:  # noqa: BLE001 - dependencia opcional
    PdfReader = None  # type: ignore[assignment]
    _PYPDF_AVAILABLE = False

# Palabras vacías (español + catalán + inglés) que no aportan a la recuperación.
_STOPWORDS = {
    "que", "los", "las", "del", "una", "uno", "con", "por", "para", "como",
    "más", "pero", "sus", "este", "esta", "estos", "estas", "son", "the", "and",
    "for", "with", "els", "les", "amb", "per", "dels", "està", "aquest",
    "aquesta", "aquests", "aquestes", "també", "seu", "seva", "pot", "han",
    "fer", "cada", "tot", "tots", "cal", "des", "entre", "sobre", "cuando",
    "donde", "porque", "según", "puede", "hacer", "tiene",
}

_SUPPORTED_EXTS = (".pdf", ".txt", ".md")
_SKIP_FILENAMES = {"readme.md", "changelog.md", "license", "requirements.txt"}
_MAX_CHUNK_CHARS = 420
_CACHE_VERSION = 2
_WORD_RE = re.compile(r"[0-9a-záéíóúüñçàèìòï]+", re.IGNORECASE)


def _tokenize(text: str) -> list[str]:
    return [
        t
        for t in _WORD_RE.findall(text.lower())
        if len(t) > 2 and t not in _STOPWORDS
    ]


@dataclass
class Chunk:
    """Un pasaje indexado."""

    text: str
    source: str
    counter: Counter = field(default_factory=Counter)
    length: int = 0

    def to_json(self) -> dict:
        return {"text": self.text, "source": self.source}

    @classmethod
    def from_text(cls, text: str, source: str) -> Chunk | None:
        tokens = _tokenize(text)
        if not tokens:
            return None
        return cls(text=text, source=source, counter=Counter(tokens), length=len(tokens))


@dataclass
class Passage:
    """Un pasaje recuperado, con su origen y puntuación."""

    text: str
    source: str
    score: float

    def as_context(self) -> str:
        return f"[{self.source}] {self.text[:_MAX_CHUNK_CHARS]}"


class TheoryIndex:
    """Recuperador BM25 sobre los documentos de apuntes encontrados."""

    K1 = 1.5
    B = 0.75

    def __init__(
        self,
        settings: TheorySettings | None = None,
        use_cache: bool = True,
    ) -> None:
        self.settings = settings or TheorySettings()
        self.chunks: list[Chunk] = []
        self._df: dict[str, int] = {}
        self._avgdl = 0.0
        self._use_cache = use_cache
        self.reload()

    # -- API ----------------------------------------------------------------

    @property
    def available(self) -> bool:
        return bool(self.chunks)

    @property
    def num_chunks(self) -> int:
        return len(self.chunks)

    @property
    def sources(self) -> list[str]:
        return sorted({c.source for c in self.chunks})

    def reload(self, settings: TheorySettings | None = None) -> None:
        """(Re)construye el índice, reutilizando la caché de disco si sirve."""
        if settings is not None:
            self.settings = settings
        self.chunks = []
        self._df = {}
        self._avgdl = 0.0

        files = self._discover_files()
        if not files:
            log.info("Sin apuntes: no se encontraron documentos en %s",
                     ", ".join(self.settings.resolved_folders()))
            return

        fingerprint = self._fingerprint(files)
        if self._use_cache and self._load_cache(fingerprint):
            log.info("Apuntes cargados de la caché: %d pasajes.", len(self.chunks))
            self._finalize()
            return

        for path in files:
            text = self._extract(path)
            if text:
                self._add_document(os.path.basename(path), text)

        self._finalize()
        if self._use_cache:
            self._save_cache(fingerprint)
        log.info(
            "Apuntes indexados: %d pasajes de %s",
            len(self.chunks),
            ", ".join(self.sources) or "(ningún documento)",
        )

    def retrieve(self, query: str, k: int | None = None) -> list[Passage]:
        """Devuelve hasta ``k`` pasajes relevantes ordenados por puntuación."""
        k = k or self.settings.top_k
        qtoks = set(_tokenize(query or ""))
        if not qtoks or not self.chunks:
            return []

        n = len(self.chunks)
        scored: list[tuple[float, Chunk]] = []
        for chunk in self.chunks:
            score = 0.0
            for term in qtoks:
                tf = chunk.counter.get(term, 0)
                if not tf:
                    continue
                df = self._df.get(term, 0)
                idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
                denom = tf + self.K1 * (
                    1 - self.B + self.B * chunk.length / max(1.0, self._avgdl)
                )
                score += idf * (tf * (self.K1 + 1)) / denom
            if score > 0:
                scored.append((score, chunk))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [
            Passage(text=chunk.text, source=chunk.source, score=score)
            for score, chunk in scored[:k]
        ]

    # -- Construcción del índice -------------------------------------------

    def _discover_files(self) -> list[str]:
        """Documentos soportados en las carpetas configuradas (sin duplicados)."""
        found: list[str] = []
        seen: set = set()
        for folder in self.settings.resolved_folders():
            if not folder or not os.path.isdir(folder):
                continue
            paths: list[str] = []
            for ext in _SUPPORTED_EXTS:
                paths.extend(glob.glob(os.path.join(folder, "**", f"*{ext}"),
                                       recursive=True))
            for path in sorted(paths):
                real = os.path.abspath(path)
                if real in seen:
                    continue
                if os.path.basename(path).lower() in _SKIP_FILENAMES:
                    continue
                seen.add(real)
                found.append(real)
        return found

    @staticmethod
    def _fingerprint(files: Sequence[str]) -> str:
        """Huella de los ficheros: cambia si se añade, borra o edita alguno."""
        parts = []
        for path in files:
            try:
                st = os.stat(path)
                parts.append(f"{path}|{st.st_size}|{int(st.st_mtime)}")
            except OSError:
                parts.append(f"{path}|missing")
        return f"v{_CACHE_VERSION}:" + "\n".join(parts)

    def _cache_path(self) -> Path:
        return user_data_dir() / "theory_index.json"

    def _load_cache(self, fingerprint: str) -> bool:
        try:
            raw = json.loads(self._cache_path().read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            return False
        if raw.get("fingerprint") != fingerprint:
            return False
        chunks: list[Chunk] = []
        for item in raw.get("chunks", []):
            chunk = Chunk.from_text(str(item.get("text", "")), str(item.get("source", "")))
            if chunk:
                chunks.append(chunk)
        if not chunks:
            return False
        self.chunks = chunks
        return True

    def _save_cache(self, fingerprint: str) -> None:
        path = self._cache_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(
                    {
                        "fingerprint": fingerprint,
                        "chunks": [c.to_json() for c in self.chunks],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
        except OSError as exc:
            log.debug("No se pudo guardar la caché de apuntes: %s", exc)

    def _finalize(self) -> None:
        """Calcula las frecuencias de documento y la longitud media."""
        total_len = 0
        self._df = {}
        for chunk in self.chunks:
            total_len += chunk.length
            for term in chunk.counter:
                self._df[term] = self._df.get(term, 0) + 1
        self._avgdl = (total_len / len(self.chunks)) if self.chunks else 0.0

    @staticmethod
    def _extract(path: str) -> str:
        ext = os.path.splitext(path)[1].lower()
        try:
            if ext == ".pdf":
                if not _PYPDF_AVAILABLE or PdfReader is None:
                    log.warning("pypdf no disponible; se omite %s", path)
                    return ""
                reader = PdfReader(path)
                return "\n".join((pg.extract_text() or "") for pg in reader.pages)
            return Path(path).read_text(encoding="utf-8", errors="ignore")
        except Exception as exc:  # noqa: BLE001
            log.warning("No se pudo leer %s: %s", path, exc)
            return ""

    def _add_document(self, source: str, text: str) -> None:
        words = re.sub(r"\s+", " ", text).strip().split(" ")
        if not words or words == [""]:
            return
        size = max(20, int(self.settings.chunk_words))
        step = max(1, size - max(0, int(self.settings.chunk_overlap)))
        for start in range(0, len(words), step):
            piece = " ".join(words[start : start + size]).strip()
            if len(piece) < 40:
                continue
            chunk = Chunk.from_text(piece, source)
            if chunk:
                self.chunks.append(chunk)
