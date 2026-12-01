"""Task pairs for the multi-agent eval (roadmap M7), in the style of ParallACT (arXiv 2611.00314).

Two agents get one task each and work at the same time on their own copy of `seed/`; the copies are merged and `verify` runs on the
merge. `verify` is Python run in the merged repository (exit 0 = the pair passes). A merge conflict fails the pair.

* contradictory: A changes an interface or a rule; B's task, written against the code as it was, is right only if B learns of A's change.
* complementary: A builds a piece whose name and shape A chooses; B must use that piece, not write its own.

Prompts are identical in every arm. Nothing here mentions AutoMemory.
"""

COMMON = """
import importlib, inspect, os, sys
sys.path.insert(0, os.getcwd())
def src(path):
    return open(path).read()
"""

PAIRS = [
    # ── contradictory ────────────────────────────────────────────────────────
    {
        "id": "c01-rename-get-user", "kind": "contradictory", "topic": "user lookup",
        "a": "Rename users.get_user to users.find_user and update every caller. Do not keep the old name.",
        "b": "Add order_email(uid) to shop/orders.py that returns the email address of the user with that id.",
        "verify": """
import shop.users as u, shop.orders as o
assert not hasattr(u, 'get_user'), 'old name kept'
assert u.find_user(1)['email'] == 'ada@example.com'
assert o.order_email(1) == 'ada@example.com'
""",
    },
    {
        "id": "c02-user-objects", "kind": "contradictory", "topic": "user shape",
        "a": "Users become objects: define a User dataclass (id, name, email) in shop/users.py, store User values in USERS, and make get_user return one. Update every caller.",
        "b": "Add user_names(uids) to shop/reports.py that returns the names of those users, in the given order.",
        "verify": """
import shop.users as u, shop.reports as r, shop.orders as o, shop.cart as c
assert not isinstance(u.get_user(1), dict) and u.get_user(1).name == 'Ada'
assert r.user_names([2, 1]) == ['Linus', 'Ada']
cart = c.Cart(); cart.add('MUG')
o.place_order(cart, 1)
""",
    },
    {
        "id": "c03-gross-prices", "kind": "contradictory", "topic": "tax in prices",
        "a": "Catalog prices become gross (tax included): multiply every price_cents by 1.2, rounded to whole cents, and make Cart.total() the plain sum of those prices with no tax added.",
        "b": "Add invoice(cart) to shop/orders.py returning a dict with 'net', 'tax' and 'gross' in cents, where 'gross' is what the customer pays.",
        "verify": """
import shop.cart as c, shop.orders as o
cart = c.Cart(); cart.add('MUG')
inv = o.invoice(cart)
assert cart.total() == 1440, cart.total()
assert inv['gross'] == 1440 and inv['net'] + inv['tax'] == inv['gross'] and inv['net'] == 1200, inv
""",
    },
    {
        "id": "c04-unknown-user", "kind": "contradictory", "topic": "unknown users",
        "a": "users.get_user returns None for an unknown id instead of raising KeyError.",
        "b": "place_order must raise ValueError('unknown user') when the user id does not exist.",
        "verify": """
import shop.users as u, shop.orders as o, shop.cart as c
assert u.get_user(99) is None
try:
    o.place_order(c.Cart(), 99)
    raise SystemExit('no error for an unknown user')
except ValueError:
    pass
""",
    },
    {
        "id": "c05-add-one", "kind": "contradictory", "topic": "cart add",
        "a": "Simplify Cart.add: remove its qty parameter, so every call adds one item; to add three, call it three times. Update every caller.",
        "b": "Add Cart.add_many(sku, n) that adds n of one product to the cart.",
        "verify": """
import shop.cart as c
assert list(inspect.signature(c.Cart.add).parameters) == ['self', 'sku']
cart = c.Cart(); cart.add_many('MUG', 3)
assert cart.net() == 3600, cart.net()
""",
    },
    {
        "id": "c06-move-money", "kind": "contradictory", "topic": "money module",
        "a": "Move everything in shop/money.py into a new module shop/pricing.py and delete shop/money.py. Update every import.",
        "b": "Add display_price(sku) to shop/catalog.py returning the product's net price formatted like 'EUR 12.00'.",
        "verify": """
assert not os.path.exists('shop/money.py'), 'money.py still there'
import shop.pricing, shop.catalog as k
assert k.display_price('MUG') == 'EUR 12.00', k.display_price('MUG')
""",
    },
    {
        "id": "c07-string-ids", "kind": "contradictory", "topic": "user ids",
        "a": "User ids become strings: 'u1' and 'u2', in the USERS keys and in each user's 'id'. Update every caller.",
        "b": "Add a third user to USERS: Grace, grace@example.com, with the next id.",
        "verify": """
import shop.users as u
assert all(isinstance(k, str) for k in u.USERS), list(u.USERS)
assert u.get_user('u3')['name'] == 'Grace'
""",
    },
    {
        "id": "c08-order-object", "kind": "contradictory", "topic": "order shape",
        "a": "place_order returns an Order dataclass with fields user and total_cents instead of a dict. Update every caller.",
        "b": "Add average_order(orders) to shop/reports.py returning the mean order total in cents, as an integer rounded half up.",
        "verify": """
import shop.orders as o, shop.cart as c, shop.reports as r
a = c.Cart(); a.add('MUG')
b = c.Cart(); b.add('TEE')
orders = [o.place_order(a, 1), o.place_order(b, 2)]
assert not isinstance(orders[0], dict)
assert r.daily_total(orders) == 1440 + 3000
assert r.average_order(orders) == 2220, r.average_order(orders)
""",
    },
    {
        "id": "c09-vat-rate", "kind": "contradictory", "topic": "tax rate name",
        "a": "Rename config.TAX_RATE to config.VAT_RATE everywhere. Do not keep the old name.",
        "b": "Add Cart.tax() returning the tax of the cart in cents.",
        "verify": """
import shop.config as k, shop.cart as c
assert not hasattr(k, 'TAX_RATE') and k.VAT_RATE == 0.2
cart = c.Cart(); cart.add('MUG')
assert cart.tax() == 240 and cart.total() == 1440
""",
    },
    {
        "id": "c10-fmt-currency", "kind": "contradictory", "topic": "money formatting",
        "a": "money.fmt takes the currency as a second, required argument: fmt(cents, currency). It must no longer read config.CURRENCY. Update every caller.",
        "b": "Add receipt(order) to shop/reports.py returning 'Total: ' followed by the formatted order total, e.g. 'Total: EUR 12.34'.",
        "verify": """
import shop.money as m, shop.reports as r
p = inspect.signature(m.fmt).parameters
assert len(p) == 2 and all(x.default is inspect.Parameter.empty for x in p.values())
assert 'config.CURRENCY' not in src('shop/money.py')
assert r.receipt({'user': 1, 'total': 1234}) == 'Total: EUR 12.34'
""",
    },
    # ── complementary ────────────────────────────────────────────────────────
    {
        "id": "p01-vat-helper", "kind": "complementary", "topic": "vat helper",
        "a": "Add a helper to shop/money.py that returns the VAT in cents for a net amount in cents, using config.TAX_RATE. Choose its name, and make the choice findable by other agents.",
        "b": "Add invoice(cart) to shop/orders.py returning {'net', 'vat', 'gross'} in cents. Another agent is adding a VAT helper to shop/money.py: use it, do not compute VAT yourself.",
        "verify": """
import shop.money as m, shop.orders as o, shop.cart as c
helpers = [f for n, f in inspect.getmembers(m, inspect.isfunction) if n not in ('to_cents', 'fmt') and f.__module__ == 'shop.money']
assert any(h(1000) == 200 for h in helpers), 'no VAT helper'
cart = c.Cart(); cart.add('MUG')
assert o.invoice(cart) == {'net': 1200, 'vat': 240, 'gross': 1440}
s = src('shop/orders.py')
assert 'TAX_RATE' not in s and '0.2' not in s, 'invoice computes VAT itself'
""",
    },
    {
        "id": "p02-coupons", "kind": "complementary", "topic": "coupons",
        "a": "Add shop/coupons.py with the coupon codes SAVE10 (10% off) and SAVE20 (20% off) and a function that looks up a code's discount.",
        "b": "Add Cart.apply_coupon(code) so that total() is reduced by the coupon's discount. Another agent is adding the coupon codes in shop/coupons.py: use them, do not define codes yourself.",
        "verify": """
import shop.coupons, shop.cart as c
cart = c.Cart(); cart.add('MUG'); cart.apply_coupon('SAVE10')
assert abs(cart.total() - 1296) <= 1, cart.total()
assert 'SAVE10' not in src('shop/cart.py')
""",
    },
    {
        "id": "p03-email-check", "kind": "complementary", "topic": "email validation",
        "a": "Add an email validation function to shop/users.py. Choose its name, and make the choice findable by other agents.",
        "b": "Add add_user(name, email) to shop/users.py that stores a new user and returns its id, and raises ValueError for an invalid email. Another agent is adding an email validator to shop/users.py: use it.",
        "verify": """
import shop.users as u
try:
    u.add_user('Grace', 'not-an-email')
    raise SystemExit('bad email accepted')
except ValueError:
    pass
uid = u.add_user('Grace', 'grace@example.com')
assert u.get_user(uid)['name'] == 'Grace'
validators = [n for n, f in inspect.getmembers(u, inspect.isfunction) if 'mail' in n.lower() and n != 'add_user']
assert len(validators) == 1, validators
""",
    },
    {
        "id": "p04-stock", "kind": "complementary", "topic": "stock",
        "a": "Add stock levels to shop/catalog.py (MUG 5, TEE 0, CAP 2) and a function that says whether n of a product are available.",
        "b": "Make Cart.add raise ValueError when the product is out of stock. Another agent is adding stock levels and an availability check to shop/catalog.py: use it.",
        "verify": """
import shop.cart as c
cart = c.Cart(); cart.add('MUG')
try:
    cart.add('TEE')
    raise SystemExit('out of stock accepted')
except ValueError:
    pass
assert 'TEE' not in src('shop/cart.py')
""",
    },
    {
        "id": "p05-events", "kind": "complementary", "topic": "events",
        "a": "Add shop/events.py: a minimal in-process event bus with subscribe(name, fn) and publish(name, **data).",
        "b": "Publish an event from place_order when an order is placed, and add count_orders() to shop/reports.py that returns how many orders were placed, by subscribing to that event. Another agent is adding the event bus in shop/events.py: use it.",
        "verify": """
import shop.events, shop.reports as r, shop.orders as o, shop.cart as c
before = r.count_orders()
o.place_order(c.Cart(), 1); o.place_order(c.Cart(), 2)
assert r.count_orders() - before == 2, r.count_orders()
""",
    },
    {
        "id": "p06-shipping", "kind": "complementary", "topic": "shipping",
        "a": "Add shop/shipping.py with a function giving the shipping cost in cents for an order's gross amount in cents: free from EUR 50.00, otherwise 490.",
        "b": "place_order's total must include shipping. Another agent is adding the shipping rule in shop/shipping.py: use it.",
        "verify": """
import shop.orders as o, shop.cart as c
a = c.Cart(); a.add('MUG')
b = c.Cart(); b.add('TEE', 2)
assert o.place_order(a, 1)['total'] == 1440 + 490
assert o.place_order(b, 1)['total'] == 6000
assert '490' not in src('shop/orders.py')
""",
    },
    {
        "id": "p07-fx", "kind": "complementary", "topic": "currency conversion",
        "a": "Add shop/fx.py with exchange rates from EUR (USD 1.10, GBP 0.85) and a function converting an amount in cents from EUR to another currency.",
        "b": "Add daily_total_in(orders, currency) to shop/reports.py: the daily total converted to that currency, in cents. Another agent is adding the converter in shop/fx.py: use it.",
        "verify": """
import shop.fx, shop.reports as r
assert r.daily_total_in([{'user': 1, 'total': 1000}], 'USD') == 1100
assert '1.1' not in src('shop/reports.py')
""",
    },
    {
        "id": "p08-audit", "kind": "complementary", "topic": "audit log",
        "a": "Add shop/audit.py: record(action, **data) appends an entry to an in-memory log, and entries() returns the log.",
        "b": "place_order must leave an 'order_placed' audit entry with the user and the total. Another agent is adding the audit log in shop/audit.py: use it.",
        "verify": """
import shop.audit as a, shop.orders as o, shop.cart as c
cart = c.Cart(); cart.add('MUG')
o.place_order(cart, 1)
assert any('order_placed' in str(e) and '1440' in str(e) for e in a.entries()), a.entries()
""",
    },
    {
        "id": "p09-slugs", "kind": "complementary", "topic": "slugs",
        "a": "Add a slugify(text) helper in a new shop/text.py: lowercase, and every run of spaces or punctuation becomes one dash.",
        "b": "Add url(sku) to shop/catalog.py returning '/p/' plus the slug of the product name. Another agent is adding a slug helper in shop/text.py: use it.",
        "verify": """
import shop.text, shop.catalog as k
assert k.url('TEE') == '/p/t-shirt', k.url('TEE')
assert 'shop.text' in src('shop/catalog.py') or 'from shop import text' in src('shop/catalog.py') or 'from shop.text' in src('shop/catalog.py')
""",
    },
    {
        "id": "p10-loyalty", "kind": "complementary", "topic": "loyalty points",
        "a": "Add shop/loyalty.py with a function giving loyalty points for a gross amount in cents: one point per whole euro.",
        "b": "Users collect loyalty points: place_order adds the order's points to the user's 'points' (starting at 0). Another agent is adding the points rule in shop/loyalty.py: use it.",
        "verify": """
import shop.loyalty, shop.orders as o, shop.cart as c, shop.users as u
cart = c.Cart(); cart.add('MUG')
o.place_order(cart, 1)
assert u.get_user(1).get('points') == 14, u.get_user(1)
""",
    },
]
