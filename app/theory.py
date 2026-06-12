"""Índice de teoría local (RAG ligero) a partir de los documentos del proyecto.

Extrae el texto de los PDFs/textos de la asignatura, los trocea en pasajes y
recupera los más relevantes para una pregunta mediante BM25 (scoring léxico).
No necesita modelo de embeddings ni descargas: todo es local y rápido.

Sirve para dar a la IA el contexto de la asignatura y que responda con vuestro
material en vez de inventar o describir la pantalla.
"""

from __future__ import annotations

import glob
import math
import os
import re
from collections import Counter
from typing import Dict, List

from .utils import get_logger

log = get_logger("theory")

try:
    from pypdf import PdfReader

    _PYPDF_AVAILABLE = True
except Exception:  # noqa: BLE001 - dependencia opcional
    PdfReader = None  # type: ignore[assignment]
    _PYPDF_AVAILABLE = False

# Palabras vacías típicas (español + catalán) que no aportan a la recuperación.
_STOPWORDS = {
    "que", "los", "las", "del", "una", "uno", "con", "por", "para", "como",
    "más", "pero", "sus", "este", "esta", "estos", "estas", "son", "the", "and",
    "els", "les", "amb", "per", "una", "que", "dels", "està", "són", "aquest",
    "aquesta", "aquests", "aquestes", "també", "seu", "seva", "pot", "han",
    "hi", "ha", "fer", "cada", "tot", "tots", "cal", "des", "entre", "sobre",
}

_MAX_CHUNK_CHARS = 420
_WORD_RE = re.compile(r"[0-9a-záéíóúüñçàèìòïü]+", re.IGNORECASE)


def _tokenize(text: str) -> List[str]:
    return [
        t
        for t in _WORD_RE.findall(text.lower())
        if len(t) > 2 and t not in _STOPWORDS
    ]


class TheoryIndex:
    """Recuperador BM25 sobre los documentos de teoría encontrados."""

    def __init__(
        self,
        folders: List[str],
        chunk_words: int = 130,
        overlap: int = 30,
    ) -> None:
        self.chunks: List[Dict] = []
        self._df: Dict[str, int] = {}
        self._avgdl = 0.0
        self._build(folders, chunk_words, overlap)

    # -- API ----------------------------------------------------------------

    @property
    def available(self) -> bool:
        return len(self.chunks) > 0

    @property
    def num_chunks(self) -> int:
        return len(self.chunks)

    @property
    def sources(self) -> List[str]:
        return sorted({c["source"] for c in self.chunks})

    def retrieve(self, query: str, k: int = 3) -> List[str]:
        """Devuelve hasta ``k`` pasajes relevantes (con su documento de origen)."""
        qtoks = set(_tokenize(query or ""))
        if not qtoks or not self.chunks:
            return []

        k1, b = 1.5, 0.75
        n = len(self.chunks)
        scored: List[tuple] = []
        for chunk in self.chunks:
            counter: Counter = chunk["counter"]
            dl = chunk["length"]
            score = 0.0
            for term in qtoks:
                tf = counter.get(term, 0)
                if not tf:
                    continue
                df = self._df.get(term, 0)
                idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
                denom = tf + k1 * (1 - b + b * dl / max(1.0, self._avgdl))
                score += idf * (tf * (k1 + 1)) / denom
            if score > 0:
                scored.append((score, chunk))

        scored.sort(key=lambda x: x[0], reverse=True)
        out: List[str] = []
        for _, chunk in scored[:k]:
            out.append(f"[{chunk['source']}] {chunk['text'][:_MAX_CHUNK_CHARS]}")
        return out

    # -- Construcción del índice -------------------------------------------

    def _build(self, folders: List[str], chunk_words: int, overlap: int) -> None:
        seen: set = set()
        for folder in folders:
            if not folder or not os.path.isdir(folder):
                continue
            paths = (
                glob.glob(os.path.join(folder, "*.pdf"))
                + glob.glob(os.path.join(folder, "*.txt"))
                + glob.glob(os.path.join(folder, "*.md"))
            )
            for path in sorted(paths):
                real = os.path.abspath(path)
                if real in seen:
                    continue
                seen.add(real)
                base = os.path.basename(path)
                if base.lower() in ("readme.md", "goal.md", "requirements.txt"):
                    continue
                text = self._extract(path)
                if text:
                    self._add_document(base, text, chunk_words, overlap)

        total_len = 0
        for chunk in self.chunks:
            total_len += chunk["length"]
            for term in set(chunk["counter"]):
                self._df[term] = self._df.get(term, 0) + 1
        self._avgdl = (total_len / len(self.chunks)) if self.chunks else 0.0
        log.info(
            "Teoría indexada: %d pasajes de %s",
            len(self.chunks),
            ", ".join(self.sources) or "(ningún documento)",
        )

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
            with open(path, encoding="utf-8", errors="ignore") as fh:
                return fh.read()
        except Exception as exc:  # noqa: BLE001
            log.warning("No se pudo leer %s: %s", path, exc)
            return ""

    def _add_document(
        self, source: str, text: str, chunk_words: int, overlap: int
    ) -> None:
        words = re.sub(r"\s+", " ", text).strip().split(" ")
        if not words or words == [""]:
            return
        step = max(1, chunk_words - overlap)
        for start in range(0, len(words), step):
            piece = " ".join(words[start : start + chunk_words]).strip()
            if len(piece) < 40:
                continue
            tokens = _tokenize(piece)
            if not tokens:
                continue
            self.chunks.append(
                {
                    "text": piece,
                    "source": source,
                    "counter": Counter(tokens),
                    "length": len(tokens),
                }
            )
