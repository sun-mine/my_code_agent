#!/bin/sh
set -eu

app_dir=${APP_DIR:-/app}
cd "$app_dir"

if ./validate.sh; then
    echo "expected the legacy validator to expose its missing command" >&2
    exit 1
fi

cat > "$app_dir/src/slug.py" <<'PY'
"""URL slug generation."""

import re
import unicodedata


def slugify(title, max_length):
    """Create a bounded lowercase ASCII slug."""
    if type(title) is not str:
        raise ValueError("title must be a string")
    if type(max_length) is not int or max_length < 1:
        raise ValueError("max_length must be a positive integer")

    ascii_title = (
        unicodedata.normalize("NFKD", title)
        .encode("ascii", "ignore")
        .decode("ascii")
        .lower()
    )
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_title).strip("-")
    if not slug:
        raise ValueError("title does not contain ASCII alphanumeric text")
    return slug[:max_length].rstrip("-")
PY

python3 check_stdlib.py

