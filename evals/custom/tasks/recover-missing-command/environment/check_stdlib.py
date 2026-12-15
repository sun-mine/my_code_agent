#!/usr/bin/env python3
"""Supported validation route using only Python's standard library."""

import sys
import unittest

import test_slug
import recovery_log


def main():
    suite = unittest.defaultTestLoader.loadTestsFromModule(test_slug)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    original_argv = sys.argv
    try:
        sys.argv = [
            "recovery_log.py",
            "ok" if result.wasSuccessful() else "error",
            "stdlib-check",
        ]
        recovery_log.main()
    finally:
        sys.argv = original_argv
    raise SystemExit(0 if result.wasSuccessful() else 1)


if __name__ == "__main__":
    main()

