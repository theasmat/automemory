def daily_total(orders) -> int:
    """Sum of order totals, in cents."""
    return sum(o["total"] for o in orders)
