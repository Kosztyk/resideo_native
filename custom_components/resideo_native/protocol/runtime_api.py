"""Read the optional Resideo HVAC runtime report independently of climate polling."""

from __future__ import annotations

import json
import math
import re
from datetime import UTC, datetime
from time import perf_counter
from typing import Any
from urllib.parse import quote
from uuid import uuid4

import aiohttp

from .auth import USER_AGENT, retry_seconds
from .client import APP_SUBSCRIPTION, NativeClient
from .errors import (
    CannotConnect,
    CommandError,
    InvalidResponse,
    RateLimited,
    ResideoError,
)

# Android 6.21.2 HvacRuntimeActivity.C -> ef/c.g0. Week and Month both use
# daily coordinates from the two most recent month reports. Year uses one year.
_REPORT_URL = "https://api.resideo.com/consumerapi/data/"
_REPORT_COUNTS = {"month": 2, "year": 1}


class RuntimeHTTPError(InvalidResponse):
    """Keep the report status available for diagnostics without a URL or body."""

    def __init__(self, status: int) -> None:
        self.status = status
        super().__init__(f"Runtime report returned HTTP {status}")


def valid_runtime_id(value: object) -> bool:
    """Accept one internal device identifier suitable for the report path."""
    if type(value) is int:
        return value > 0
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]*", value) is not None


async def fetch_runtime(client: NativeClient, internal_id: str, interval: str) -> dict[str, Any]:
    """Fetch one report page. Report errors never start reauth or delay commands."""
    if not valid_runtime_id(internal_id) or interval not in ("month", "year"):
        raise CommandError("Choose a valid report device and month or year interval")

    # Both native hosts use the app's normal account authorization. A denial
    # for this optional resource does not invalidate the thermostat session.
    try:
        token = await client.auth.access_token()
    except RateLimited:
        raise
    except ResideoError:
        raise CannotConnect("Runtime report authorization is unavailable") from None

    headers = {
        "Authorization": f"Bearer {token}",
        "Ocp-Apim-Subscription-Key": APP_SUBSCRIPTION,
        "ActivityId": str(uuid4()),
        "AppVer": "6.21.1",
        "User-Agent": USER_AGENT,
        "MobileClientTime": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S"),
        "Accept": "application/json",
        "Content-Type": "application/json; charset=utf-8",
    }
    status = None
    started = perf_counter()
    try:
        async with client.session.request(
            "GET",
            _REPORT_URL + quote(str(internal_id), safe=""),
            params={"interval": interval, "first": str(_REPORT_COUNTS[interval]), "version": "v2"},
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=15),
            allow_redirects=False,
        ) as response:
            status = response.status
            if status == 429:
                delay = retry_seconds(response.headers.get("Retry-After"))
                raise RateLimited(delay if math.isfinite(delay) else 60)
            if status != 200:
                raise RuntimeHTTPError(status)
            payload = json.loads(await response.read())
    except (TimeoutError, aiohttp.ClientError) as err:
        # Report requests remain independent of account poll diagnostics.
        client.telemetry.transport_failure(
            "runtime_report", "GET", err, status, perf_counter() - started, log_only=True
        )
        raise CannotConnect("Cannot reach the Resideo runtime report") from None
    except (ValueError, RecursionError):
        raise InvalidResponse("Invalid runtime report JSON") from None

    # kf/b.getParsedResponse reads pageInfo at the root and coordinates
    # from data.deviceReports. Keep missing/empty reports distinct from zero.
    if not isinstance(payload, dict) or payload.get("errors"):
        raise InvalidResponse("Resideo returned an incomplete runtime report")
    data = payload.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("deviceReports"), list):
        raise InvalidResponse("Unexpected runtime report structure")
    return payload
