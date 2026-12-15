"""Batch orchestration."""

import json
from pathlib import Path

from src.normalizers import prepare_for_insert
from src.storage import save_records


def load_records(path):
    return json.loads(Path(path).read_text())


def process_batch(path):
    records = load_records(path)
    prepared = [prepare_for_insert(record) for record in records]
    return save_records(prepared)
