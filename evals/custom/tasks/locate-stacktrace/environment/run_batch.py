"""Small entry point used by the failed nightly batch."""

from src.pipeline import process_batch


if __name__ == "__main__":
    process_batch("fixtures/customers.json")
