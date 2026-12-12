from sqlalchemy import text
from sqlmodel import Session, create_engine, select
from sqlmodel.pool import StaticPool

from argus.db import init_db
from argus.models import UNKNOWN_BUSINESS_ID, Business, BusinessLookup, Transaction


def _mem_engine():
    return create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)


def test_init_db_seeds_unknown_business_at_id_zero_idempotently():
    engine = _mem_engine()
    init_db(engine)
    init_db(engine)  # idempotent on second call

    with Session(engine) as session:
        unknown = session.get(Business, UNKNOWN_BUSINESS_ID)
        assert unknown is not None
        assert unknown.id == 0
        assert unknown.business_name == "Unidentified"

        real = Business(business_name="Decathlon", description="Sports retailer")
        session.add(real)
        session.commit()
        session.refresh(real)
        assert real.id is not None and real.id >= 1


def test_init_db_migrates_existing_transactions_table():
    engine = _mem_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE transactions ("
                "id INTEGER PRIMARY KEY, account_id INTEGER, purchased_at DATETIME NOT NULL, "
                "settled_at DATETIME, description VARCHAR NOT NULL, amount NUMERIC NOT NULL, fee NUMERIC NOT NULL)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO transactions (id, purchased_at, description, amount, fee) "
                "VALUES (1, '2026-01-01 10:00:00', 'Decathlon', -10.00, 0)"
            )
        )

    init_db(engine)

    with Session(engine) as session:
        tx = session.exec(select(Transaction)).one()
        assert tx.description == "Decathlon"
        assert tx.business_id is None
        assert session.get(Business, UNKNOWN_BUSINESS_ID) is not None


def test_business_lookup_links_to_business():
    engine = _mem_engine()
    init_db(engine)
    with Session(engine) as session:
        lookup = BusinessLookup(merchant_name="Jesus Munoz Vidal", business_id=UNKNOWN_BUSINESS_ID)
        session.add(lookup)
        session.commit()
        fetched = session.exec(select(BusinessLookup)).one()
        assert fetched.business_id == 0
