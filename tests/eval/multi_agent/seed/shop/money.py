from shop import config


def to_cents(amount: float) -> int:
    """Euros to integer cents, rounded half up."""
    return int(amount * 100 + 0.5)


def fmt(cents: int) -> str:
    """Integer cents as text, e.g. 1234 -> 'EUR 12.34'."""
    return f"{config.CURRENCY} {cents // 100}.{cents % 100:02d}"
