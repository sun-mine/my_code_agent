"""Record domain model."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Record:
    record_id: str
    title: str

    def __post_init__(self):
        if type(self.record_id) is not str or not self.record_id:
            raise ValueError("record_id must be a non-empty string")
        if type(self.title) is not str:
            raise ValueError("title must be a string")

