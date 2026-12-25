"""Project storage for AutoPMO.

Two backends share one small interface:
- MemoryStore: process-local dict. Used by tests and local runs.
- RedisStore: JSON per project in Redis. Used when REDIS_URL is set.

If REDIS_URL is set but Redis does not answer, the API falls back to memory
and reports ``storage: "memory"`` on /health. It never fails to start.
"""

from __future__ import annotations

import builtins
import json
import logging
import os
from typing import Any

logger = logging.getLogger(__name__)

PREFIX = "autopmo:project:"


class MemoryStore:
    kind = "memory"

    def __init__(self) -> None:
        self._data: dict[str, dict[str, Any]] = {}

    def put(self, project_id: str, project: dict[str, Any]) -> None:
        self._data[project_id] = project

    def get(self, project_id: str) -> dict[str, Any] | None:
        return self._data.get(project_id)

    def list(self) -> builtins.list[dict[str, Any]]:
        return list(self._data.values())

    def delete(self, project_id: str) -> bool:
        return self._data.pop(project_id, None) is not None


class RedisStore:
    kind = "redis"

    def __init__(self, client: Any) -> None:
        self._client = client

    def put(self, project_id: str, project: dict[str, Any]) -> None:
        self._client.set(PREFIX + project_id, json.dumps(project))

    def get(self, project_id: str) -> dict[str, Any] | None:
        raw = self._client.get(PREFIX + project_id)
        return json.loads(raw) if raw else None

    def list(self) -> builtins.list[dict[str, Any]]:
        keys = list(self._client.scan_iter(match=PREFIX + "*", count=200))
        if not keys:
            return []
        return [json.loads(raw) for raw in self._client.mget(sorted(keys)) if raw]

    def delete(self, project_id: str) -> bool:
        return bool(self._client.delete(PREFIX + project_id))


def create_store(url: str | None = None) -> Any:
    """Return a RedisStore when REDIS_URL works, else a MemoryStore."""
    url = url or os.getenv("REDIS_URL")
    if not url:
        return MemoryStore()
    try:
        import redis  # type: ignore

        client = redis.Redis.from_url(url, socket_connect_timeout=1, socket_timeout=2)
        client.ping()
        logger.info("Using Redis for project storage")
        return RedisStore(client)
    except Exception as exc:  # noqa: BLE001 - any failure means fallback
        logger.warning("Redis unavailable (%s); using in-memory storage", exc)
        return MemoryStore()
