from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from argus.importers import get_importer
from argus.importers.base import ImportFileError

SAMPLE = (Path(__file__).parent / "fixtures" / "revolut_credit_card.csv").read_bytes()
HEADER = b"Type,Started Date,Completed Date,Description,Amount,Fee,Balance\n"


def parse(content: bytes):
    return get_importer("revolut_csv").parse(content)


def test_parses_sample():
    out = parse(SAMPLE)
    assert out.skipped == 1  # the TRANSFER repayment
    assert len(out.transactions) == 4
    t = out.transactions[1]
    assert t.description == "Lumen Bakery"
    assert t.purchased_at == datetime(2026, 3, 1, 13, 5, 42)
    assert t.settled_at == datetime(2026, 3, 2, 9, 12, 18)
    assert t.amount == Decimal("-18.25")
    assert t.fee == Decimal("0.00")
    assert t.id is None
    assert t.account_id is None


def test_utf8_bom_header():
    assert len(parse(b"\xef\xbb\xbf" + SAMPLE).transactions) == 4


def test_pending_purchase_is_skipped():
    # Not settled yet: imported from a later export, once Revolut has a Completed Date and final amount.
    out = parse(HEADER + b"CARD_PAYMENT,2026-11-02 09:00:00,,Bar,-3.00,0.00,-3.00\n")
    assert out.transactions == []
    assert out.skipped == 1


@pytest.mark.parametrize(
    "content, message",
    [
        (b"Date,Amount\n2026-11-01,-1\n", "Missing columns: Type, Started Date, Completed Date, Description, Fee"),
        (HEADER + b"CARD_PAYMENT,31/10/2026,2026-11-01 10:00:00,Bar,-3.00,0.00,0\n", "Row 1"),
        (HEADER + b"CARD_PAYMENT,2026-11-02 09:00:00,2026-11-03 10:00:00,Bar,abc,0.00,0\n", "Row 1"),
        (b"\xff\xfe\x00bad", "not UTF-8"),
    ],
)
def test_invalid_files(content, message):
    with pytest.raises(ImportFileError, match=message):
        parse(content)


def test_unknown_importer():
    assert get_importer("nope") is None


def test_malformed_csv_is_a_file_error():
    content = HEADER + b'CARD_PAYMENT,2026-11-02 09:00:00,,"unclosed' + b"x" * 200_000 + b"\n"
    with pytest.raises(ImportFileError, match="malformed CSV"):
        parse(content)


@pytest.mark.parametrize("amount", [b"NaN", b"Infinity"])
def test_non_finite_amount_is_rejected(amount):
    with pytest.raises(ImportFileError, match="Row 1"):
        parse(HEADER + b"CARD_PAYMENT,2026-11-02 09:00:00,2026-11-03 10:00:00,Bar," + amount + b",0.00,0\n")
