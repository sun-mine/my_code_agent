#!/usr/bin/env python3
"""Small visible check that exercises the active call chain."""

from service.api import handle_profile


def main():
    result = handle_profile(
        {"first_name": " Ada ", "last_name": " Lovelace ", "active": False}
    )
    expected = {"display_name": "Ada Lovelace", "active": False}
    if result != expected:
        raise AssertionError(f"profile mismatch: {result!r}")
    print("profile check passed")


if __name__ == "__main__":
    main()

