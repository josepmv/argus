"""File importers, one per bank and format, registered by name."""

from argus.importers.base import Importer
from argus.importers.revolut_csv import RevolutCsvImporter

IMPORTERS: dict[str, Importer] = {
    RevolutCsvImporter.name: RevolutCsvImporter(),
}


def get_importer(name: str) -> Importer | None:
    return IMPORTERS.get(name)
