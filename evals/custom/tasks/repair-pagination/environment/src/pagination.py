"""Pagination helpers."""


def paginate(items, page, page_size):
    """Return one page of items.

    This implementation is intentionally incomplete and contains boundary
    bugs. Repair it according to the task instructions.
    """
    start = page * page_size
    stop = start + page_size
    if stop > len(items):
        return []
    return items[start:stop]
