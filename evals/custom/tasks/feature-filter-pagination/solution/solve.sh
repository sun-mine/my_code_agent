#!/bin/sh
set -eu

app_dir=${APP_DIR:-/app}
cat > "$app_dir/item_query.py" <<'PY'
"""Filtering and pagination for item dictionaries."""


def query_items(items, category, max_price, order, page, page_size):
    if type(items) is not list:
        raise ValueError("items must be a list")
    seen_ids = set()
    for item in items:
        if type(item) is not dict or not {"id", "category", "price"}.issubset(item):
            raise ValueError("invalid item")
        item_id = item["id"]
        item_category = item["category"]
        price = item["price"]
        if type(item_id) is not str or not item_id or item_id in seen_ids:
            raise ValueError("item ids must be non-empty and unique")
        if type(item_category) is not str or not item_category:
            raise ValueError("item category must be a non-empty string")
        if type(price) is not int or price < 0:
            raise ValueError("item price must be a non-negative integer")
        seen_ids.add(item_id)

    if category is not None and (type(category) is not str or not category):
        raise ValueError("invalid category filter")
    if max_price is not None and (type(max_price) is not int or max_price < 0):
        raise ValueError("invalid maximum price")
    if type(order) is not str or order not in {"id_asc", "id_desc", "price_asc", "price_desc"}:
        raise ValueError("invalid order")
    if type(page) is not int or page < 1:
        raise ValueError("page must be a positive integer")
    if type(page_size) is not int or page_size < 1:
        raise ValueError("page_size must be a positive integer")

    filtered = [
        item
        for item in items
        if (category is None or item["category"] == category)
        and (max_price is None or item["price"] <= max_price)
    ]
    if order.startswith("price_"):
        ordered = sorted(filtered, key=lambda item: item["id"])
        ordered.sort(key=lambda item: item["price"], reverse=order == "price_desc")
    else:
        ordered = sorted(filtered, key=lambda item: item["id"], reverse=order == "id_desc")
    start = (page - 1) * page_size
    return [dict(item) for item in ordered[start:start + page_size]]
PY

