"""Normalization used by the active import path."""


def normalize_customer(record):
    email = record.get("email")
    if not isinstance(email, str):
        raise ValueError("customer email must be text")
    return {**record, "email": email.strip().lower()}


def prepare_for_insert(record):
    normalized = normalize_customer(record)
    return {**normalized, "status": normalized.get("status", "active")}
