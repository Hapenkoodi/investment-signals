"""Local retrieval.

``HashingEmbedder`` is the deterministic embedding used in tests and CI. It
does not call Poe. ``LanceVectorStore`` is what the brief searches. The SQLite
store implements the same port for small tests.
"""

import hashlib
import json
import math
import re
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from investment_signals.core.interfaces import Chunk, Embedder, SearchHit

_TOKEN = re.compile(r"[a-z0-9]+")


class HashingEmbedder:
    """Bag-of-tokens hashing into a fixed vector. Stable across processes."""

    def __init__(self, dimensions: int = 64) -> None:
        if dimensions < 8:
            raise ValueError("dimensions must be at least 8")
        self.dimensions = dimensions

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [_embed_one(text, self.dimensions) for text in texts]


class SqliteVectorStore:
    """Cosine search over vectors stored as JSON in SQLite."""

    def __init__(self, path: Path, embedder: Embedder | None = None) -> None:
        self.path = path
        self.embedder: Embedder = embedder or HashingEmbedder()
        if str(path) != ":memory:":
            path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path)
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS chunks (
                id TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                text TEXT NOT NULL,
                embedding TEXT NOT NULL
            )
            """
        )
        self._conn.commit()

    def clear(self) -> None:
        """Drop every chunk. A brief rebuilds the index from the folders it was given."""

        self._conn.execute("DELETE FROM chunks")
        self._conn.commit()

    def add(self, chunks: list[Chunk]) -> None:
        if not chunks:
            return
        vectors = self.embedder.embed([chunk.text for chunk in chunks])
        self._conn.executemany(
            "INSERT OR REPLACE INTO chunks (id, source, text, embedding) VALUES (?, ?, ?, ?)",
            [
                (chunk.id, chunk.source, chunk.text, json.dumps(vector))
                for chunk, vector in zip(chunks, vectors, strict=True)
            ],
        )
        self._conn.commit()

    def query(self, text: str, k: int) -> list[SearchHit]:
        if k <= 0:
            return []
        query = self.embedder.embed([text])[0]
        rows = self._conn.execute("SELECT source, text, embedding FROM chunks").fetchall()
        scored = [
            SearchHit(source=source, text=body, score=_cosine(query, json.loads(embedding)))
            for source, body, embedding in rows
        ]
        scored.sort(key=lambda hit: (-hit.score, hit.source, hit.text))
        return scored[:k]

    def close(self) -> None:
        self._conn.close()


class LanceVectorStore:
    """LanceDB index over the same embedder port.

    Vectors are unit length, and search uses cosine distance. Ties break on
    the source name, then the text, so a repeated brief stays stable.
    """

    def __init__(self, path: Path, embedder: Embedder | None = None) -> None:
        import lancedb

        self.path = path
        self.embedder: Embedder = embedder or HashingEmbedder()
        self._table_name = "documents"
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db: Any = lancedb.connect(str(path))

    def clear(self) -> None:
        if self._has_table():
            self._db.drop_table(self._table_name)

    def add(self, chunks: list[Chunk]) -> None:
        if not chunks:
            return
        vectors = self.embedder.embed([chunk.text for chunk in chunks])
        rows = [
            {
                "id": chunk.id,
                "source": chunk.source,
                "text": chunk.text,
                "vector": vector,
            }
            for chunk, vector in zip(chunks, vectors, strict=True)
        ]
        if self._has_table():
            self._db.open_table(self._table_name).add(rows)
        else:
            self._db.create_table(self._table_name, data=rows)

    def query(self, text: str, k: int) -> list[SearchHit]:
        if k <= 0 or not self._has_table():
            return []
        query = self.embedder.embed([text])[0]
        table = self._db.open_table(self._table_name)
        builder: Any = table.search(query)
        found = builder.distance_type("cosine").limit(table.count_rows()).to_list()
        ranked = sorted(
            found,
            key=lambda row: (float(row["_distance"]), str(row["source"]), str(row["text"])),
        )
        return [
            SearchHit(
                source=str(row["source"]),
                text=str(row["text"]),
                score=-float(row["_distance"]),
            )
            for row in ranked[:k]
        ]

    def close(self) -> None:
        self._db.close()

    def _has_table(self) -> bool:
        # LanceDB 0.42 types this argument as a namespace path.
        return bool(self._db.table_exists([self._table_name]))


def chunk_text(source: str, text: str, size: int = 800) -> list[Chunk]:
    """Pack paragraphs into chunks of about ``size`` characters."""

    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    if not paragraphs and text.strip():
        paragraphs = [text.strip()]
    chunks: list[Chunk] = []
    buffer = ""
    for paragraph in paragraphs:
        candidate = f"{buffer}\n\n{paragraph}".strip() if buffer else paragraph
        if buffer and len(candidate) > size:
            chunks.append(Chunk(id=uuid.uuid4().hex, source=source, text=buffer))
            buffer = paragraph
        else:
            buffer = candidate
    if buffer:
        chunks.append(Chunk(id=uuid.uuid4().hex, source=source, text=buffer))
    return chunks


def read_text_file(path: Path) -> str:
    """Read a markdown, text, or PDF file into plain text."""

    suffix = path.suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        return "\n\n".join(page.extract_text() or "" for page in reader.pages)
    if suffix not in {".md", ".txt", ".markdown"}:
        raise ValueError(f"unsupported document type: {path.name}")
    return path.read_text(encoding="utf-8")


def _embed_one(text: str, dimensions: int) -> list[float]:
    vector = [0.0] * dimensions
    for token in _TOKEN.findall(text.lower()):
        digest = hashlib.sha256(token.encode()).digest()
        index = int.from_bytes(digest[:4], "big") % dimensions
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vector[index] += sign
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        return vector
    return [value / norm for value in vector]


def _cosine(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))
