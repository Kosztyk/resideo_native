"""Bounded, body-free request observations for opt-in logs and diagnostics."""

from __future__ import annotations

import logging
from collections import Counter
from copy import deepcopy

_LOGGER = logging.getLogger(__name__)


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

    def snapshot(self) -> dict:
        return {"http": deepcopy(self._http), "events": dict(self._events)}
