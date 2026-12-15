# Rename a pricing interface across its callers

The project in `/app` still exposes the old catalog function
`lookup_price(sku)`. Complete the interface rename to `unit_price(sku)` and
update the invoice layer to use the renamed function.

You may modify only these files:

- `/app/pricing/catalog.py`
- `/app/pricing/invoice.py`

Keep `/app/client.py` and every other file unchanged.

The required behavior is:

- `pricing.catalog` must expose `unit_price(sku)` and must no longer expose
  `lookup_price` (including as an alias).
- `unit_price` accepts only a built-in string that exactly matches a known SKU.
  The known prices, in cents, remain `PEN=125`, `BOOK=850`, and `BAG=3200`.
  Any other value raises `ValueError`.
- `pricing.invoice.total_cents(lines)` accepts a list of line dictionaries.
  Every line must have exactly the keys `sku` and `quantity`; `quantity` must
  be a built-in integer of at least 1. Invalid input raises `ValueError`.
- `total_cents` obtains prices through `catalog.unit_price`, supports repeated
  SKUs, returns `0` for an empty list, and never mutates its input.

The fixed client reads one JSON object from standard input. It supports:

```json
{"op":"surface"}
{"op":"price","sku":"PEN"}
{"op":"invoice","lines":[{"sku":"BOOK","quantity":2}]}
```

It writes `{"ok":true,"result":...,"input_unchanged":true}` on success.
If candidate code raises, it writes the exception class in an object such as
`{"ok":false,"error":"ValueError","input_unchanged":true}`.

