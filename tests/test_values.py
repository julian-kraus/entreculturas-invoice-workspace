import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from values import parse_date  # noqa: E402


@pytest.mark.parametrize("value,expected", [
    ("Oct. 3, 2024", "2024-10-03"),
    ("Oct 3 2024", "2024-10-03"),
    ("October 3, 2024", "2024-10-03"),
    ("October 3 2024", "2024-10-03"),
    ("Sept. 3, 2024", "2024-09-03"),
    ("SEP 3, 2024", "2024-09-03"),
    ("octubre 3, 2024", "2024-10-03"),
    ("octobre 3, 2024", "2024-10-03"),
    ("31-Dec-2024", "2024-12-31"),
    ("31-DEC-2024", "2024-12-31"),
    ("31-dec-2024", "2024-12-31"),
    ("31-December-2024", "2024-12-31"),
    ("3-Oct-2024", "2024-10-03"),
    ("30-Sept-2024", "2024-09-30"),
    ("18 Septembre 2025", "2025-09-18"),
    ("28-10-25", "2025-10-28"),
    ("28/08/2025", "2025-08-28"),
    ("03/04/2025", "2025-04-03"),
    ("2025-08-28", "2025-08-28"),
    ("28 août 2025", "2025-08-28"),
    ("12 mars 2026", "2026-03-12"),
    ("12 de marzo de 2026", "2026-03-12"),
    ("3 Oct 2024", "2024-10-03"),
    ("31 DEC 2024", "2024-12-31"),
    ("31DEC2024", "2024-12-31"),
])
def test_parse_date_current_formats(value, expected):
    assert parse_date(value).isoformat() == expected


@pytest.mark.parametrize("value", [
    None, "", "hello", "Oct 2024", "31/02/2024", "12 items 2024",
    "31-Sept-2024", "31-Foo-2024", "32-Dec-2024", "Oct 32024",
    "Feb. 30, 2024", "Foo 3, 2024",
])
def test_parse_date_invalid_values(value):
    assert parse_date(value) is None


@pytest.mark.parametrize("value,expected", [
    ("31DEC24", "2024-12-31"),
    ("31-Dec-24", "2024-12-31"),
    ("3OCT24", "2024-10-03"),
    ("01JAN25", "2025-01-01"),
    ("31-dec-24", "2024-12-31"),
    ("31DEC2024", "2024-12-31"),
    ("31-Dec-2024", "2024-12-31"),
])
def test_parse_date_compact_airline_forms(value, expected):
    assert parse_date(value).isoformat() == expected


@pytest.mark.parametrize("value", [
    "32DEC24", "30FEB24", "31FOO24", "31-Dec-245", "31 Dec 24",
])
def test_parse_date_compact_airline_invalid_values(value):
    assert parse_date(value) is None
