from dataclasses import dataclass
from typing import Protocol

from argus.models import Transaction


class ImportFileError(ValueError):
    """The uploaded file cannot be read by the importer. The message is shown to the user."""


@dataclass
class ParseOutput:
    transactions: list[Transaction]
    skipped: int


class Importer(Protocol):
    name: str
    label: str

    def parse(self, content: bytes) -> ParseOutput: ...
