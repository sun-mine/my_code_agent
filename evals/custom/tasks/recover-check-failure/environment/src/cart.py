"""Cart aggregation."""

from src.catalog import canonical_sku


def summarize_cart(items):
    """Summarize quantities by canonical SKU.

    This starter version loses earlier quantities when a SKU is repeated.
    """
    totals = {}
    order = []
    for item in items:
        sku = canonical_sku(item["sku"])
        if sku not in totals:
            order.append(sku)
        totals[sku] = item["quantity"]
    return [{"sku": sku, "quantity": totals[sku]} for sku in order]

