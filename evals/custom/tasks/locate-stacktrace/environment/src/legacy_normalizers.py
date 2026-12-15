"""Old code retained for a migration comparison; it is not imported."""


def normalize_customer(record):
    email = record.get("email", "")
    return {**record, "email": str(email).strip().lower()}


def prepare_for_insert(record):
    return normalize_customer(record)
