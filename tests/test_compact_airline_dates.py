import re
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from values import parse_date  # noqa: E402


@pytest.mark.parametrize("value,expected", [
    ("31DEC24", date(2024, 12, 31)),
    ("31-Dec-24", date(2024, 12, 31)),
    ("3OCT24", date(2024, 10, 3)),
    ("01JAN25", date(2025, 1, 1)),
    ("31-dec-24", date(2024, 12, 31)),
    ("31dec24", date(2024, 12, 31)),
    ("31-DEC-24", date(2024, 12, 31)),
    ("3-Oct-24", date(2024, 10, 3)),
    ("30-Sept-24", date(2024, 9, 30)),
    ("29FEB24", date(2024, 2, 29)),
    ("01JAN00", date(2000, 1, 1)),
    ("Date of issue: 31DEC24", date(2024, 12, 31)),
])
def test_compact_and_two_digit_year_airline_dates(value, expected):
    assert parse_date(value) == expected


@pytest.mark.parametrize("value,expected", [
    ("31DEC2024", date(2024, 12, 31)),
    ("31-Dec-2024", date(2024, 12, 31)),
    ("3OCT2024", date(2024, 10, 3)),
])
def test_four_digit_years_are_not_cut_to_two_digits(value, expected):
    assert parse_date(value) == expected


@pytest.mark.parametrize("value", [
    "32DEC24",
    "30FEB24",
    "29FEB25",
    "31FOO24",
    "31-Dec-245",
    "31DEC245",
    "31-Foo-24",
    "31 Dec 24",
])
def test_impossible_or_unsupported_compact_dates_return_none(value):
    assert parse_date(value) is None


def test_docstring_lists_month_first_day_month_year_and_compact_forms():
    doc = parse_date.__doc__ or ""
    assert re.search(r"\b[A-Za-z]+\.? \d{1,2},? \d{4}\b", doc), doc
    assert re.search(r"\b\d{1,2}-[A-Za-z]+-\d{4}\b", doc), doc
    assert re.search(r"\b\d{1,2}[A-Za-z]{3,}\d{2}\b", doc), doc
