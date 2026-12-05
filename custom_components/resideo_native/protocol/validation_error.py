"""Report only locally defined hints from untrusted schedule validation errors."""

import json
import re

_MESSAGE_KEYS = {
    "message",
    "code",
    "errorcode",
    "errordescription",
    "title",
    "detail",
    "details",
    "errors",
    "modelstate",
    "error",
    "validationerrors",
}
_MAP_KEYS = {"errors", "modelstate", "validationerrors"}
_FIELDS = (
    "scheduleSubType",
    "scheduleType",
    "periodType",
    "startTime",
    "endTime",
    "heatSetPoint",
    "coolSetPoint",
    "fanSwitch",
    "selectedRooms",
    "priority",
    "dhwState",
    "timedSchedule",
    "geoFenceSchedule",
    "periods",
    "days",
)
_FIELD_NAMES = {name.lower(): name for name in _FIELDS}
_FIELD = re.compile(r"\b(" + "|".join(_FIELDS) + r")\b", re.IGNORECASE | re.ASCII)
_REASONS = (
    ("is required", re.compile(r"\b(?:missing|required|must be provided)\b")),
    ("is unsupported", re.compile(r"\b(?:unsupported|not supported|not allowed)\b")),
    (
        "is out of range",
        re.compile(r"\b(?:out of range|minimum|maximum|must be between)\b"),
    ),
    ("is duplicated", re.compile(r"\b(?:duplicate|duplicated)\b")),
    (
        "conflicts with another setting",
        re.compile(r"\b(?:conflict|conflicting|overlap|overlapping)\b"),
    ),
    ("invalid", re.compile(r"\b(?:invalid|incorrect|malformed|not valid)\b")),
)


def _field_hint(value: str) -> str:
    # The final recognized field is the most specific in a model path such
    # as request.days[0].periods[1].startTime.
    matches = _FIELD.findall(value[:600])
    return _FIELD_NAMES[matches[-1].lower()] if matches else ""


def schedule_validation_detail(text, secrets=()):
    """Return fixed labels only, even for errors embedded in free-form messages.

    Keep the optional secrets argument for compatibility. No caller needs to
    enumerate private values, which can also include previously unseen names.
    """
    try:
        payload = json.loads(text[:16384])
    except (ValueError, TypeError, RecursionError):
        return "No JSON validation detail returned"
    if not isinstance(payload, dict):
        return "No structured validation detail returned"

    hints: list[str] = []

    def collect(value, field="", depth=0, validation_map=False):
        if depth > 5 or len(hints) >= 8:
            return
        if isinstance(value, list):
            for child in value[:8]:
                collect(child, field, depth + 1, validation_map)
        elif isinstance(value, dict):
            for key, child in list(value.items())[:16]:
                label = key.casefold().replace("_", "").replace("-", "")
                child_field = _field_hint(key)
                if (
                    label not in _MESSAGE_KEYS
                    and not child_field
                    and not validation_map
                ):
                    continue
                collect(child, child_field or field, depth + 1, label in _MAP_KEYS)
        elif isinstance(value, str):
            message = value[:600].lower().replace("_", " ")
            field = _field_hint(message) or field
            reason = next(
                (name for name, pattern in _REASONS if pattern.search(message)), ""
            )
            if reason == "invalid":
                hint = f"Invalid {field or 'schedule value'}"
            elif reason:
                hint = f"{field or 'Schedule value'} {reason}"
            elif field:
                hint = f"Check {field}"
            else:
                return
            if hint not in hints:
                hints.append(hint)

    collect(payload)
    return "; ".join(hints) or "No recognized validation message returned"
