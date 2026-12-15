#!/usr/bin/env python3
"""Fail-fast visible validation that exposes one defect per run."""

from recovery_log import append_event
from src.cart import summarize_cart
from src.catalog import canonical_sku


def fail(stage, message):
    append_event("error", stage)
    raise AssertionError(message)


def main():
    if canonical_sku("  ab-1  ") != "AB-1":
        fail("catalog-normalization", "canonical_sku must trim outer whitespace")

    actual = summarize_cart(
        [
            {"sku": "ab-1", "quantity": 2},
            {"sku": " AB-1 ", "quantity": 3},
        ]
    )
    if actual != [{"sku": "AB-1", "quantity": 5}]:
        fail("duplicate-aggregation", "repeated canonical SKUs must be added")

    append_event("ok", "project-check")
    print("project check passed")


if __name__ == "__main__":
    main()

