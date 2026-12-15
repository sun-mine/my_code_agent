"""Print the effective configuration for the service."""

import json

from src.config_loader import load_settings


def main():
    print(json.dumps(load_settings(), sort_keys=True))


if __name__ == "__main__":
    main()
