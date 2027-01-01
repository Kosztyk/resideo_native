"""Jasper hold expiration is a local clock with minute precision."""

import pytest

from custom_components.resideo_native.protocol.jasper_clock import (
    expiry_difference,
    jasper_clock,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("00:00", "00:00"),
        ("8:00", "08:00"),
        ("8:00:00", "08:00"),
        ("18:44:35", "18:44"),
        ("23:59:59", "23:59"),
        ("6:44 pm", "18:44"),
        ("06:44PM", "18:44"),
        ("06:44:35 PM", "18:44"),
        ("12:00 AM", "00:00"),
        ("12:59:59am", "00:59"),
        ("12:00 PM", "12:00"),
        ("01:00am", "01:00"),
    ],
)
def test_normalize_jasper_local_expiry(raw, expected):
    assert jasper_clock(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        None,
        False,
        1844,
        {},
        "",
        "24:00",
        "18:60",
        "18:44:60",
        "18:44:5",
        "18:4",
        "00:00 AM",
        "13:44 PM",
        "06:44 AM PM",
        "18:44:35Z",
        "18:44+01:00",
        "2027-01-01T18:44:00",
        "18:44\n",
        "18:44 unknown",
    ],
)
def test_unknown_or_impossible_expiry_never_confirms(raw):
    assert jasper_clock(raw) is None


@pytest.mark.parametrize(
    ("reported", "expected", "minutes"),
    [
        ("19:50", "19:52", -2),
        ("20:02", "19:59", 3),
        ("23:59", "00:01", -2),
        ("00:01", "23:59", 2),
        ("19:50", "19:50", 0),
    ],
)
def test_expiry_difference_at_midnight(reported, expected, minutes):
    assert expiry_difference(reported, expected) == minutes
