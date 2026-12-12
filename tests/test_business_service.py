import asyncio
from datetime import datetime
from decimal import Decimal

import pytest
from sqlmodel import Session, create_engine, select
from sqlmodel.pool import StaticPool

from argus.classification.business_service import run_business_identification
from argus.classification.schemas import BusinessIdentificationResult, IdentifiedBusiness
from argus.db import init_db
from argus.models import Business, Transaction


def _make_factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    init_db(engine)
    return engine, (lambda: Session(engine))


def _add_tx(
    session: Session,
    description: str,
    day: int,
    amount: str = "-10.00",
    business_id: int | None = None,
):
    tx = Transaction(
        account_id=1,
        purchased_at=datetime(2026, 1, day, 12, 0),
        description=description,
        amount=Decimal(amount),
        business_id=business_id,
    )
    session.add(tx)
    return tx


@pytest.mark.anyio
async def test_identifies_new_creates_unidentified_row_and_hits_cache_after_manual_edit():
    _, factory = _make_factory()
    with factory() as s:
        _add_tx(s, "Decathlon", 1)
        _add_tx(s, "Decathlon", 2)
        _add_tx(s, "Jesus Munoz Vidal", 3)
        s.commit()

    calls: list[str] = []

    async def fake_identify(merchant_name: str) -> BusinessIdentificationResult:
        calls.append(merchant_name)
        if merchant_name == "Decathlon":
            return BusinessIdentificationResult(
                identified=True,
                business=IdentifiedBusiness(business_name="Decathlon", description="Sports store"),
            )
        return BusinessIdentificationResult(identified=False, business=None)

    progress = await run_business_identification(factory, identify_fn=fake_identify)
    assert sorted(calls) == ["Decathlon", "Jesus Munoz Vidal"]
    assert progress.total_merchants == 2
    assert progress.processed_merchants == 2
    assert progress.updated_transactions == 3
    assert progress.newly_identified == 1
    assert progress.unidentified == 1
    assert progress.cache_hits == 0

    with factory() as s:
        unknown_biz = s.exec(select(Business).where(Business.unidentified.is_(True))).one()
        assert unknown_biz.business_name == "Jesus Munoz Vidal"
        assert unknown_biz.merchant_name == "jesus munoz vidal"
        # User manually identifies the business and renames it
        unknown_biz.business_name = "Dr. Jesus Munoz Dentist"
        unknown_biz.description = "Dental clinic"
        unknown_biz.unidentified = False
        s.add(unknown_biz)
        s.commit()
        manual_id = unknown_biz.id

    # New transactions for both merchants must hit cache with 0 LLM calls
    with factory() as s:
        _add_tx(s, "Decathlon", 4)
        _add_tx(s, "Jesus Munoz Vidal", 5)
        s.commit()

    calls.clear()
    progress2 = await run_business_identification(factory, identify_fn=fake_identify)
    assert calls == []
    assert progress2.cache_hits == 2
    assert progress2.updated_transactions == 2

    with factory() as s:
        txs = list(s.exec(select(Transaction).order_by(Transaction.purchased_at)).all())
        assert all(tx.business_id is not None for tx in txs)
        assert txs[2].business_id == manual_id
        assert txs[4].business_id == manual_id


@pytest.mark.anyio
async def test_dedupes_business_by_official_name_across_aliases():
    _, factory = _make_factory()
    with factory() as s:
        _add_tx(s, "SQ *BLUE HARBOR", 1)
        _add_tx(s, "BLUE HARBOR CAFE", 2)
        s.commit()

    async def fake_identify(merchant_name: str) -> BusinessIdentificationResult:
        return BusinessIdentificationResult(
            identified=True,
            business=IdentifiedBusiness(business_name="Blue Harbor Cafe", description="Coffee shop"),
        )

    await run_business_identification(factory, identify_fn=fake_identify)

    with factory() as s:
        businesses = list(s.exec(select(Business)).all())
        txs = list(s.exec(select(Transaction)).all())
        assert len(businesses) == 1
        assert txs[0].business_id == businesses[0].id
        assert txs[1].business_id == businesses[0].id


@pytest.mark.anyio
async def test_transient_error_leaves_pending_and_continues():
    _, factory = _make_factory()
    with factory() as s:
        _add_tx(s, "Alpha Shop", 1)
        _add_tx(s, "Flaky Merchant", 2)
        _add_tx(s, "Zeta Store", 3)
        s.commit()

    async def fake_identify(merchant_name: str) -> BusinessIdentificationResult:
        if merchant_name == "Flaky Merchant":
            raise RuntimeError("LLM timeout")
        return BusinessIdentificationResult(
            identified=True,
            business=IdentifiedBusiness(business_name=merchant_name, description="A store"),
        )

    progress = await run_business_identification(factory, identify_fn=fake_identify)
    assert progress.errors == 1
    assert progress.newly_identified == 2
    assert progress.updated_transactions == 2

    with factory() as s:
        flaky = s.exec(select(Transaction).where(Transaction.description == "Flaky Merchant")).one()
        assert flaky.business_id is None
        flaky_biz = s.exec(select(Business).where(Business.merchant_name == "flaky merchant")).first()
        assert flaky_biz is None


@pytest.mark.anyio
async def test_case_insensitive_grouping_and_blank_description_skipped():
    _, factory = _make_factory()
    with factory() as s:
        _add_tx(s, "Decathlon", 1)
        _add_tx(s, " decathlon ", 2)
        _add_tx(s, "   ", 3)
        s.commit()

    calls: list[str] = []

    async def fake_identify(merchant_name: str) -> BusinessIdentificationResult:
        calls.append(merchant_name)
        return BusinessIdentificationResult(
            identified=True,
            business=IdentifiedBusiness(business_name="Decathlon", description="Sports store"),
        )

    progress = await run_business_identification(factory, identify_fn=fake_identify)
    assert len(calls) == 1
    assert progress.total_merchants == 1
    assert progress.updated_transactions == 2


@pytest.mark.anyio
async def test_cancellation_stops_cleanly_between_merchants():
    _, factory = _make_factory()
    with factory() as s:
        _add_tx(s, "First Shop", 1)
        _add_tx(s, "Second Shop", 2)
        s.commit()

    cancel = asyncio.Event()

    async def fake_identify(merchant_name: str) -> BusinessIdentificationResult:
        cancel.set()
        return BusinessIdentificationResult(
            identified=True,
            business=IdentifiedBusiness(business_name=merchant_name, description="Shop"),
        )

    progress = await run_business_identification(factory, identify_fn=fake_identify, cancel_event=cancel)
    assert progress.processed_merchants == 1
    assert progress.updated_transactions == 1


@pytest.mark.anyio
async def test_unicode_uppercase_merchant_and_business_name_cache_and_dedupe():
    _, factory = _make_factory()
    with factory() as s:
        _add_tx(s, "CAFÉ CENTRAL", 1)
        _add_tx(s, "EL CORTE INGLÉS #1", 2)
        s.commit()

    calls: list[str] = []

    async def fake_identify(merchant_name: str) -> BusinessIdentificationResult:
        calls.append(merchant_name)
        if "CAFÉ" in merchant_name.upper():
            return BusinessIdentificationResult(
                identified=True,
                business=IdentifiedBusiness(business_name="CAFÉ CENTRAL", description="Cafe"),
            )
        return BusinessIdentificationResult(
            identified=True,
            business=IdentifiedBusiness(business_name="EL CORTE INGLÉS", description="Department store"),
        )

    p1 = await run_business_identification(factory, identify_fn=fake_identify)
    assert p1.errors == 0
    assert p1.newly_identified == 2
    assert p1.updated_transactions == 2

    # Run 2: repeat Unicode merchant in different casing (hits cache) + second alias resolving to same Unicode business
    with factory() as s:
        _add_tx(s, "  café central ", 3)
        _add_tx(s, "el corte inglés #2", 4)
        s.commit()

    calls.clear()
    p2 = await run_business_identification(factory, identify_fn=fake_identify)
    assert p2.errors == 0
    assert calls == ["el corte inglés #2"]
    assert p2.cache_hits == 1
    assert p2.newly_identified == 1
    assert p2.updated_transactions == 2

    with factory() as s:
        businesses = list(s.exec(select(Business)).all())
        assert len(businesses) == 2
        assert {b.merchant_name for b in businesses} == {"café central", "el corte inglés #1"}
        txs = list(s.exec(select(Transaction)).all())
        assert all(tx.business_id is not None for tx in txs)
