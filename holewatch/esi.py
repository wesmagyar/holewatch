"""
holewatch.esi
---------------
EVE ESI (EVE Swagger Interface) client + SSO refresh-token handling.

Public endpoints (no auth needed):
  GET /universe/system/{system_id}/
  GET /universe/types/{type_id}/
  GET /universe/groups/{group_id}/
  GET /characters/{character_id}/  -- public, returns name
  GET /corporations/{corp_id}/
  GET /alliances/{alliance_id}/

Authenticated endpoints (need Bearer access token, refreshed from our
stored refresh_token):
  GET /characters/{character_id}/wallet/journal/
  GET /characters/{character_id}/wallet/transactions/
  GET /characters/{character_id}/orders/
  GET /characters/{character_id}/industry/jobs/
  GET /characters/{character_id}/contracts/
  GET /characters/{character_id}/assets/
  GET /characters/{character_id}/skills/
  GET /characters/{character_id}/skillqueue/
  GET /characters/{character_id}/ship/
  GET /characters/{character_id}/location/
  GET /corporations/{corp_id}/orders/
"""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.error import HTTPError, URLError

ESI_BASE = "https://esi.evetech.net/latest"
SSO_BASE = "https://login.eveonline.com/v2/oauth"


# ---------------------------------------------------------------------------
# Token handling
# ---------------------------------------------------------------------------

@dataclass
class ESIToken:
    access_token: str
    refresh_token: str
    expires_at: float   # unix timestamp

    def is_expired(self, *, leeway: int = 60) -> bool:
        return time.time() >= (self.expires_at - leeway)


def exchange_code_for_token(client_id: str, code: str) -> ESIToken:
    """Swap a one-time SSO authorization code for an access+refresh token.

    `code` is what the user pastes back after visiting the SSO URL
    and clicking "Allow" in the EVE login flow.
    """
    data = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "code": code,
        "client_id": client_id,
    }).encode()
    req = urllib.request.Request(
        f"{SSO_BASE}/token",
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded",
                 "User-Agent": USER_AGENT},
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        body = json.load(r)
    return _token_from_response(body)


def refresh_access_token(client_id: str, refresh_token: str) -> ESIToken:
    """Use a stored refresh token to get a new access token."""
    data = urllib.parse.urlencode({
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": client_id,
    }).encode()
    req = urllib.request.Request(
        f"{SSO_BASE}/token",
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded",
                 "User-Agent": USER_AGENT},
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        body = json.load(r)
    return _token_from_response(body)


def _token_from_response(body: dict[str, Any]) -> ESIToken:
    return ESIToken(
        access_token=body["access_token"],
        refresh_token=body.get("refresh_token", ""),
        expires_at=time.time() + int(body.get("expires_in", 1199)),
    )


def build_authorization_url(client_id: str, scopes: list[str],
                            callback_url: str = "eveauth-holewatch://callback") -> str:
    """Build the URL the user opens in their browser to start the SSO flow.

    We use the implicit-style URL form (no registered callback URL needed
    on EVE's side) but with the modern scopes. The user pastes the
    resulting `code` from the redirect into the CLI.
    """
    # EVE SSO only supports the standard 'code' flow with a registered
    # callback. For a CLI app we use 'http://localhost' as the callback
    # and have the user paste the code.
    q = {
        "response_type": "code",
        "redirect_uri": callback_url,
        "client_id": client_id,
        "scope": " ".join(scopes),
        "state": "holewatch-init",
    }
    return f"{SSO_BASE}/authorize/?{urllib.parse.urlencode(q)}"


# ---------------------------------------------------------------------------
# HTTP client
# ---------------------------------------------------------------------------

USER_AGENT = "holewatch/2.0 (https://github.com/wesmagyar/holewatch)"


class ESIError(Exception):
    """An HTTP error from ESI."""
    def __init__(self, status: int, url: str, body: str = ""):
        self.status = status
        self.url = url
        super().__init__(f"ESI HTTP {status} on {url}: {body[:200]}")


def esi_get(url: str, *, access_token: str | None = None,
            params: dict[str, Any] | None = None,
            timeout: float = 15.0,
            retries: int = 3) -> dict[str, Any] | list[Any] | None:
    """GET a URL from ESI.

    Returns the parsed JSON, or None for 204 No Content.
    Retries on 5xx with exponential backoff.
    """
    if params:
        # Build query string manually to keep order stable
        qs = urllib.parse.urlencode(
            {k: v for k, v in params.items() if v is not None},
            doseq=True,
        )
        url = f"{url}?{qs}" if "?" not in url else f"{url}&{qs}"

    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"

    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read()
                if not body:
                    return None
                return json.loads(body.decode("utf-8"))
        except HTTPError as e:
            if e.code == 204:
                return None
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(2 ** attempt)  # 1s, 2s, 4s
                last_err = e
                continue
            body = e.read().decode("utf-8", errors="replace")
            raise ESIError(e.code, url, body) from None
        except URLError as e:
            last_err = e
            if attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            raise
    if last_err:
        raise last_err
    return None  # unreachable


def esi_get_pages(url: str, *, access_token: str | None = None,
                  page_size: int = 1000, max_pages: int = 50) -> list[Any]:
    """Paginated GET. Returns the union of all pages as a list.

    EVE's paginated endpoints return at most 1000 items per page. We
    keep going until a page comes back with fewer than page_size items.
    """
    results: list[Any] = []
    for page in range(1, max_pages + 1):
        data = esi_get(url, access_token=access_token,
                       params={"page": page})
        if not data:
            break
        results.extend(data if isinstance(data, list) else [data])
        if isinstance(data, list) and len(data) < page_size:
            break
    return results
