# Implement filtered, sorted pagination

Implement `query_items` in `/app/item_query.py`. You may modify only that
file. Keep `/app/client.py` and every other file unchanged.

The function signature is:

```python
query_items(items, category, max_price, order, page, page_size)
```

Every item must be a dictionary containing at least these fields:

- `id`: a non-empty built-in string, unique across the input list;
- `category`: a non-empty built-in string;
- `price`: a non-negative built-in integer (booleans do not count).

Additional fields are allowed and must be preserved in returned items. The
function validates every item before filtering, including items that a filter
would exclude. Invalid input raises `ValueError`.

Query arguments follow this contract:

- `category` is `None` or a non-empty built-in string. A string keeps exact
  category matches.
- `max_price` is `None` or a non-negative built-in integer. An integer keeps
  prices less than or equal to it.
- `order` is exactly `id_asc`, `id_desc`, `price_asc`, or `price_desc`.
- `page` and `page_size` are built-in integers of at least 1.

Apply operations in this order: validate, filter, sort, then paginate using
one-based page numbers. Pages beyond the result return `[]`. Price ordering
uses ascending `id` as the tie-breaker in both directions. Return new item
dictionaries and never mutate `items` or any input item.

The fixed client accepts a JSON object containing those six arguments. It
writes a success object with `result` and `input_unchanged`, or maps an
exception to an error object with the exception class name.

