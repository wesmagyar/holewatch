"""
holewatch.zkill
-----------------
zKillboard API client with rate limiting and backoff.

zKill is a public read-only Redis-backed cache of EVE killmails. They
allow ~4 req/s for polite clients; we run at 2 req/s (0.5s spacing) to
stay well under.

Endpoints we use:
  GET /api/systemID/{system_id}/                 -- kill list (no ship data)
  GET /api/killID/{kill_id}/                     -- single killmail
  GET /api/corporationID/{corp_id}/losses/       -- corp losses
"""

from __future__ import annotations

import json
import threading
import time
import urllib.request
from typing import Any
from urllib.error import HTTPError, URLError

ZKILL_BASE = "https://zkillboard.com/api"

# Rate limiter state. One global lock — zKill doesn't care which
# endpoint we hit, only the request rate.
_RATE_LOCK = threading.Lock()
_LAST_REQ: float = 0.0
MIN_GAP: float = 0.5   # seconds between requests → max 2 req/s

USER_AGENT = "holewatch/2.0 (https://github.com/wesmagyar/holewatch)"


class ZKillError(Exception):
    pass


def _wait_for_rate_limit() -> None:
    """Sleep if necessary so the next request is at least MIN_GAP after
    the last one. Thread-safe."""
    global _LAST_REQ
    with _RATE_LOCK:
        now = time.monotonic()
        elapsed = now - _LAST_REQ
        if elapsed < MIN_GAP:
            time.sleep(MIN_GAP - elapsed)
        _LAST_REQ = time.monotonic()


def zkill_get(path: str, *, retries: int = 3) -> list[dict[str, Any]]:
    """GET a zKill API path. Returns parsed JSON (always a list).

    Retries on 429 / 503 with exponential backoff: 5s, 15s, 45s.
    These are zKill's "you're too fast" responses.
    """
    if not path.startswith("/"):
        path = "/" + path
    url = f"{ZKILL_BASE}{path}"
    backoffs = [5, 15, 45]

    last_err: Exception | None = None
    for attempt in range(retries):
        _wait_for_rate_limit()
        req = urllib.request.Request(url, headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        })
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                body = r.read()
                # zKill returns [] for empty results
                if not body:
                    return []
                return json.loads(body.decode("utf-8"))
        except HTTPError as e:
            if e.code in (429, 503) and attempt < retries - 1:
                wait = backoffs[attempt]
                time.sleep(wait)
                last_err = e
                continue
            body = e.read().decode("utf-8", errors="replace")
            raise ZKillError(f"zKill HTTP {e.code} on {url}: {body[:200]}") from None
        except URLError as e:
            last_err = e
            if attempt < retries - 1:
                time.sleep(backoffs[attempt])
                continue
            raise ZKillError(f"zKill network error: {e}") from None
    if last_err:
        raise ZKillError(f"zKill gave up after {retries} retries: {last_err}")
    return []  # unreachable


def system_kills(system_id: int) -> list[dict[str, Any]]:
    """All killmails for a system, newest first.

    Returns killmail IDs only — caller fetches full details per kill.
    Each item is ``{"killmail_id": 12345}``.
    """
    return zkill_get(f"/systemID/{system_id}/")


def killmail_details(kill_id: int) -> dict[str, Any]:
    """Full killmail record for a single kill.

    Returns the dict with victim, attackers, zkb value/points/hash.
    """
    data = zkill_get(f"/killID/{kill_id}/")
    if not data:
        return {}
    if isinstance(data, list):
        return data[0] if data else {}
    return data
