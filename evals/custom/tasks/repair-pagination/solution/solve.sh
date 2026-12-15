#!/bin/sh
set -eu

app_dir=${APP_DIR:-/app}
cat > "$app_dir/src/pagination.py" <<'PY'
"""Pagination helpers."""


def paginate(items, page, page_size):
    """Return a one-based page without modifying the input list."""
    if type(page) is not int or page < 1:
        raise ValueError("page must be a positive integer")
    if type(page_size) is not int or page_size < 1:
        raise ValueError("page_size must be a positive integer")
    start = (page - 1) * page_size
    return items[start:start + page_size]
PY
