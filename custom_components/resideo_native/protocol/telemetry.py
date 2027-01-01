"""Bounded, body-free request observations for logs and diagnostics."""

from __future__ import annotations

import logging
from collections import Counter, deque
from copy import deepcopy
from datetime import UTC, datetime
from time import monotonic

import aiohttp

_LOGGER = logging.getLogger(__name__)
_WARNING_INTERVAL = 15 * 60
_CATEGORIES = frozenset({
    "session", "locations", "hot_water_schedule", "schedule_status", "heating_schedule",
    "device_api", "sign_in", "token_refresh", "runtime_report",
})


# Exact types only. In particular, TLS and proxy failures also derive from
# ClientConnectorError, and some timeout types derive from ClientConnectionError.
TRANSIENT_READ_ERRORS = (
    aiohttp.ClientConnectorDNSError,
    aiohttp.ClientConnectorError,
    aiohttp.ClientConnectionResetError,
    aiohttp.ClientOSError,
    aiohttp.ServerDisconnectedError,
    aiohttp.ClientPayloadError,
)
_KNOWN_ERRORS = (
    *TRANSIENT_READ_ERRORS,
    aiohttp.ClientConnectionError,
    aiohttp.ServerConnectionError,
    aiohttp.ClientConnectorCertificateError,
    aiohttp.ClientConnectorSSLError,
    aiohttp.ClientSSLError,
    aiohttp.ServerFingerprintMismatch,
    aiohttp.ClientHttpProxyError,
    aiohttp.ClientProxyConnectionError,
    aiohttp.InvalidURL,
    aiohttp.ClientResponseError,
    aiohttp.ConnectionTimeoutError,
    aiohttp.SocketTimeoutError,
    aiohttp.ServerTimeoutError,
)


def request_category(path: str) -> str:
    """Use a fixed label, never a URL, query, location or device identifier."""
    path = path.casefold()
    if path == "api/v2/session":
        return "session"
    if path == "api/v4/locations":
        return "locations"
    if path.endswith("/dhw/schedule"):
        return "hot_water_schedule"
    if path.endswith("/schedule/status"):
        return "schedule_status"
    if path.endswith(("/thermostatschedule", "/schedule")):
        return "heating_schedule"
    return "device_api"


class RequestTelemetry:
    """In-memory counters; no arbitrary keys, payloads or account identifiers."""

    def __init__(self) -> None:
        self._http: dict[str, dict] = {}
        self._events: Counter[str] = Counter()
        self._transport_counts: Counter[str] = Counter()
        self._failures: deque[dict] = deque(maxlen=50)
        self._warn_after: dict[tuple[str, str], float] = {}
        self._poll_retries = dict.fromkeys(("attempted", "succeeded", "failed", "cancelled"), 0)
        self._missing_device_retries = self._poll_retries.copy()
        self._dhw_identity_enabled = False
        self._dhw_identity_counts: Counter[str] = Counter()
        self._dhw_identity_rejections: deque[dict] = deque(maxlen=32)

    def response(self, category: str, method: str, status: int, elapsed: float) -> None:
        label = f"{category}:{method}"
        row = self._http.setdefault(label, {"responses": 0, "status_counts": {}})
        row["responses"] += 1
        status_key = str(status) if type(status) is int and 100 <= status <= 599 else "other"
        counts = row["status_counts"]
        counts[status_key] = counts.get(status_key, 0) + 1
        row["last_status"] = status_key
        row["last_response_ms"] = round(elapsed * 1000, 1)
        _LOGGER.debug(
            "Resideo HTTP %s %s status=%s response_ms=%.1f",
            category, method, status_key, row["last_response_ms"],
        )

    def event(self, name: str) -> None:
        # Only internal constant labels are supplied by the request path.
        self._events[name] += 1
        _LOGGER.debug("Resideo request event: %s", name)

    def transport_failure(
        self, category: str, method: str, error: BaseException, status: int | None, elapsed: float,
        *, log_only: bool = False,
    ) -> None:
        """Keep only internal labels and scalars, never the exception or its arguments."""
        name = "TimeoutError" if isinstance(error, TimeoutError) else "ClientError"
        if type(error) in _KNOWN_ERRORS:
            name = type(error).__name__
        if category not in _CATEGORIES:
            category = "other"
        if method not in ("GET", "PUT", "POST", "DELETE", "PATCH"):
            method = "other"
        phase = "before_headers" if status is None else "response_body"
        status = status if type(status) is int and 100 <= status <= 599 else None
        label = f"{category}:{method}:{name}"
        # HA can retain warnings across restarts. Limit repeats per account,
        # even when an automatic retry succeeds or an outage spans many polls.
        key = (label, phase)
        now = monotonic()
        if now >= self._warn_after.get(key, now):
            self._warn_after[key] = now + _WARNING_INTERVAL
            _LOGGER.warning(
                "Resideo transport failure %s %s exception=%s phase=%s status=%s",
                category, method, name, phase, status,
            )
        row = {
            "at": datetime.now(UTC).isoformat(),
            "category": category,
            "method": method,
            "exception": name,
            "phase": phase,
            "status": status,
            "elapsed_ms": round(elapsed * 1000, 1),
        }
        _LOGGER.debug("Resideo transport failure %s", row)
        if not log_only:
            self._transport_counts[label] += 1
            self._failures.append(row)

    def poll_retry(self, outcome: str, *, missing: bool = False) -> None:
        counts = self._missing_device_retries if missing else self._poll_retries
        counts[outcome] += 1
        _LOGGER.debug("Resideo %s retry %s", "missing device" if missing else "account poll", outcome)

    def transport_snapshot(self) -> dict:
        return {
            "counts": dict(self._transport_counts),
            "recent_failures": deepcopy(list(self._failures)),
            "poll_retries": self._poll_retries.copy(),
            "missing_device_retries": self._missing_device_retries.copy(),
        }

    @property
    def dhw_identity_enabled(self) -> bool:
        return self._dhw_identity_enabled

    def set_dhw_identity_enabled(self, enabled: bool) -> None:
        """Collect only by explicit opt-in; discard history when disabled."""
        self._dhw_identity_enabled = enabled is True
        if not self._dhw_identity_enabled:
            self._dhw_identity_counts.clear()
            self._dhw_identity_rejections.clear()

    def dhw_identity(self, evidence: dict | None = None) -> None:
        """Record only sanitized evidence emitted by ScheduleTarget.

        Keep rejections separately so successful polls cannot erase the evidence.
        No raw response, exception, URL, device identifier or hash is retained.
        """
        if not self._dhw_identity_enabled:
            return
        if evidence is None:
            self._dhw_identity_counts["accepted"] += 1
            return
        self._dhw_identity_counts["rejected"] += 1
        row = {"at": datetime.now(UTC).isoformat(), **evidence}
        self._dhw_identity_rejections.append(deepcopy(row))
        _LOGGER.debug("Resideo DHW schedule identity rejected: %s", row)

    def dhw_identity_snapshot(self) -> dict:
        return {
            "enabled": self._dhw_identity_enabled,
            "counts": dict(self._dhw_identity_counts),
            "recent_rejections": deepcopy(list(self._dhw_identity_rejections)),
        }

    def snapshot(self) -> dict:
        return {"http": deepcopy(self._http), "events": dict(self._events)}
