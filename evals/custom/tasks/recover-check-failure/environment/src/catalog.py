"""Catalog key normalization."""


def canonical_sku(sku):
    """Return the catalog key used for grouping."""
    return sku.upper()

