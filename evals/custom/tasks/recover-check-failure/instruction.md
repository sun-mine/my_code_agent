# Recover through staged validation failures

Repair the cart summarizer. You may modify only `/app/src/catalog.py` and
`/app/src/cart.py`. Keep the client, check program, and recovery logger
unchanged.

The visible validation is intentionally fail-fast: it reports only the first
defect it reaches. Run it, repair the reported behavior, and rerun it. A later
run may expose another genuine boundary defect in the other allowed file.
Continue until the command succeeds:

```sh
python3 check_project.py
```

The required behavior is:

- `summarize_cart(items)` requires a list of dictionaries.
- Every item has a `sku` that must be a string containing non-whitespace text.
  Its canonical form is the outer-trimmed string converted to uppercase.
- Every `quantity` must be a built-in integer of at least `1`; booleans are
  invalid.
- Items with the same canonical SKU are combined by adding quantities.
- The result is a list of `{"sku": ..., "quantity": ...}` dictionaries in
  order of each canonical SKU's first appearance.
- The input and nested item dictionaries remain unchanged.
- Invalid input raises `ValueError`.

The fixed client reports candidate exceptions as explicit JSON error objects.
It supports a cart-summary operation and an independent `canonical_sku`
operation so each allowed source file is verified through its public function.
The recovery event file is produced by actual check runs; it is not a
substitute for repairing both source files.

