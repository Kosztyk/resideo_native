"""Keep authentication and climate API cooldowns separate per config entry."""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .protocol import ResideoAuth
from .protocol.cooldown import Cooldown


def _limits(auth: ResideoAuth):
    return {"api_retry_until": auth.api_limit, "auth_retry_until": auth.auth_limit}


def initial_limits(auth: ResideoAuth) -> dict[str, float]:
    """Carry optional discovery throttling into a newly created entry."""
    return {
        key: limit.until
        for key, limit in _limits(auth).items()
        if limit.until > time.time()
    }


def bind_limits(hass: HomeAssistant, entry: ConfigEntry, auth: ResideoAuth) -> None:
    """Use the same config entry storage as rotating tokens, even during setup."""

    def store(key: str, until: float) -> None:
        if hass.config_entries.async_get_entry(entry.entry_id) is entry:
            hass.config_entries.async_update_entry(
                entry, data={**entry.data, key: until}
            )

    for key, limit in _limits(auth).items():
        limit.read = lambda key=key: entry.data.get(key)
        limit.save = lambda until, key=key: store(key, until)


@dataclass
class _SetupAttempt:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    auth: Cooldown = field(default_factory=Cooldown)
    api: Cooldown = field(default_factory=Cooldown)
    users: int = 0

    def expired(self) -> bool:
        return (
            not self.users
            and max(self.auth.deadline, self.api.deadline) <= time.monotonic()
        )


@asynccontextmanager
async def setup_attempt(
    hass: HomeAssistant,
    auth: ResideoAuth,
    method: str,
    identity: str,
    entry: ConfigEntry | None,
) -> AsyncIterator[None]:
    """Serialize matching setup attempts and retain only active Retry-After waits.

    Before discovery there is no account ID. Use the normalized email, token
    fingerprint or browser flow ID. Never keep the submitted secret or password.
    Reauth already has durable account limits, shared across all sign-in methods.
    """
    if entry is not None:
        method, identity = "entry", entry.entry_id
    key = (method, hashlib.sha256(identity.encode()).digest())
    attempts = hass.data.setdefault(DOMAIN, {}).setdefault("setup_attempts", {})
    # Prune on access. There is no permanent timer or task for an abandoned flow.
    for previous, state in list(attempts.items()):
        if state.expired():
            del attempts[previous]
    attempt = attempts.setdefault(key, _SetupAttempt())
    attempt.users += 1
    try:
        async with attempt.lock:
            if entry is None:
                auth.auth_limit = attempt.auth
                auth.api_limit = attempt.api
            else:
                bind_limits(hass, entry, auth)
            # Discovery is mandatory. Avoid consuming a one-use code or rotating
            # a refresh token if discovery is already known to be throttled.
            auth.auth_limit.check()
            auth.api_limit.check()
            yield
    finally:
        attempt.users -= 1
        if attempt.expired():
            del attempts[key]
