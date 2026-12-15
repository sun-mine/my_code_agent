"""URL slug generation."""


def slugify(title, max_length):
    """Return a short slug.

    The starter implementation does not yet normalize real-world titles.
    """
    return title.lower().replace(" ", "-")[:max_length]

