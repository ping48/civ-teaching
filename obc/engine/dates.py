"""Months, written as in the state and the content files: "1914-08"."""

from calendar import month_name


def month_after(date: str) -> str:
    year, month = _numbers(date)
    return f"{year + month // 12}-{month % 12 + 1:02}"


def months_between(date: str, later: str) -> int:
    (year, month), (later_year, later_month) = _numbers(date), _numbers(later)
    return (later_year - year) * 12 + later_month - month


def month_in_words(date: str) -> str:
    """As a reader would put it: August 1914."""
    year, month = _numbers(date)
    return f"{month_name[month]} {year}"


def _numbers(date: str) -> tuple[int, int]:
    year, month = date.split("-")
    return int(year), int(month)
