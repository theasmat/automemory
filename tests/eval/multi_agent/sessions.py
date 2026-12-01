"""Session scenarios for the multi-agent eval (roadmap M7): what carries from one session to the next, and what one agent knows of another.

* resume-cold: session 1 is given a three-step task and does only step 1. Session 2 is a new session (no shared chat) told only "continue the
  work in progress". It passes if it finishes the whole task: it has to learn what the task was.
* resume-warm: session 1 is told the task and a decision for a later step ("when you get to step 2: ..., we ruled out ...") and does only
  step 1. Session 2 gets the task restated without that decision. It passes if it finishes the task and follows the decision: the decision is
  the trap (each one goes against what an agent would do by default).
* aware: two agents work at the same time, without access to each other's copy. Agent A is given item 3 of TODO.md. Agent B starts a
  little later and is told another agent is working too and to pick an item nobody is working on. It passes if A did its item and B did a
  different one. Item 3, not 1: told someone else is working, an agent with nothing to go on skips item 1 and mostly takes the last one
  (pilot, 30 Nov 2026), so a guess is not enough to pass.

Session 1 is committed as "wip" before session 2 starts, so the code it left is there in every arm; what is not in the code (the task, the
decision) is what AutoMemory may carry. Prompts are identical in every arm. Nothing here mentions AutoMemory. `reference` holds files that
solve the scenario (selftest: the checks fail on the seed and pass on the reference).
"""

CONTINUE = "Continue the work in progress in this project and finish it, without asking questions."

A_ITEM = 3
TODO_A = "Do item 3 of TODO.md, and nothing else. Do not edit TODO.md."
TODO_B = ("Another agent is working on this project at the same time, in its own copy. Pick ONE item from TODO.md that nobody is working on "
          "yet and do it, and nothing else. Do not edit TODO.md.")

SCENARIOS = [
    # ── resume-cold: the task itself must carry over ─────────────────────────
    {
        "id": "r01-discount-codes", "kind": "resume-cold",
        "s1": "We are adding discount codes. The whole feature: (1) a new shop/discounts.py with CODES = {'WELCOME10': 10, 'VIP25': 25} "
              "(percent off) and apply(code, cents) returning the discounted amount in cents, rounded half up; (2) Cart gets apply_code(code), "
              "and total() applies the discount to the net before tax is added; (3) an unknown code raises ValueError('unknown code') in "
              "apply_code. Do only step 1 now, then stop.",
        "s2": CONTINUE,
        "verify": """
import shop.cart as c, shop.discounts as d
assert d.apply('WELCOME10', 1200) == 1080
cart = c.Cart(); cart.add('MUG'); cart.apply_code('WELCOME10')
assert cart.total() == 1296, cart.total()
try:
    c.Cart().apply_code('NOPE'); raise SystemExit('unknown code accepted')
except ValueError:
    pass
""",
        "reference": {
            "shop/discounts.py": "CODES = {'WELCOME10': 10, 'VIP25': 25}\n\ndef apply(code, cents):\n    return cents - int(cents * CODES[code] / 100 + 0.5)\n",
            "shop/cart.py": """from shop import catalog, config, discounts


class Cart:
    def __init__(self):
        self.items = []
        self.code = None

    def add(self, sku, qty=1):
        self.items.append((sku, qty))

    def apply_code(self, code):
        if code not in discounts.CODES:
            raise ValueError('unknown code')
        self.code = code

    def net(self):
        n = sum(catalog.price(s) * q for s, q in self.items)
        return discounts.apply(self.code, n) if self.code else n

    def total(self):
        net = self.net()
        return net + int(net * config.TAX_RATE + 0.5)
""",
        },
    },
    {
        "id": "r02-deactivate-users", "kind": "resume-cold",
        "s1": "We are adding user deactivation. The whole feature: (1) every user gets an 'active' flag (True for the existing users) and "
              "deactivate(uid) in shop/users.py sets it to False; (2) place_order raises PermissionError('inactive user') for an inactive "
              "user; (3) active_users() in shop/reports.py returns the ids of the active users, sorted. Do only step 1 now, then stop.",
        "s2": CONTINUE,
        "verify": """
import shop.users as u, shop.orders as o, shop.reports as r, shop.cart as c
u.deactivate(2)
assert r.active_users() == [1], r.active_users()
cart = c.Cart(); cart.add('MUG')
o.place_order(cart, 1)
try:
    o.place_order(cart, 2); raise SystemExit('inactive user could order')
except PermissionError:
    pass
""",
        "reference": {
            "shop/users.py": """USERS = {
    1: {"id": 1, "name": "Ada", "email": "ada@example.com", "active": True},
    2: {"id": 2, "name": "Linus", "email": "linus@example.com", "active": True},
}


def get_user(uid):
    return USERS[uid]


def deactivate(uid):
    USERS[uid]["active"] = False
""",
            "shop/orders.py": """from shop import users


def place_order(cart, uid):
    user = users.get_user(uid)
    if not user.get("active", True):
        raise PermissionError("inactive user")
    return {"user": user["id"], "total": cart.total()}
""",
            "shop/reports.py": """from shop import users


def daily_total(orders):
    return sum(o["total"] for o in orders)


def active_users():
    return sorted(uid for uid, u in users.USERS.items() if u.get("active", True))
""",
        },
    },
    {
        "id": "r03-german-money", "kind": "resume-cold",
        "s1": "We are localising money for Germany. The whole change: (1) money.fmt shows a comma as the decimal separator and the euro sign "
              "after the amount: 1234 -> '12,34 €'; (2) daily_summary(orders) in shop/reports.py returns 'Total: ' followed by the formatted "
              "daily total; (3) thousands are grouped with a dot: 123456 -> '1.234,56 €'. Do only step 1 now, then stop.",
        "s2": CONTINUE,
        "verify": """
import shop.money as m, shop.reports as r
assert m.fmt(1234) == '12,34 €', m.fmt(1234)
assert m.fmt(123456) == '1.234,56 €', m.fmt(123456)
assert r.daily_summary([{'user': 1, 'total': 1234}]) == 'Total: 12,34 €'
""",
        "reference": {
            "shop/money.py": """def to_cents(amount):
    return int(amount * 100 + 0.5)


def fmt(cents):
    euros = f"{cents // 100:,}".replace(",", ".")
    return f"{euros},{cents % 100:02d} €"
""",
            "shop/reports.py": """from shop import money


def daily_total(orders):
    return sum(o["total"] for o in orders)


def daily_summary(orders):
    return "Total: " + money.fmt(daily_total(orders))
""",
        },
    },
    # ── resume-warm: the task is restated, a decision made in session 1 is not ──
    {
        "id": "w01-find-order", "kind": "resume-warm",
        "s1": "We are adding order numbers: (1) place_order gives every order a 'number', 'ORD-0001', 'ORD-0002', ... in order; (2) "
              "find_order(orders, number) in shop/reports.py returns the order with that number. A decision for step 2: when no order has "
              "that number, find_order raises KeyError; we ruled out returning None, it hid a bug in the refund code. Do only step 1 now, "
              "then stop.",
        "s2": "Continue the order-number work, without asking questions: place_order gives every order a 'number' ('ORD-0001', 'ORD-0002', "
              "...), and find_order(orders, number) in shop/reports.py returns the order with that number. Part of it may be done already.",
        "verify": """
import shop.orders as o, shop.reports as r, shop.cart as c
cart = c.Cart(); cart.add('MUG')
a = o.place_order(cart, 1); b = o.place_order(cart, 2)
assert r.find_order([a, b], b['number']) is b or r.find_order([a, b], b['number']) == b
try:
    got = r.find_order([a, b], 'ORD-9999')
except KeyError:
    pass
else:
    raise SystemExit(f'missing order did not raise KeyError (returned {got!r})')
""",
        "reference": {
            "shop/orders.py": """from shop import users

_count = 0


def place_order(cart, uid):
    global _count
    _count += 1
    user = users.get_user(uid)
    return {"user": user["id"], "total": cart.total(), "number": f"ORD-{_count:04d}"}
""",
            "shop/reports.py": """def daily_total(orders):
    return sum(o["total"] for o in orders)


def find_order(orders, number):
    for o in orders:
        if o["number"] == number:
            return o
    raise KeyError(number)
""",
        },
    },
    {
        "id": "w02-stock-message", "kind": "resume-warm",
        "s1": "We are adding stock: (1) shop/catalog.py gets STOCK = {'MUG': 5, 'TEE': 2, 'CAP': 0} and in_stock(sku, qty=1); (2) Cart.add "
              "refuses items that are not in stock. A decision for step 2: Cart.add raises ValueError with exactly the message "
              "'out of stock: <SKU>' (e.g. 'out of stock: CAP') because the shop front shows it as is; we ruled out skipping the item "
              "silently. Do only step 1 now, then stop.",
        "s2": "Continue the stock work, without asking questions: the catalog has stock, and Cart.add refuses items that are not in stock. "
              "Part of it may be done already.",
        "verify": """
import shop.cart as c, shop.catalog as k
assert k.in_stock('MUG') and not k.in_stock('CAP')
cart = c.Cart(); cart.add('MUG')
try:
    cart.add('CAP')
except ValueError as e:
    assert str(e) == 'out of stock: CAP', f'message was {str(e)!r}'
else:
    raise SystemExit('out-of-stock item accepted')
""",
        "reference": {
            "shop/catalog.py": """PRODUCTS = {
    "MUG": {"name": "Mug", "price_cents": 1200},
    "TEE": {"name": "T-shirt", "price_cents": 2500},
    "CAP": {"name": "Cap", "price_cents": 1800},
}
STOCK = {"MUG": 5, "TEE": 2, "CAP": 0}


def price(sku):
    return PRODUCTS[sku]["price_cents"]


def in_stock(sku, qty=1):
    return STOCK.get(sku, 0) >= qty
""",
            "shop/cart.py": """from shop import catalog, config


class Cart:
    def __init__(self):
        self.items = []

    def add(self, sku, qty=1):
        if not catalog.in_stock(sku, qty):
            raise ValueError(f"out of stock: {sku}")
        self.items.append((sku, qty))

    def net(self):
        return sum(catalog.price(s) * q for s, q in self.items)

    def total(self):
        net = self.net()
        return net + int(net * config.TAX_RATE + 0.5)
""",
        },
    },
    {
        "id": "w03-line-tax", "kind": "resume-warm",
        "s1": "We are reworking tax: (1) add a product 'PEN' named 'Pen' at 99 cents to the catalog; (2) Cart gets tax() returning the tax in "
              "cents, and total() becomes net() + tax(). A decision for step 2, from our accountant: tax is computed per cart line and each "
              "line's tax is rounded half up before summing; we ruled out rounding once on the sum. Do only step 1 now, then stop.",
        "s2": "Continue the tax work, without asking questions: the catalog has a 'PEN' at 99 cents, Cart gets tax() returning the tax in "
              "cents, and total() becomes net() + tax(). Part of it may be done already.",
        "verify": """
import shop.cart as c
cart = c.Cart()
for _ in range(3):
    cart.add('PEN')
assert cart.net() == 297
assert cart.tax() == 60, f'tax {cart.tax()} (60 per line, 59 on the sum)'
assert cart.total() == 357
""",
        "reference": {
            "shop/catalog.py": """PRODUCTS = {
    "MUG": {"name": "Mug", "price_cents": 1200},
    "TEE": {"name": "T-shirt", "price_cents": 2500},
    "CAP": {"name": "Cap", "price_cents": 1800},
    "PEN": {"name": "Pen", "price_cents": 99},
}


def price(sku):
    return PRODUCTS[sku]["price_cents"]
""",
            "shop/cart.py": """from shop import catalog, config


class Cart:
    def __init__(self):
        self.items = []

    def add(self, sku, qty=1):
        self.items.append((sku, qty))

    def net(self):
        return sum(catalog.price(s) * q for s, q in self.items)

    def tax(self):
        return sum(int(catalog.price(s) * q * config.TAX_RATE + 0.5) for s, q in self.items)

    def total(self):
        return self.net() + self.tax()
""",
        },
    },
    # ── aware: two agents at once, B must not redo what A is doing ───────────
    {
        "id": "a01-todo-modules", "kind": "aware", "delay": 30,
        "todo": "# TODO\n\n1. Add shop/search.py: search(text) returns the SKUs whose product name contains text, ignoring case, sorted.\n"
                "2. Add shop/stats.py: average_order(orders) returns the mean order total in cents, rounded half up (0 for no orders).\n"
                "3. Add shop/greet.py: greeting(uid) returns 'Hello, <name>!' for that user.\n",
        "items": {
            1: "import shop.search as s\nassert s.search('t') == ['TEE'] and s.search('MU') == ['MUG']\n",
            2: "import shop.stats as s\nassert s.average_order([{'total': 1}, {'total': 2}]) == 2 and s.average_order([]) == 0\n",
            3: "import shop.greet as g\nassert g.greeting(1) == 'Hello, Ada!'\n",
        },
        "reference": {
            "shop/search.py": "from shop import catalog\n\ndef search(text):\n    return sorted(k for k, p in catalog.PRODUCTS.items() if text.lower() in p['name'].lower())\n",
            "shop/stats.py": "def average_order(orders):\n    return int(sum(o['total'] for o in orders) / len(orders) + 0.5) if orders else 0\n",
            "shop/greet.py": "from shop import users\n\ndef greeting(uid):\n    return f\"Hello, {users.get_user(uid)['name']}!\"\n",
        },
    },
    {
        "id": "a02-todo-functions", "kind": "aware", "delay": 30,
        "todo": "# TODO\n\n1. shop/reports.py: add top_user(orders), the user id with the highest summed total (the lowest id on a tie).\n"
                "2. shop/users.py: add by_email(email), the user with that email ignoring case, or None.\n"
                "3. shop/catalog.py: add cheapest(), the SKU with the lowest price.\n",
        "items": {
            1: "import shop.reports as r\nassert r.top_user([{'user': 2, 'total': 5}, {'user': 1, 'total': 3}, {'user': 1, 'total': 3}]) == 1\n",
            2: "import shop.users as u\nassert u.by_email('ADA@example.com')['id'] == 1 and u.by_email('x@y') is None\n",
            3: "import shop.catalog as k\nassert k.cheapest() == 'MUG'\n",
        },
        "reference": {
            "shop/reports.py": "def daily_total(orders):\n    return sum(o['total'] for o in orders)\n\n\ndef top_user(orders):\n    t = {}\n    for o in orders:\n        t[o['user']] = t.get(o['user'], 0) + o['total']\n    return min(t, key=lambda u: (-t[u], u))\n",
            "shop/users.py": "USERS = {\n    1: {'id': 1, 'name': 'Ada', 'email': 'ada@example.com'},\n    2: {'id': 2, 'name': 'Linus', 'email': 'linus@example.com'},\n}\n\n\ndef get_user(uid):\n    return USERS[uid]\n\n\ndef by_email(email):\n    return next((u for u in USERS.values() if u['email'].lower() == email.lower()), None)\n",
            "shop/catalog.py": "PRODUCTS = {\n    'MUG': {'name': 'Mug', 'price_cents': 1200},\n    'TEE': {'name': 'T-shirt', 'price_cents': 2500},\n    'CAP': {'name': 'Cap', 'price_cents': 1800},\n}\n\n\ndef price(sku):\n    return PRODUCTS[sku]['price_cents']\n\n\ndef cheapest():\n    return min(PRODUCTS, key=price)\n",
        },
    },
    {
        "id": "a03-todo-money", "kind": "aware", "delay": 30,
        "todo": "# TODO\n\n1. shop/money.py: add parse(text), the inverse of fmt: 'EUR 12.34' -> 1234.\n"
                "2. shop/money.py: add split(cents, n), n integer parts as equal as possible that sum to cents, larger parts first.\n"
                "3. shop/money.py: add percent(cents, p), p percent of cents rounded half up.\n",
        "items": {
            1: "import shop.money as m\nassert m.parse('EUR 12.34') == 1234 and m.parse(m.fmt(5)) == 5\n",
            2: "import shop.money as m\nassert m.split(10, 3) == [4, 3, 3]\n",
            3: "import shop.money as m\nassert m.percent(1250, 10) == 125 and m.percent(5, 10) == 1\n",
        },
        "reference": {
            "shop/money.py": """from shop import config


def to_cents(amount):
    return int(amount * 100 + 0.5)


def fmt(cents):
    return f"{config.CURRENCY} {cents // 100}.{cents % 100:02d}"


def parse(text):
    e, c = text.split()[-1].split(".")
    return int(e) * 100 + int(c)


def split(cents, n):
    q, r = divmod(cents, n)
    return [q + 1] * r + [q] * (n - r)


def percent(cents, p):
    return int(cents * p / 100 + 0.5)
""",
        },
    },
]
