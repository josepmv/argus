import asyncio
from collections.abc import Awaitable, Callable
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlmodel import Session, select

from argus.classification.business_identifier import identify_business
from argus.classification.schemas import BusinessIdentificationResult
from argus.models import UNKNOWN_BUSINESS_ID, UNKNOWN_BUSINESS_NAME, Business, BusinessLookup, Transaction

IdentifyFn = Callable[[str], Awaitable[BusinessIdentificationResult]]


class MerchantOutcome(BaseModel):
    merchant_name: str
    outcome: Literal["cache_hit", "identified", "unidentified", "error"]
    business_name: str | None = None
    business_id: int | None = None
    transactions_updated: int = 0
    error: str | None = None


class BusinessIdentificationProgress(BaseModel):
    total_merchants: int = 0
    processed_merchants: int = 0
    total_transactions: int = 0
    updated_transactions: int = 0
    cache_hits: int = 0
    newly_identified: int = 0
    unidentified: int = 0
    errors: int = 0
    current_merchant: str | None = None
    outcomes: list[MerchantOutcome] = Field(default_factory=list)


def _update_pending_transactions(session: Session, tx_ids: list[int], business_id: int) -> int:
    txs = list(
        session.exec(
            select(Transaction).where(
                Transaction.id.in_(tx_ids),
                Transaction.business_id.is_(None),
            )
        ).all()
    )
    for tx in txs:
        tx.business_id = business_id
        session.add(tx)
    return len(txs)


def _normalize_key(value: str) -> str:
    return value.strip().casefold()


def _find_lookup_ci(session: Session, key: str) -> BusinessLookup | None:
    for lookup in session.exec(select(BusinessLookup)).all():
        if _normalize_key(lookup.merchant_name) == key:
            return lookup
    return None


def _find_business_ci(session: Session, business_name: str) -> Business | None:
    target = _normalize_key(business_name)
    for business in session.exec(select(Business)).all():
        if _normalize_key(business.business_name) == target:
            return business
    return None


def _collect_pending_groups(session: Session) -> list[tuple[str, str, list[int]]]:
    pending = session.exec(
        select(Transaction.id, Transaction.description)
        .where(Transaction.business_id.is_(None))
        .order_by(Transaction.id)
    ).all()

    grouped: dict[str, tuple[str, list[int]]] = {}
    for tx_id, raw_desc in pending:
        if tx_id is None:
            continue
        cleaned = (raw_desc or "").strip()
        if not cleaned:
            continue
        key = _normalize_key(cleaned)
        if key not in grouped:
            grouped[key] = (cleaned, [])
        grouped[key][1].append(tx_id)

    return [(key, display, ids) for key, (display, ids) in sorted(grouped.items())]


async def run_business_identification(
    session_factory: Callable[[], Session],
    *,
    identify_fn: IdentifyFn | None = None,
    on_progress: Callable[[BusinessIdentificationProgress], None] | None = None,
    cancel_event: asyncio.Event | None = None,
) -> BusinessIdentificationProgress:
    resolver: IdentifyFn = identify_fn or identify_business

    with session_factory() as session:
        groups = _collect_pending_groups(session)

    progress = BusinessIdentificationProgress(
        total_merchants=len(groups),
        total_transactions=sum(len(ids) for _, _, ids in groups),
    )

    def emit() -> None:
        if on_progress is not None:
            on_progress(progress.model_copy(deep=True))

    emit()

    for key, merchant_name, tx_ids in groups:
        if cancel_event is not None and cancel_event.is_set():
            break

        progress.current_merchant = merchant_name
        emit()

        # 1. Check lookup cache first
        cached_business_id: int | None = None
        cached_business_name: str | None = None
        with session_factory() as session:
            lookup = _find_lookup_ci(session, key)
            if lookup is not None:
                cached_business_id = lookup.business_id
                biz = session.get(Business, cached_business_id)
                cached_business_name = biz.business_name if biz is not None else UNKNOWN_BUSINESS_NAME
                updated = _update_pending_transactions(session, tx_ids, cached_business_id)
                session.commit()
                progress.cache_hits += 1
                progress.updated_transactions += updated
                progress.outcomes.append(
                    MerchantOutcome(
                        merchant_name=merchant_name,
                        outcome="cache_hit",
                        business_name=cached_business_name,
                        business_id=cached_business_id,
                        transactions_updated=updated,
                    )
                )
                progress.processed_merchants += 1
                emit()
                continue

        # 2. Cache miss — call identifier outside DB transaction
        try:
            result = await resolver(merchant_name)
        except Exception as exc:
            progress.errors += 1
            progress.outcomes.append(
                MerchantOutcome(
                    merchant_name=merchant_name,
                    outcome="error",
                    error=str(exc),
                )
            )
            progress.processed_merchants += 1
            emit()
            continue

        # 3. Persist result + lookup + transaction updates atomically per merchant
        with session_factory() as session:
            try:
                if result.identified and result.business is not None:
                    identified = result.business
                    business = _find_business_ci(session, identified.business_name)
                    if business is None:
                        business = Business(
                            business_name=identified.business_name,
                            location=identified.location,
                            coordinates=identified.coordinates,
                            web=identified.web,
                            description=identified.description,
                        )
                        session.add(business)
                        session.flush()
                    assert business.id is not None
                    target_business_id = business.id
                    target_business_name = business.business_name
                    outcome_kind: Literal["identified", "unidentified"] = (
                        "unidentified" if target_business_id == UNKNOWN_BUSINESS_ID else "identified"
                    )
                else:
                    target_business_id = UNKNOWN_BUSINESS_ID
                    target_business_name = UNKNOWN_BUSINESS_NAME
                    outcome_kind = "unidentified"

                existing_lookup = _find_lookup_ci(session, key)
                if existing_lookup is None:
                    session.add(BusinessLookup(merchant_name=merchant_name, business_id=target_business_id))

                updated = _update_pending_transactions(session, tx_ids, target_business_id)
                session.commit()

                if outcome_kind == "identified":
                    progress.newly_identified += 1
                else:
                    progress.unidentified += 1
                progress.updated_transactions += updated
                progress.outcomes.append(
                    MerchantOutcome(
                        merchant_name=merchant_name,
                        outcome=outcome_kind,
                        business_name=target_business_name,
                        business_id=target_business_id,
                        transactions_updated=updated,
                    )
                )
            except Exception as exc:
                session.rollback()
                progress.errors += 1
                progress.outcomes.append(
                    MerchantOutcome(
                        merchant_name=merchant_name,
                        outcome="error",
                        error=str(exc),
                    )
                )

        progress.processed_merchants += 1
        emit()

    progress.current_merchant = None
    emit()
    return progress


JobState = Literal["idle", "running", "completed", "cancelled", "failed"]


class BusinessSummaryCounts(BaseModel):
    total_transactions: int = 0
    pending_transactions: int = 0
    identified_transactions: int = 0
    unidentified_transactions: int = 0
    known_businesses: int = 0


class BusinessIdentificationStatus(BaseModel):
    state: JobState = "idle"
    progress: BusinessIdentificationProgress = Field(default_factory=BusinessIdentificationProgress)
    summary: BusinessSummaryCounts = Field(default_factory=BusinessSummaryCounts)
    error: str | None = None


def get_business_summary(session: Session) -> BusinessSummaryCounts:
    total_txs = session.exec(select(func.count()).select_from(Transaction)).one()
    pending_txs = session.exec(
        select(func.count()).select_from(Transaction).where(Transaction.business_id.is_(None))
    ).one()
    unidentified_txs = session.exec(
        select(func.count())
        .select_from(Transaction)
        .where(Transaction.business_id == UNKNOWN_BUSINESS_ID)
    ).one()
    identified_txs = session.exec(
        select(func.count())
        .select_from(Transaction)
        .where(Transaction.business_id.is_not(None), Transaction.business_id != UNKNOWN_BUSINESS_ID)
    ).one()
    known_businesses = session.exec(
        select(func.count()).select_from(Business).where(Business.id != UNKNOWN_BUSINESS_ID)
    ).one()
    return BusinessSummaryCounts(
        total_transactions=total_txs,
        pending_transactions=pending_txs,
        identified_transactions=identified_txs,
        unidentified_transactions=unidentified_txs,
        known_businesses=known_businesses,
    )


class BusinessIdentificationJobManager:
    def __init__(self, identify_fn: IdentifyFn | None = None) -> None:
        self._identify_fn = identify_fn
        self._state: JobState = "idle"
        self._progress = BusinessIdentificationProgress()
        self._error: str | None = None
        self._cancel_event: asyncio.Event | None = None
        self._task: asyncio.Task[None] | None = None

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self, session_factory: Callable[[], Session]) -> bool:
        if self.is_running:
            return False
        self._state = "running"
        self._progress = BusinessIdentificationProgress()
        self._error = None
        self._cancel_event = asyncio.Event()
        self._task = asyncio.create_task(self._run(session_factory))
        return True

    async def _run(self, session_factory: Callable[[], Session]) -> None:
        assert self._cancel_event is not None

        def on_progress(snapshot: BusinessIdentificationProgress) -> None:
            self._progress = snapshot

        try:
            self._progress = await run_business_identification(
                session_factory,
                identify_fn=self._identify_fn,
                on_progress=on_progress,
                cancel_event=self._cancel_event,
            )
            self._state = "cancelled" if self._cancel_event.is_set() else "completed"
        except Exception as exc:
            self._error = str(exc)
            self._state = "failed"

    def cancel(self) -> bool:
        if not self.is_running or self._cancel_event is None:
            return False
        self._cancel_event.set()
        return True

    def get_status(self, session: Session) -> BusinessIdentificationStatus:
        return BusinessIdentificationStatus(
            state=self._state,
            progress=self._progress.model_copy(deep=True),
            summary=get_business_summary(session),
            error=self._error,
        )

    def reset(self) -> None:
        self._state = "idle"
        self._progress = BusinessIdentificationProgress()
        self._error = None
        self._cancel_event = None
        self._task = None
