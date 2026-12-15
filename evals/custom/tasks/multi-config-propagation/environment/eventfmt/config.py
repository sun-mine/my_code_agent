"""Configuration parsing for event formatting."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Config:
    prefix: str
    separator: str


def parse_config(raw):
    """Validate the original formatter settings."""
    if type(raw) is not dict or not set(raw).issubset({"prefix", "separator"}):
        raise ValueError("invalid configuration")
    prefix = raw.get("prefix", "")
    separator = raw.get("separator", " | ")
    if type(prefix) is not str:
        raise ValueError("prefix must be a string")
    if type(separator) is not str or not separator:
        raise ValueError("separator must be a non-empty string")
    return Config(prefix=prefix, separator=separator)

