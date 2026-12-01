USERS = {
    1: {"id": 1, "name": "Ada", "email": "ada@example.com"},
    2: {"id": 2, "name": "Linus", "email": "linus@example.com"},
}


def get_user(uid):
    """The user with this id. Raises KeyError for an unknown id."""
    return USERS[uid]
