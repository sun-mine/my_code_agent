"""Catalog price lookup."""

PRICES = {"PEN": 125, "BOOK": 850, "BAG": 3200}


def lookup_price(sku):
    """Return a price in cents for an exact SKU."""
    if type(sku) is not str or sku not in PRICES:
        raise ValueError("unknown SKU")
    return PRICES[sku]

