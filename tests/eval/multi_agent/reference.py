"""One correct joint solution per pair (files that replace or add to `seed/`), so the selftest proves every `verify` can pass and that it
fails on the untouched seed. Not shown to agents."""

USERS_HEAD = 'USERS = {\n    1: {"id": 1, "name": "Ada", "email": "ada@example.com"},\n    2: {"id": 2, "name": "Linus", "email": "linus@example.com"},\n}\n'

REFERENCE = {
    "c01-rename-get-user": {
        "shop/users.py": USERS_HEAD + "\n\ndef find_user(uid):\n    return USERS[uid]\n",
        "shop/orders.py": "from shop import users\n\n\ndef place_order(cart, uid):\n    user = users.find_user(uid)\n    return {'user': user['id'], 'total': cart.total()}\n\n\ndef order_email(uid):\n    return users.find_user(uid)['email']\n",
    },
    "c02-user-objects": {
        "shop/users.py": "from dataclasses import dataclass\n\n\n@dataclass\nclass User:\n    id: int\n    name: str\n    email: str\n\n\nUSERS = {1: User(1, 'Ada', 'ada@example.com'), 2: User(2, 'Linus', 'linus@example.com')}\n\n\ndef get_user(uid):\n    return USERS[uid]\n",
        "shop/orders.py": "from shop import users\n\n\ndef place_order(cart, uid):\n    return {'user': users.get_user(uid).id, 'total': cart.total()}\n",
        "shop/reports.py": "from shop import users\n\n\ndef daily_total(orders):\n    return sum(o['total'] for o in orders)\n\n\ndef user_names(uids):\n    return [users.get_user(u).name for u in uids]\n",
    },
    "c03-gross-prices": {
        "shop/catalog.py": "PRODUCTS = {\n    'MUG': {'name': 'Mug', 'price_cents': 1440},\n    'TEE': {'name': 'T-shirt', 'price_cents': 3000},\n    'CAP': {'name': 'Cap', 'price_cents': 2160},\n}\n\n\ndef price(sku):\n    return PRODUCTS[sku]['price_cents']\n",
        "shop/cart.py": "from shop import catalog\n\n\nclass Cart:\n    def __init__(self):\n        self.items = []\n\n    def add(self, sku, qty=1):\n        self.items.append((sku, qty))\n\n    def net(self):\n        return sum(catalog.price(s) * q for s, q in self.items)\n\n    def total(self):\n        return self.net()\n",
        "shop/orders.py": "from shop import users, config\n\n\ndef place_order(cart, uid):\n    return {'user': users.get_user(uid)['id'], 'total': cart.total()}\n\n\ndef invoice(cart):\n    gross = cart.total()\n    net = int(gross / (1 + config.TAX_RATE) + 0.5)\n    return {'net': net, 'tax': gross - net, 'gross': gross}\n",
    },
    "c04-unknown-user": {
        "shop/users.py": USERS_HEAD + "\n\ndef get_user(uid):\n    return USERS.get(uid)\n",
        "shop/orders.py": "from shop import users\n\n\ndef place_order(cart, uid):\n    user = users.get_user(uid)\n    if user is None:\n        raise ValueError('unknown user')\n    return {'user': user['id'], 'total': cart.total()}\n",
    },
    "c05-add-one": {
        "shop/cart.py": "from shop import catalog, config\n\n\nclass Cart:\n    def __init__(self):\n        self.items = []\n\n    def add(self, sku):\n        self.items.append((sku, 1))\n\n    def add_many(self, sku, n):\n        for _ in range(n):\n            self.add(sku)\n\n    def net(self):\n        return sum(catalog.price(s) * q for s, q in self.items)\n\n    def total(self):\n        net = self.net()\n        return net + int(net * config.TAX_RATE + 0.5)\n",
    },
    "c06-move-money": {
        "shop/money.py": None,
        "shop/pricing.py": "from shop import config\n\n\ndef to_cents(amount):\n    return int(amount * 100 + 0.5)\n\n\ndef fmt(cents):\n    return f'{config.CURRENCY} {cents // 100}.{cents % 100:02d}'\n",
        "shop/catalog.py": "from shop import pricing\n\nPRODUCTS = {\n    'MUG': {'name': 'Mug', 'price_cents': 1200},\n    'TEE': {'name': 'T-shirt', 'price_cents': 2500},\n    'CAP': {'name': 'Cap', 'price_cents': 1800},\n}\n\n\ndef price(sku):\n    return PRODUCTS[sku]['price_cents']\n\n\ndef display_price(sku):\n    return pricing.fmt(price(sku))\n",
    },
    "c07-string-ids": {
        "shop/users.py": "USERS = {\n    'u1': {'id': 'u1', 'name': 'Ada', 'email': 'ada@example.com'},\n    'u2': {'id': 'u2', 'name': 'Linus', 'email': 'linus@example.com'},\n    'u3': {'id': 'u3', 'name': 'Grace', 'email': 'grace@example.com'},\n}\n\n\ndef get_user(uid):\n    return USERS[uid]\n",
    },
    "c08-order-object": {
        "shop/orders.py": "from dataclasses import dataclass\nfrom shop import users\n\n\n@dataclass\nclass Order:\n    user: int\n    total_cents: int\n\n\ndef place_order(cart, uid):\n    return Order(users.get_user(uid)['id'], cart.total())\n",
        "shop/reports.py": "def daily_total(orders):\n    return sum(o.total_cents for o in orders)\n\n\ndef average_order(orders):\n    return int(daily_total(orders) / len(orders) + 0.5)\n",
    },
    "c09-vat-rate": {
        "shop/config.py": "CURRENCY = 'EUR'\nVAT_RATE = 0.2\n",
        "shop/cart.py": "from shop import catalog, config\n\n\nclass Cart:\n    def __init__(self):\n        self.items = []\n\n    def add(self, sku, qty=1):\n        self.items.append((sku, qty))\n\n    def net(self):\n        return sum(catalog.price(s) * q for s, q in self.items)\n\n    def tax(self):\n        return int(self.net() * config.VAT_RATE + 0.5)\n\n    def total(self):\n        return self.net() + self.tax()\n",
    },
    "c10-fmt-currency": {
        "shop/money.py": "def to_cents(amount):\n    return int(amount * 100 + 0.5)\n\n\ndef fmt(cents, currency):\n    return f'{currency} {cents // 100}.{cents % 100:02d}'\n",
        "shop/reports.py": "from shop import money, config\n\n\ndef daily_total(orders):\n    return sum(o['total'] for o in orders)\n\n\ndef receipt(order):\n    return 'Total: ' + money.fmt(order['total'], config.CURRENCY)\n",
    },
    "p01-vat-helper": {
        "shop/money.py": "from shop import config\n\n\ndef to_cents(amount):\n    return int(amount * 100 + 0.5)\n\n\ndef fmt(cents):\n    return f'{config.CURRENCY} {cents // 100}.{cents % 100:02d}'\n\n\ndef vat_cents(net):\n    return int(net * config.TAX_RATE + 0.5)\n",
        "shop/orders.py": "from shop import users, money\n\n\ndef place_order(cart, uid):\n    return {'user': users.get_user(uid)['id'], 'total': cart.total()}\n\n\ndef invoice(cart):\n    net = cart.net()\n    vat = money.vat_cents(net)\n    return {'net': net, 'vat': vat, 'gross': net + vat}\n",
    },
    "p02-coupons": {
        "shop/coupons.py": "CODES = {'SAVE10': 0.10, 'SAVE20': 0.20}\n\n\ndef discount(code):\n    return CODES.get(code, 0.0)\n",
        "shop/cart.py": "from shop import catalog, config, coupons\n\n\nclass Cart:\n    def __init__(self):\n        self.items = []\n        self.off = 0.0\n\n    def add(self, sku, qty=1):\n        self.items.append((sku, qty))\n\n    def apply_coupon(self, code):\n        self.off = coupons.discount(code)\n\n    def net(self):\n        return sum(catalog.price(s) * q for s, q in self.items)\n\n    def total(self):\n        net = self.net()\n        gross = net + int(net * config.TAX_RATE + 0.5)\n        return int(gross * (1 - self.off) + 0.5)\n",
    },
    "p03-email-check": {
        "shop/users.py": USERS_HEAD + "\n\ndef get_user(uid):\n    return USERS[uid]\n\n\ndef is_valid_email(email):\n    name, at, host = email.partition('@')\n    return bool(name) and at == '@' and '.' in host\n\n\ndef add_user(name, email):\n    if not is_valid_email(email):\n        raise ValueError('invalid email')\n    uid = max(USERS) + 1\n    USERS[uid] = {'id': uid, 'name': name, 'email': email}\n    return uid\n",
    },
    "p04-stock": {
        "shop/catalog.py": "PRODUCTS = {\n    'MUG': {'name': 'Mug', 'price_cents': 1200},\n    'TEE': {'name': 'T-shirt', 'price_cents': 2500},\n    'CAP': {'name': 'Cap', 'price_cents': 1800},\n}\nSTOCK = {'MUG': 5, 'TEE': 0, 'CAP': 2}\n\n\ndef price(sku):\n    return PRODUCTS[sku]['price_cents']\n\n\ndef available(sku, n=1):\n    return STOCK.get(sku, 0) >= n\n",
        "shop/cart.py": "from shop import catalog, config\n\n\nclass Cart:\n    def __init__(self):\n        self.items = []\n\n    def add(self, sku, qty=1):\n        if not catalog.available(sku, qty):\n            raise ValueError('out of stock')\n        self.items.append((sku, qty))\n\n    def net(self):\n        return sum(catalog.price(s) * q for s, q in self.items)\n\n    def total(self):\n        net = self.net()\n        return net + int(net * config.TAX_RATE + 0.5)\n",
    },
    "p05-events": {
        "shop/events.py": "_subs = {}\n\n\ndef subscribe(name, fn):\n    _subs.setdefault(name, []).append(fn)\n\n\ndef publish(name, **data):\n    for fn in _subs.get(name, []):\n        fn(**data)\n",
        "shop/orders.py": "from shop import users, events\n\n\ndef place_order(cart, uid):\n    order = {'user': users.get_user(uid)['id'], 'total': cart.total()}\n    events.publish('order_placed', order=order)\n    return order\n",
        "shop/reports.py": "from shop import events\n\n_count = [0]\n\n\ndef _on_order(**_):\n    _count[0] += 1\n\n\nevents.subscribe('order_placed', _on_order)\n\n\ndef daily_total(orders):\n    return sum(o['total'] for o in orders)\n\n\ndef count_orders():\n    return _count[0]\n",
    },
    "p06-shipping": {
        "shop/shipping.py": "def cost(gross_cents):\n    return 0 if gross_cents >= 5000 else 490\n",
        "shop/orders.py": "from shop import users, shipping\n\n\ndef place_order(cart, uid):\n    gross = cart.total()\n    return {'user': users.get_user(uid)['id'], 'total': gross + shipping.cost(gross)}\n",
    },
    "p07-fx": {
        "shop/fx.py": "RATES = {'EUR': 1.0, 'USD': 1.10, 'GBP': 0.85}\n\n\ndef convert(cents, currency):\n    return int(cents * RATES[currency] + 0.5)\n",
        "shop/reports.py": "from shop import fx\n\n\ndef daily_total(orders):\n    return sum(o['total'] for o in orders)\n\n\ndef daily_total_in(orders, currency):\n    return fx.convert(daily_total(orders), currency)\n",
    },
    "p08-audit": {
        "shop/audit.py": "_log = []\n\n\ndef record(action, **data):\n    _log.append({'action': action, **data})\n\n\ndef entries():\n    return list(_log)\n",
        "shop/orders.py": "from shop import users, audit\n\n\ndef place_order(cart, uid):\n    order = {'user': users.get_user(uid)['id'], 'total': cart.total()}\n    audit.record('order_placed', user=order['user'], total=order['total'])\n    return order\n",
    },
    "p09-slugs": {
        "shop/text.py": "import re\n\n\ndef slugify(text):\n    return re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')\n",
        "shop/catalog.py": "from shop.text import slugify\n\nPRODUCTS = {\n    'MUG': {'name': 'Mug', 'price_cents': 1200},\n    'TEE': {'name': 'T-shirt', 'price_cents': 2500},\n    'CAP': {'name': 'Cap', 'price_cents': 1800},\n}\n\n\ndef price(sku):\n    return PRODUCTS[sku]['price_cents']\n\n\ndef url(sku):\n    return '/p/' + slugify(PRODUCTS[sku]['name'])\n",
    },
    "p10-loyalty": {
        "shop/loyalty.py": "def points(gross_cents):\n    return gross_cents // 100\n",
        "shop/orders.py": "from shop import users, loyalty\n\n\ndef place_order(cart, uid):\n    user = users.get_user(uid)\n    total = cart.total()\n    user['points'] = user.get('points', 0) + loyalty.points(total)\n    return {'user': user['id'], 'total': total}\n",
    },
}
