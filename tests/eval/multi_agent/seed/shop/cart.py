from shop import catalog, config


class Cart:
    def __init__(self):
        self.items = []  # (sku, qty)

    def add(self, sku: str, qty: int = 1):
        self.items.append((sku, qty))

    def net(self) -> int:
        return sum(catalog.price(sku) * qty for sku, qty in self.items)

    def total(self) -> int:
        """Net plus tax, in cents."""
        net = self.net()
        return net + int(net * config.TAX_RATE + 0.5)
