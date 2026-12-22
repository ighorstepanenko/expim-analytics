def to_kop(rub: float | int | str) -> int:
    """Rubles (number or API string like "1500.00") -> integer kopecks."""
    return round(float(rub) * 100)
