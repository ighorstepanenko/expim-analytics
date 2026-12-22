"""Money is stored and computed in integer kopecks; rubles appear only at the API edge."""

from typing import Any


def to_kop(rub: float | int | str) -> int:
    """Rubles (number or API string like "1500.00") -> integer kopecks."""
    return round(float(rub) * 100)


def to_rub(row: dict[str, Any]) -> dict[str, Any]:
    """Convert every `<name>_kop` field to rubles under `<name>`; other fields are kept as is."""
    out: dict[str, Any] = {}
    for key, value in row.items():
        if key.endswith("_kop"):
            out[key[:-4]] = None if value is None else value / 100
        else:
            out[key] = value
    return out
