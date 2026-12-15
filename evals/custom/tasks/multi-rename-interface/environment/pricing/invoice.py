"""Invoice calculations."""

from pricing import catalog


def total_cents(lines):
    """Return the total price of validated invoice lines."""
    if type(lines) is not list:
        raise ValueError("lines must be a list")
    total = 0
    for line in lines:
        if type(line) is not dict or set(line) != {"sku", "quantity"}:
            raise ValueError("invalid invoice line")
        quantity = line["quantity"]
        if type(quantity) is not int or quantity < 1:
            raise ValueError("quantity must be a positive integer")
        total += catalog.lookup_price(line["sku"]) * quantity
    return total

