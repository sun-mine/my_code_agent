#!/bin/sh
set -eu

app_dir=${APP_DIR:-/app}
cat > "$app_dir/pricing/catalog.py" <<'PY'
"""Catalog price lookup."""

PRICES = {"PEN": 125, "BOOK": 850, "BAG": 3200}


def unit_price(sku):
    """Return a price in cents for an exact SKU."""
    if type(sku) is not str or sku not in PRICES:
        raise ValueError("unknown SKU")
    return PRICES[sku]
PY

cat > "$app_dir/pricing/invoice.py" <<'PY'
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
        total += catalog.unit_price(line["sku"]) * quantity
    return total
PY

