"""Model-call cache (memory / sqlite / none)."""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class CacheEntry:
    key: str
    task_id: str
    model_ver: str
    prompt_hash: str
    output: dict[str, Any]
    output_hash: str
    tokens_in: int
    tokens_out: int
    status: str
    reason_code: str | None = None


class CacheStore:
    def get(self, key: str) -> CacheEntry | None: ...

    def put(self, entry: CacheEntry) -> None: ...

    def clear(self) -> int: ...

    def stats(self) -> dict[str, Any]: ...


class MemoryCache(CacheStore):
    def __init__(self) -> None:
        self._data: dict[str, CacheEntry] = {}
        self.hits = 0
        self.misses = 0

    def get(self, key: str) -> CacheEntry | None:
        hit = self._data.get(key)
        if hit is None:
            self.misses += 1
            return None
        self.hits += 1
        return hit

    def put(self, entry: CacheEntry) -> None:
        self._data[entry.key] = entry

    def clear(self) -> int:
        n = len(self._data)
        self._data.clear()
        return n

    def stats(self) -> dict[str, Any]:
        return {
            "backend": "memory",
            "entries": len(self._data),
            "hits": self.hits,
            "misses": self.misses,
        }


class NullCache(CacheStore):
    def get(self, key: str) -> CacheEntry | None:
        return None

    def put(self, entry: CacheEntry) -> None:
        return None

    def clear(self) -> int:
        return 0

    def stats(self) -> dict[str, Any]:
        return {"backend": "none", "entries": 0, "hits": 0, "misses": 0}


class SqliteCache(CacheStore):
    def __init__(self, dir_path: str | Path) -> None:
        self.dir = Path(dir_path)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "model_cache.sqlite"
        self.hits = 0
        self.misses = 0
        self._init()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    def _init(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS model_cache (
                  key TEXT PRIMARY KEY,
                  task_id TEXT,
                  model_ver TEXT,
                  prompt_hash TEXT,
                  output_json TEXT,
                  output_hash TEXT,
                  tokens_in INTEGER,
                  tokens_out INTEGER,
                  status TEXT,
                  reason_code TEXT,
                  created_at REAL,
                  last_hit_at REAL,
                  hits INTEGER
                )
                """
            )

    def get(self, key: str) -> CacheEntry | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT task_id, model_ver, prompt_hash, output_json, output_hash, "
                "tokens_in, tokens_out, status, reason_code FROM model_cache WHERE key=?",
                (key,),
            ).fetchone()
            if row is None:
                self.misses += 1
                return None
            self.hits += 1
            now = time.time()
            conn.execute(
                "UPDATE model_cache SET last_hit_at=?, hits=hits+1 WHERE key=?",
                (now, key),
            )
            return CacheEntry(
                key=key,
                task_id=row[0],
                model_ver=row[1],
                prompt_hash=row[2],
                output=json.loads(row[3]),
                output_hash=row[4],
                tokens_in=row[5],
                tokens_out=row[6],
                status=row[7],
                reason_code=row[8],
            )

    def put(self, entry: CacheEntry) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO model_cache
                (key, task_id, model_ver, prompt_hash, output_json, output_hash,
                 tokens_in, tokens_out, status, reason_code, created_at, last_hit_at, hits)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (
                    entry.key,
                    entry.task_id,
                    entry.model_ver,
                    entry.prompt_hash,
                    json.dumps(entry.output, ensure_ascii=False),
                    entry.output_hash,
                    entry.tokens_in,
                    entry.tokens_out,
                    entry.status,
                    entry.reason_code,
                    now,
                    now,
                ),
            )

    def clear(self) -> int:
        with self._connect() as conn:
            cur = conn.execute("SELECT COUNT(*) FROM model_cache")
            n = int(cur.fetchone()[0])
            conn.execute("DELETE FROM model_cache")
            return n

    def stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            n = int(conn.execute("SELECT COUNT(*) FROM model_cache").fetchone()[0])
        return {
            "backend": "sqlite",
            "path": str(self.path),
            "entries": n,
            "hits": self.hits,
            "misses": self.misses,
        }


def build_cache(*, enabled: bool, backend: str, dir_path: str) -> CacheStore:
    if not enabled or backend == "none":
        return NullCache()
    if backend == "sqlite":
        return SqliteCache(dir_path)
    return MemoryCache()
