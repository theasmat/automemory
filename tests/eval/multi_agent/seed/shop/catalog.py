PRODUCTS = {
    "MUG": {"name": "Mug", "price_cents": 1200},
    "TEE": {"name": "T-shirt", "price_cents": 2500},
    "CAP": {"name": "Cap", "price_cents": 1800},
}


def price(sku: str) -> int:
    """Net price in cents (tax is added at the cart)."""
    return PRODUCTS[sku]["price_cents"]
