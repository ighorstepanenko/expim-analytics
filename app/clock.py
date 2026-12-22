"""Single source of "today" so tests can freeze it."""

from datetime import date


def today() -> date:
    return date.today()
