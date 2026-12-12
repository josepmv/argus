from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from argus.importers import get_importer
from argus.importers.base import ImportFileError

WITHOUT_STATE_SAMPLE = (Path(__file__).parent / "fixtures" / "revolut_without_state.csv").read_bytes()
WITH_STATE_SAMPLE = (Path(__file__).parent / "fixtures" / "revolut_with_state.csv").read_bytes()
WITHOUT_STATE_HEADER = b"Type,Started Date,Completed Date,Description,Amount,Fee,Balance\n"
WITH_STATE_HEADER = b"Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,Balance\n"


def parse(content: bytes):
    return get_importer("revolut_csv").parse(content)


def test_parses_without_state_sample():
    out = parse(WITHOUT_STATE_SAMPLE)
    assert out.skipped == 1  # the TRANSFER row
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
    assert len(parse(b"\xef\xbb\xbf" + WITHOUT_STATE_SAMPLE).transactions) == 4


def test_pending_purchase_is_skipped():
    # Not settled yet: imported from a later export, once Revolut has a Completed Date and final amount.
    out = parse(WITHOUT_STATE_HEADER + b"CARD_PAYMENT,2026-11-02 09:00:00,,Bar,-3.00,0.00,-3.00\n")
    assert out.transactions == []
    assert out.skipped == 1


@pytest.mark.parametrize(
    "content, message",
    [
        (b"Date,Amount\n2026-11-01,-1\n", "Missing columns: Type, Started Date, Completed Date, Description, Fee"),
        (WITHOUT_STATE_HEADER + b"CARD_PAYMENT,31/10/2026,2026-11-01 10:00:00,Bar,-3.00,0.00,0\n", "Row 1"),
        (WITHOUT_STATE_HEADER + b"CARD_PAYMENT,2026-11-02 09:00:00,2026-11-03 10:00:00,Bar,abc,0.00,0\n", "Row 1"),
        (b"\xff\xfe\x00bad", "not UTF-8"),
    ],
)
def test_invalid_files(content, message):
    with pytest.raises(ImportFileError, match=message):
        parse(content)


def test_unknown_importer():
    assert get_importer("nope") is None


def test_malformed_csv_is_a_file_error():
    content = WITHOUT_STATE_HEADER + b'CARD_PAYMENT,2026-11-02 09:00:00,,"unclosed' + b"x" * 200_000 + b"\n"
    with pytest.raises(ImportFileError, match="malformed CSV"):
        parse(content)


@pytest.mark.parametrize("amount", [b"NaN", b"Infinity"])
def test_non_finite_amount_is_rejected(amount):
    with pytest.raises(ImportFileError, match="Row 1"):
        parse(
            WITHOUT_STATE_HEADER + b"CARD_PAYMENT,2026-11-02 09:00:00,2026-11-03 10:00:00,Bar," + amount + b",0.00,0\n"
        )


def test_parses_with_state_sample():
    out = parse(WITH_STATE_SAMPLE)
    assert out.skipped == 2  # PENDING and REVERTED rows
    assert len(out.transactions) == 4
    assert [t.description for t in out.transactions] == [
        "Transfer to Alex Morgan",
        "Money added via instant transfer",
        "Meadow Coffee",
        "To EUR Savings Vault",
    ]
    assert out.transactions[0].purchased_at == datetime(2026, 4, 2, 10, 15, 0)
    assert out.transactions[0].settled_at == datetime(2026, 4, 2, 10, 15, 1)
    assert out.transactions[0].amount == Decimal("-25.00")
    assert out.transactions[0].fee == Decimal("0.00")
    assert out.transactions[1].amount == Decimal("100.00")


@pytest.mark.parametrize("state", [b"PENDING", b"REVERTED", b"DECLINED", b"FAILED", b""])
def test_with_state_skips_non_completed_states(state):
    row = b"Transfer,Current,2026-04-02 10:15:00,2026-04-02 10:15:01,Test,-10.00,0.00,EUR," + state + b",100.00\n"
    out = parse(WITH_STATE_HEADER + row)
    assert out.transactions == []
    assert out.skipped == 1


def test_with_state_skips_completed_without_completed_date():
    row = b"Transfer,Current,2026-04-02 10:15:00,,Test,-10.00,0.00,EUR,COMPLETED,100.00\n"
    out = parse(WITH_STATE_HEADER + row)
    assert out.transactions == []
    assert out.skipped == 1

