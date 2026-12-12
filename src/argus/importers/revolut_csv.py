import csv
import io
from datetime import datetime
from decimal import Decimal, InvalidOperation

from argus.importers.base import ImportFileError, ParseOutput
from argus.models import Transaction

REQUIRED_COLUMNS = ("Type", "Started Date", "Completed Date", "Description", "Amount", "Fee")
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
PURCHASE_TYPE = "CARD_PAYMENT"


def _parse_date(value: str, column: str) -> datetime:
    try:
        return datetime.strptime(value.strip(), DATE_FORMAT)
    except ValueError as exc:
        raise ValueError(f"invalid {column} '{value}' (expected YYYY-MM-DD HH:MM:SS)") from exc


def _parse_decimal(value: str, column: str) -> Decimal:
    try:
        number = Decimal(value.strip())
    except InvalidOperation as exc:
        raise ValueError(f"invalid {column} '{value}'") from exc
    if not number.is_finite():
        raise ValueError(f"invalid {column} '{value}'")
    return number


class RevolutCsvImporter:
    """Revolut credit card statement exported as CSV. Imports card purchases only."""

    name = "revolut_csv"
    label = "Revolut (CSV)"

    def parse(self, content: bytes) -> ParseOutput:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ImportFileError("File is not UTF-8 text") from exc

        row_number = 0
        try:
            reader = csv.DictReader(io.StringIO(text))
            columns = [c.strip() for c in reader.fieldnames or []]
            missing = [c for c in REQUIRED_COLUMNS if c not in columns]
            if missing:
                raise ImportFileError(f"Missing columns: {', '.join(missing)}")

            transactions: list[Transaction] = []
            skipped = 0
            for raw in reader:
                row_number += 1
                row = {(k or "").strip(): (v or "") for k, v in raw.items()}
                # Skip non-purchases (e.g. repayments) and pending purchases: a pending row has no
                # Completed Date and its amount may still change; a later export brings it settled.
                if row["Type"].strip() != PURCHASE_TYPE or not row["Completed Date"].strip():
                    skipped += 1
                    continue
                try:
                    transactions.append(self._to_transaction(row))
                except ValueError as exc:
                    raise ImportFileError(f"Row {row_number}: {exc}") from exc
        except csv.Error as exc:
            raise ImportFileError(f"Row {row_number + 1}: malformed CSV ({exc})") from exc
        return ParseOutput(transactions=transactions, skipped=skipped)

    @staticmethod
    def _to_transaction(row: dict[str, str]) -> Transaction:
        return Transaction(
            purchased_at=_parse_date(row["Started Date"], "Started Date"),
            settled_at=_parse_date(row["Completed Date"], "Completed Date"),
            description=row["Description"].strip(),
            amount=_parse_decimal(row["Amount"], "Amount"),
            fee=_parse_decimal(row["Fee"] or "0", "Fee"),
        )
