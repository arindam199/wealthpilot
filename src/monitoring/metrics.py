"""Telemetry, scalability metrics, and Redis-optional state cache."""

from __future__ import annotations

import json
import os
from typing import Any

try:
    import redis  # type: ignore
except ImportError:
    redis = None  # pragma: no cover


class StateCache:
    """Optional Redis cache with seamless in-memory fallback for local execution."""

    def __init__(self, redis_url: str | None = None) -> None:
        self._memory: dict[str, str] = {}
        self._client = None
        url = redis_url or os.getenv("REDIS_URL")
        if url and redis is not None:
            try:
                client = redis.from_url(url, socket_connect_timeout=0.5, socket_timeout=0.5)
                client.ping()
                self._client = client
            except Exception:
                self._client = None

    @property
    def backend(self) -> str:
        return "redis" if self._client is not None else "in_memory"

    def set_json(self, key: str, value: Any, ttl_seconds: int = 300) -> None:
        raw = json.dumps(value)
        if self._client is not None:
            try:
                self._client.setex(key, ttl_seconds, raw)
                return
            except Exception:
                pass
        self._memory[key] = raw

    def get_json(self, key: str) -> Any | None:
        if self._client is not None:
            try:
                raw = self._client.get(key)
                if raw is not None:
                    return json.loads(raw)
            except Exception:
                pass
        raw_mem = self._memory.get(key)
        return json.loads(raw_mem) if raw_mem is not None else None
