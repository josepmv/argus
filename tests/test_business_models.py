from sqlalchemy import text
from sqlmodel import Session, create_engine, select
from sqlmodel.pool import StaticPool

from argus.db import init_db
from argus.models import Business, Transaction


def _mem_engine():
    return create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)


def test_init_db_starts_with_empty_businesses_table():
    engine = _mem_engine()
    init_db(engine)

    with Session(engine) as session:
        assert session.exec(select(Business)).all() == []
        biz = Business(business_name="Jesus Munoz Vidal", merchant_name="jesus munoz vidal", unidentified=True)
        session.add(biz)
        session.commit()
        session.refresh(biz)
        assert biz.id is not None and biz.id >= 1
        assert biz.unidentified is True


def test_init_db_migrates_existing_transactions_and_businesses_tables():
    engine = _mem_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE businesses ("
                "id INTEGER PRIMARY KEY, business_name VARCHAR NOT NULL, "
                "location VARCHAR, coordinates VARCHAR, web VARCHAR, description VARCHAR)"
            )
        )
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
        biz = Business(business_name="Decathlon", merchant_name="decathlon", unidentified=False)
        session.add(biz)
        session.commit()
        assert session.exec(select(Business)).one().unidentified is False
