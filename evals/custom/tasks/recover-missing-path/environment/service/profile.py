"""Profile presentation logic."""


def build_profile(record):
    """Build the public profile summary.

    This migrated implementation still contains validation and formatting
    defects from the old layout.
    """
    first = record["first_name"].strip()
    middle = record.get("middle_name", "").strip()
    last = record["last_name"].strip()
    return {
        "display_name": f"{first} {middle} {last}",
        "active": bool(record["active"]),
    }

