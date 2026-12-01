from shop import users


def place_order(cart, uid):
    """An order for a user: a dict with the user's id and the cart total in cents."""
    user = users.get_user(uid)
    return {"user": user["id"], "total": cart.total()}
