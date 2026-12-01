"""Shared HTTP helper: timeout, retries with backoff, and a SQLite response cache.

The cache key is built from the URL and query params only. Secrets travel in headers,
so they never reach the key, the cache table or the logs.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import Engine
from sqlmodel import Session

from deals.config import HttpConfig
from deals.models import HttpCacheEntry

log = logging.getLogger(__name__)

RETRY_STATUS = {429, 500, 502, 503, 504}
SECRET_PARAMS = {"token", "api_key", "apikey", "key", "access_token"}


def cache_key(url: str, params: dict[str, Any]) -> str:
    safe = {k: str(v) for k, v in sorted(params.items()) if k.lower() not in SECRET_PARAMS}
    raw = url + "?" + json.dumps(safe, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


class CachedHttp:
    def __init__(
        self,
        engine: Engine,
        cfg: HttpConfig,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._engine = engine
        self._cfg = cfg
        self._client = client or httpx.AsyncClient(timeout=cfg.timeout_s)

    async def aclose(self) -> None:
        await self._client.aclose()

    def _cache_get(self, key: str) -> Any | None:
        with Session(self._engine) as s:
            entry = s.get(HttpCacheEntry, key)
            if entry is None:
                return None
            expires = entry.expires_at.replace(tzinfo=UTC)  # SQLite drops tzinfo
            if expires <= _now():
                return None
            return json.loads(entry.body)

    def _cache_put(self, key: str, data: Any, ttl_s: int) -> None:
        with Session(self._engine) as s:
            entry = HttpCacheEntry(
                key=key, body=json.dumps(data), expires_at=_now() + timedelta(seconds=ttl_s)
            )
            s.merge(entry)
            s.commit()

    async def get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        ttl_s: int,
    ) -> Any:
        params = params or {}
        key = cache_key(url, params)
        cached = self._cache_get(key)
        if cached is not None:
            log.debug("cache hit %s", url)
            return cached

        last_exc: Exception | None = None
        for attempt in range(self._cfg.retries):
            try:
                resp = await self._client.get(url, params=params, headers=headers)
                if resp.status_code in RETRY_STATUS:
                    raise httpx.HTTPStatusError(
                        f"retryable status {resp.status_code}", request=resp.request, response=resp
                    )
                resp.raise_for_status()
                data = resp.json()
                self._cache_put(key, data, ttl_s)
                return data
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                last_exc = exc
                status = getattr(getattr(exc, "response", None), "status_code", None)
                if status is not None and status not in RETRY_STATUS:
                    break
                if attempt + 1 < self._cfg.retries:
                    await asyncio.sleep(self._cfg.backoff_base_s * 2**attempt)
        assert last_exc is not None
        raise last_exc
