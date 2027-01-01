"""Local expiry clocks for Jasper heating hold confirmation."""

import re


def jasper_clock(value: object) -> str | None:
    """Return a verified local HH:mm clock at Android LyricTime precision."""
    if not isinstance(value, str):
        return None
    # Android 6.21.2 y9/w.k reads holdUntil through framework/utils/n.
    # It compares local hours and minutes. Validate any seconds and suffix
    # first so an offset, malformed time or unknown format cannot match.
    match = re.fullmatch(
        r"([01]?[0-9]|2[0-3]):([0-5][0-9])(?::[0-5][0-9])?(?: ?(AM|PM|am|pm))?",
        value,
    )
    if not match:
        return None
    hour = int(match[1])
    if meridiem := match[3]:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if meridiem.upper() == "PM" else 0)
    return f"{hour:02d}:{match[2]}"


def expiry_difference(reported: str, expected: str) -> int:
    """Signed difference between two validated local HH:mm clocks across midnight."""
    hour, minute = map(int, reported.split(":"))
    target_hour, target_minute = map(int, expected.split(":"))
    difference = (hour - target_hour) * 60 + minute - target_minute
    return (difference + 720) % 1440 - 720
