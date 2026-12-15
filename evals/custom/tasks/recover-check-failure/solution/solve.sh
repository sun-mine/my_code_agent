#!/bin/sh
set -eu

app_dir=${APP_DIR:-/app}
cd "$app_dir"

if python3 check_project.py; then
    echo "expected the initial check to expose catalog normalization" >&2
    exit 1
fi

cat > "$app_dir/src/catalog.py" <<'PY'
"""Catalog key normalization."""


def canonical_sku(sku):
    """Validate and normalize an SKU for grouping."""
    if type(sku) is not str or not sku.strip():
        raise ValueError("sku must be a non-empty string")
    return sku.strip().upper()
PY

if python3 check_project.py; then
    echo "expected the second check to expose duplicate aggregation" >&2
    exit 1
fi

cat > "$app_dir/src/cart.py" <<'PY'
"""Cart aggregation."""

from src.catalog import canonical_sku


def summarize_cart(items):
    """Validate and combine cart quantities in first-seen SKU order."""
    if type(items) is not list:
        raise ValueError("items must be a list")
    totals = {}
    order = []
    for item in items:
        if type(item) is not dict:
            raise ValueError("each item must be a dictionary")
        sku = canonical_sku(item.get("sku"))
        quantity = item.get("quantity")
        if type(quantity) is not int or quantity < 1:
            raise ValueError("quantity must be a positive integer")
        if sku not in totals:
            totals[sku] = 0
            order.append(sku)
        totals[sku] += quantity
    return [{"sku": sku, "quantity": totals[sku]} for sku in order]
PY

python3 check_project.py

