"""Identity checks shared by discovery recovery and display grace."""

from collections.abc import Mapping

from .device import GENERIC_DEVICE_TYPES, DiscoveryEvidence, Thermostat
from .errors import ResideoError
from .schedule_target import ScheduleTarget, internal_hash


def compatible_model(old: Thermostat, raw: Mapping) -> bool:
    # Compare known fields independently; a common family label must not
    # conceal a conflicting specific model. Missing labels are not conflicts.
    for field in ("deviceType", "deviceModel"):
        before, after = old.raw.get(field), raw.get(field)
        if after is not None and not isinstance(after, str):
            return False
        if isinstance(before, str) and isinstance(after, str):
            before, after = before.strip().casefold(), after.strip().casefold()
            if before not in GENERIC_DEVICE_TYPES and after not in GENERIC_DEVICE_TYPES and before != after:
                return False
    return True


def matching_family(old: Thermostat, current: Thermostat) -> bool:
    """Compare model evidence even when its field changes between responses."""
    return compatible_model(old, current.raw) and not (
        old.model_identifiers and current.model_identifiers
        and set(old.model_identifiers).isdisjoint(current.model_identifiers)
    )


def observed_identities(
    devices: Mapping[str, Thermostat], evidence: DiscoveryEvidence,
) -> dict[str, set[str]]:
    """Include filtered rows when detecting a parent advertised under a new ID."""
    observed_internal: dict[str, set[str]] = {}
    for device_id, raw in (
        [(key, device.raw) for key, device in devices.items()]
        + [(key, raw) for key, (_, raw) in evidence.rejected.items()]
    ):
        try:
            identity = internal_hash(raw)
        except ResideoError:
            continue
        if identity:
            observed_internal.setdefault(identity, set()).add(device_id)
    return observed_internal


def missing_parents(
    previous: dict[str, Thermostat], devices: dict[str, Thermostat], evidence: DiscoveryEvidence,
    blocked: set[str],
) -> set[str]:
    """Only a genuinely absent, previously healthy parent merits another read."""
    absent = previous.keys() - devices.keys() - evidence.rejected.keys() - evidence.conflicts - blocked
    if not absent:
        return set()
    seen = observed_identities(devices, evidence)
    missing = set()
    for key in absent:
        old = previous[key]
        if old.heating_observation_reason is not None:
            continue
        try:
            identity = ScheduleTarget(old, False)
        except ResideoError:
            continue
        if identity.parent_internal not in seen:
            missing.add(key)
    return missing


def reconcile_locations(
    previous: dict[str, Thermostat], first: dict[str, Thermostat], evidence: DiscoveryEvidence,
    second: dict[str, Thermostat], extra: DiscoveryEvidence,
) -> dict[str, Thermostat]:
    """Combine two reads from this cycle only. Never fill gaps from last poll."""
    # A conflict in either response needs a new, unambiguous poll. A filtered
    # row is evidence too, and must never be treated as a simple omission.
    evidence.conflicts.update(extra.conflicts)
    for key in previous.keys() & (evidence.rejected.keys() | extra.rejected.keys()):
        # Do not let a second filtered record erase a contradiction in the
        # first reply, or a later valid row rehabilitate a rejected identity.
        if key in first or key in second or (
            key in evidence.rejected and key in extra.rejected
            and evidence.rejected[key] != extra.rejected[key]
        ):
            evidence.conflicts.add(key)
    evidence.rejected.update(extra.rejected)
    combined = first | second
    for key in evidence.rejected:
        combined.pop(key, None)
    for key in evidence.conflicts:
        combined.pop(key, None)
    identities = observed_identities(combined, evidence)
    for key, current in list(combined.items()):
        old = first.get(key) or previous.get(key)
        if old is None:
            continue
        try:
            target = ScheduleTarget(old, False)
            target.check_device(current, status_only=True)
            if matching_family(old, current) and not identities.get(target.parent_internal, set()) - {key}:
                continue
        except ResideoError:
            pass
        evidence.conflicts.add(key)
        del combined[key]
    return combined
