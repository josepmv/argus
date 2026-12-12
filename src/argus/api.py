from collections.abc import Callable
from typing import TypeVar

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy import delete, func, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from sqlmodel import Session, select

from argus.ai import ask_llm
from argus.classification import (
    BusinessIdentificationResult,
    ClassificationResult,
    ClassifyRequest,
    IdentifyBusinessRequest,
    classify_transaction,
    identify_business,
)
from argus.classification.business_service import (
    BusinessIdentificationJobManager,
    BusinessIdentificationStatus,
)
from argus.db import get_session, get_session_factory
from argus.importers import IMPORTERS, get_importer
from argus.importers.base import ImportFileError
from argus.models import (
    Account,
    AccountCreate,
    AccountRead,
    AccountUpdate,
    AskRequest,
    AskResponse,
    Business,
    BusinessCreate,
    BusinessRead,
    BusinessUpdate,
    ImporterInfo,
    ImportResult,
    Project,
    ProjectCreate,
    ProjectRead,
    ProjectUpdate,
    Tag,
    TagCreate,
    TagRead,
    TagUpdate,
    Transaction,
    TransactionRead,
    TransactionTag,
    TransactionUpdate,
)

router = APIRouter(prefix="/api", tags=["api"])

_business_job_manager = BusinessIdentificationJobManager()


def get_business_job_manager() -> BusinessIdentificationJobManager:
    return _business_job_manager

NamedModel = TypeVar("NamedModel", Project, Tag, Account)


def _normalize_name(raw_name: str | None, label: str) -> str:
    if raw_name is None:
        raise HTTPException(status_code=400, detail=f"{label} name cannot be empty")
    name = raw_name.strip()
    if not name:
        raise HTTPException(status_code=400, detail=f"{label} name cannot be empty")
    return name


def _normalize_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _ensure_unique_name(
    session: Session,
    model: type[NamedModel],
    name: str,
    label: str,
    exclude_id: int | None = None,
) -> None:
    statement = select(model).where(func.lower(model.name) == name.lower())
    if exclude_id is not None:
        statement = statement.where(model.id != exclude_id)
    if session.exec(statement).first() is not None:
        raise HTTPException(status_code=409, detail=f"{label} '{name}' already exists")


def _commit_or_409(session: Session, name: str, label: str) -> None:
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail=f"{label} '{name}' already exists") from exc


def _get_or_404(session: Session, model: type[NamedModel], item_id: int, label: str) -> NamedModel:
    item = session.get(model, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail=f"{label} not found")
    return item


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "app": "argus"}


# --- Projects ---


@router.get("/projects", response_model=list[ProjectRead])
def list_projects(session: Session = Depends(get_session)) -> list[Project]:
    return list(session.exec(select(Project).order_by(func.lower(Project.name), Project.id)).all())


@router.post("/projects", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectCreate, session: Session = Depends(get_session)) -> Project:
    name = _normalize_name(payload.name, "Project")
    _ensure_unique_name(session, Project, name, "Project")
    project = Project(
        name=name,
        description=_normalize_optional_text(payload.description),
        assign_rules=_normalize_optional_text(payload.assign_rules),
    )
    session.add(project)
    _commit_or_409(session, name, "Project")
    session.refresh(project)
    return project


@router.get("/projects/{project_id}", response_model=ProjectRead)
def get_project(project_id: int, session: Session = Depends(get_session)) -> Project:
    return _get_or_404(session, Project, project_id, "Project")


@router.patch("/projects/{project_id}", response_model=ProjectRead)
def update_project(
    project_id: int,
    payload: ProjectUpdate,
    session: Session = Depends(get_session),
) -> Project:
    project = _get_or_404(session, Project, project_id, "Project")
    fields = payload.model_fields_set
    if "name" in fields:
        name = _normalize_name(payload.name, "Project")
        _ensure_unique_name(session, Project, name, "Project", exclude_id=project_id)
        project.name = name
    if "description" in fields:
        project.description = _normalize_optional_text(payload.description)
    if "assign_rules" in fields:
        project.assign_rules = _normalize_optional_text(payload.assign_rules)
    session.add(project)
    _commit_or_409(session, project.name, "Project")
    session.refresh(project)
    return project


@router.delete("/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: int, session: Session = Depends(get_session)) -> Response:
    project = _get_or_404(session, Project, project_id, "Project")
    session.exec(update(Transaction).where(Transaction.project_id == project_id).values(project_id=None))
    session.delete(project)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Tags ---


@router.get("/tags", response_model=list[TagRead])
def list_tags(session: Session = Depends(get_session)) -> list[Tag]:
    return list(session.exec(select(Tag).order_by(func.lower(Tag.name), Tag.id)).all())


@router.post("/tags", response_model=TagRead, status_code=status.HTTP_201_CREATED)
def create_tag(payload: TagCreate, session: Session = Depends(get_session)) -> Tag:
    name = _normalize_name(payload.name, "Tag")
    _ensure_unique_name(session, Tag, name, "Tag")
    tag = Tag(
        name=name,
        description=_normalize_optional_text(payload.description),
        assign_rules=_normalize_optional_text(payload.assign_rules),
    )
    session.add(tag)
    _commit_or_409(session, name, "Tag")
    session.refresh(tag)
    return tag


@router.get("/tags/{tag_id}", response_model=TagRead)
def get_tag(tag_id: int, session: Session = Depends(get_session)) -> Tag:
    return _get_or_404(session, Tag, tag_id, "Tag")


@router.patch("/tags/{tag_id}", response_model=TagRead)
def update_tag(
    tag_id: int,
    payload: TagUpdate,
    session: Session = Depends(get_session),
) -> Tag:
    tag = _get_or_404(session, Tag, tag_id, "Tag")
    fields = payload.model_fields_set
    if "name" in fields:
        name = _normalize_name(payload.name, "Tag")
        _ensure_unique_name(session, Tag, name, "Tag", exclude_id=tag_id)
        tag.name = name
    if "description" in fields:
        tag.description = _normalize_optional_text(payload.description)
    if "assign_rules" in fields:
        tag.assign_rules = _normalize_optional_text(payload.assign_rules)
    session.add(tag)
    _commit_or_409(session, tag.name, "Tag")
    session.refresh(tag)
    return tag


@router.delete("/tags/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_tag(tag_id: int, session: Session = Depends(get_session)) -> Response:
    tag = _get_or_404(session, Tag, tag_id, "Tag")
    session.exec(delete(TransactionTag).where(TransactionTag.tag_id == tag_id))
    session.delete(tag)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Accounts ---


def _apply_account_fields(account: Account, payload: AccountCreate, name: str) -> None:
    account.name = name
    account.bank = payload.bank.strip()
    account.kind = payload.kind.value
    account.currency = payload.currency


@router.get("/accounts", response_model=list[AccountRead])
def list_accounts(session: Session = Depends(get_session)) -> list[Account]:
    return list(session.exec(select(Account).order_by(func.lower(Account.name), Account.id)).all())


@router.post("/accounts", response_model=AccountRead, status_code=status.HTTP_201_CREATED)
def create_account(payload: AccountCreate, session: Session = Depends(get_session)) -> Account:
    name = _normalize_name(payload.name, "Account")
    _ensure_unique_name(session, Account, name, "Account")
    account = Account(name=name, bank=payload.bank.strip(), kind=payload.kind.value, currency=payload.currency)
    session.add(account)
    _commit_or_409(session, name, "Account")
    session.refresh(account)
    return account


@router.get("/accounts/{account_id}", response_model=AccountRead)
def get_account(account_id: int, session: Session = Depends(get_session)) -> Account:
    return _get_or_404(session, Account, account_id, "Account")


@router.patch("/accounts/{account_id}", response_model=AccountRead)
def update_account(
    account_id: int,
    payload: AccountUpdate,
    session: Session = Depends(get_session),
) -> Account:
    account = _get_or_404(session, Account, account_id, "Account")
    name = _normalize_name(payload.name, "Account")
    _ensure_unique_name(session, Account, name, "Account", exclude_id=account_id)
    _apply_account_fields(account, payload, name)
    session.add(account)
    _commit_or_409(session, name, "Account")
    session.refresh(account)
    return account


@router.delete("/accounts/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(account_id: int, session: Session = Depends(get_session)) -> Response:
    account = _get_or_404(session, Account, account_id, "Account")
    count = session.exec(
        select(func.count()).select_from(Transaction).where(Transaction.account_id == account_id)
    ).one()
    if count:
        raise HTTPException(status_code=409, detail=f"Account has {count} transactions")
    session.delete(account)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Imports ---


async def _classify_upload(session: Session, account_id: int, importer: str, file: UploadFile) -> ImportResult:
    """Parse an uploaded file and split its rows into new and duplicate transactions."""
    _get_or_404(session, Account, account_id, "Account")
    parser = get_importer(importer)
    if parser is None:
        raise HTTPException(status_code=404, detail="Importer not found")
    try:
        parsed = parser.parse(await file.read())
    except ImportFileError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    existing = session.exec(
        select(Transaction.purchased_at, Transaction.amount).where(Transaction.account_id == account_id)
    ).all()
    seen = {(purchased_at, amount) for purchased_at, amount in existing}
    new_rows: list[Transaction] = []
    duplicate_rows: list[Transaction] = []
    for row in parsed.transactions:
        row.account_id = account_id
        key = (row.purchased_at, row.amount)
        if key in seen:
            duplicate_rows.append(row)
        else:
            seen.add(key)
            new_rows.append(row)
    return ImportResult(
        imported=len(new_rows),
        duplicates=len(duplicate_rows),
        skipped=parsed.skipped,
        new_rows=new_rows,
        duplicate_rows=duplicate_rows,
    )


@router.get("/importers", response_model=list[ImporterInfo])
def list_importers() -> list[ImporterInfo]:
    return [ImporterInfo(name=imp.name, label=imp.label) for imp in IMPORTERS.values()]


@router.post("/imports/preview", response_model=ImportResult)
async def preview_import(
    account_id: int = Form(),
    importer: str = Form(),
    file: UploadFile = File(),
    session: Session = Depends(get_session),
) -> ImportResult:
    return await _classify_upload(session, account_id, importer, file)


@router.post("/imports", response_model=ImportResult)
async def run_import(
    account_id: int = Form(),
    importer: str = Form(),
    file: UploadFile = File(),
    session: Session = Depends(get_session),
) -> ImportResult:
    result = await _classify_upload(session, account_id, importer, file)
    session.add_all(result.new_rows)
    session.commit()
    for row in result.new_rows:
        session.refresh(row)
    return result


# --- Transactions ---


def _serialize_transaction(tx: Transaction) -> TransactionRead:
    sorted_tags = sorted(tx.tags, key=lambda tag: (tag.name.lower(), tag.id or 0))
    return TransactionRead(
        id=tx.id,  # type: ignore[arg-type]
        account_id=tx.account_id,
        business_id=tx.business_id,
        project_id=tx.project_id,
        purchased_at=tx.purchased_at,
        settled_at=tx.settled_at,
        description=tx.description,
        amount=tx.amount,
        fee=tx.fee,
        project=ProjectRead.model_validate(tx.project) if tx.project is not None else None,
        tags=[TagRead.model_validate(tag) for tag in sorted_tags],
    )


def _get_transaction_or_404(session: Session, transaction_id: int) -> Transaction:
    statement = (
        select(Transaction)
        .options(selectinload(Transaction.project), selectinload(Transaction.tags))
        .where(Transaction.id == transaction_id)
    )
    tx = session.exec(statement).first()
    if tx is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return tx


@router.get("/transactions", response_model=list[TransactionRead])
def list_transactions(
    account_id: int | None = None,
    project_id: int | None = None,
    tag_id: int | None = None,
    session: Session = Depends(get_session),
) -> list[TransactionRead]:
    statement = select(Transaction).options(
        selectinload(Transaction.project),
        selectinload(Transaction.tags),
    )
    if account_id is not None:
        statement = statement.where(Transaction.account_id == account_id)
    if project_id is not None:
        statement = statement.where(Transaction.project_id == project_id)
    if tag_id is not None:
        statement = statement.join(
            TransactionTag, TransactionTag.transaction_id == Transaction.id
        ).where(TransactionTag.tag_id == tag_id)
    statement = statement.order_by(Transaction.purchased_at.desc(), Transaction.id.desc())
    return [_serialize_transaction(tx) for tx in session.exec(statement).all()]


@router.get("/transactions/{transaction_id}", response_model=TransactionRead)
def get_transaction(transaction_id: int, session: Session = Depends(get_session)) -> TransactionRead:
    return _serialize_transaction(_get_transaction_or_404(session, transaction_id))


@router.patch("/transactions/{transaction_id}", response_model=TransactionRead)
def update_transaction(
    transaction_id: int,
    payload: TransactionUpdate,
    session: Session = Depends(get_session),
) -> TransactionRead:
    tx = _get_transaction_or_404(session, transaction_id)
    fields = payload.model_fields_set
    if "project_id" in fields:
        if payload.project_id is not None:
            _get_or_404(session, Project, payload.project_id, "Project")
        tx.project_id = payload.project_id
    if "tag_ids" in fields:
        if payload.tag_ids is None:
            raise HTTPException(status_code=400, detail="tag_ids cannot be null")
        unique_ids = list(dict.fromkeys(payload.tag_ids))
        if unique_ids:
            found_tags = list(session.exec(select(Tag).where(Tag.id.in_(unique_ids))).all())
            found_ids = {tag.id for tag in found_tags}
            missing = [tid for tid in unique_ids if tid not in found_ids]
            if missing:
                raise HTTPException(status_code=404, detail=f"Tag not found: {missing[0]}")
            tx.tags = found_tags
        else:
            tx.tags = []
    session.add(tx)
    session.commit()
    return _serialize_transaction(_get_transaction_or_404(session, transaction_id))


# --- AI ---


@router.post("/ask", response_model=AskResponse)
async def ask(payload: AskRequest) -> AskResponse:
    prompt = payload.prompt.strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="Prompt cannot be empty")
    try:
        return await ask_llm(
            prompt=prompt,
            base_url=payload.base_url,
            api_key=payload.api_key,
            model_name=payload.model,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"LLM call failed: {exc}") from exc


# --- Classification ---


@router.post("/identify-business", response_model=BusinessIdentificationResult)
async def identify_business_endpoint(
    payload: IdentifyBusinessRequest,
) -> BusinessIdentificationResult:
    try:
        return await identify_business(
            merchant_name=payload.merchant_name,
            location=payload.location,
            coordinates=payload.coordinates,
            max_search_queries=payload.max_search_queries,
            base_url=payload.base_url,
            api_key=payload.api_key,
            model_name=payload.model,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Business identification failed: {exc}") from exc


@router.post("/classify", response_model=ClassificationResult)
async def classify_endpoint(
    payload: ClassifyRequest,
    session: Session = Depends(get_session),
) -> ClassificationResult:
    projects = (
        payload.projects
        if payload.projects is not None
        else [
            ProjectRead.model_validate(project)
            for project in session.exec(select(Project).order_by(func.lower(Project.name), Project.id)).all()
        ]
    )
    tags = (
        payload.tags
        if payload.tags is not None
        else [
            TagRead.model_validate(tag)
            for tag in session.exec(select(Tag).order_by(func.lower(Tag.name), Tag.id)).all()
        ]
    )
    try:
        return await classify_transaction(
            transaction=payload.transaction,
            projects=projects,
            tags=tags,
            business=payload.business,
            base_url=payload.base_url,
            api_key=payload.api_key,
            model_name=payload.model,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Transaction classification failed: {exc}") from exc


# --- Businesses & Admin ---


def _get_business_or_404(session: Session, business_id: int) -> Business:
    business = session.get(Business, business_id)
    if business is None:
        raise HTTPException(status_code=404, detail="Business not found")
    return business


def _ensure_unique_business_name(session: Session, name: str, exclude_id: int | None = None) -> None:
    statement = select(Business).where(Business.business_name == name)
    if exclude_id is not None:
        statement = statement.where(Business.id != exclude_id)
    if session.exec(statement).first() is not None:
        raise HTTPException(status_code=409, detail=f"Business '{name}' already exists")


@router.get("/businesses", response_model=list[BusinessRead])
def list_businesses(session: Session = Depends(get_session)) -> list[Business]:
    statement = select(Business).order_by(Business.unidentified.desc(), func.lower(Business.business_name), Business.id)
    return list(session.exec(statement).all())


@router.post("/businesses", response_model=BusinessRead, status_code=status.HTTP_201_CREATED)
def create_business(payload: BusinessCreate, session: Session = Depends(get_session)) -> Business:
    name = _normalize_name(payload.business_name, "Business")
    _ensure_unique_business_name(session, name)
    business = Business(
        business_name=name,
        location=_normalize_optional_text(payload.location),
        coordinates=_normalize_optional_text(payload.coordinates),
        web=_normalize_optional_text(payload.web),
        description=_normalize_optional_text(payload.description),
        unidentified=payload.unidentified,
    )
    session.add(business)
    _commit_or_409(session, name, "Business")
    session.refresh(business)
    return business


@router.get("/businesses/{business_id}", response_model=BusinessRead)
def get_business(business_id: int, session: Session = Depends(get_session)) -> Business:
    return _get_business_or_404(session, business_id)


@router.patch("/businesses/{business_id}", response_model=BusinessRead)
def update_business(
    business_id: int,
    payload: BusinessUpdate,
    session: Session = Depends(get_session),
) -> Business:
    business = _get_business_or_404(session, business_id)
    fields = payload.model_fields_set
    if "business_name" in fields:
        name = _normalize_name(payload.business_name, "Business")
        _ensure_unique_business_name(session, name, exclude_id=business_id)
        business.business_name = name
    if "location" in fields:
        business.location = _normalize_optional_text(payload.location)
    if "coordinates" in fields:
        business.coordinates = _normalize_optional_text(payload.coordinates)
    if "web" in fields:
        business.web = _normalize_optional_text(payload.web)
    if "description" in fields:
        business.description = _normalize_optional_text(payload.description)
    if "unidentified" in fields and payload.unidentified is not None:
        business.unidentified = payload.unidentified
    session.add(business)
    _commit_or_409(session, business.business_name, "Business")
    session.refresh(business)
    return business


@router.delete("/businesses/{business_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_business(business_id: int, session: Session = Depends(get_session)) -> Response:
    business = _get_business_or_404(session, business_id)
    tx_count = session.exec(
        select(func.count()).select_from(Transaction).where(Transaction.business_id == business_id)
    ).one()
    if tx_count:
        raise HTTPException(status_code=409, detail=f"Business has {tx_count} transactions")
    session.delete(business)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/admin/business-identification/status", response_model=BusinessIdentificationStatus)
def get_business_identification_status(
    session: Session = Depends(get_session),
    manager: BusinessIdentificationJobManager = Depends(get_business_job_manager),
) -> BusinessIdentificationStatus:
    return manager.get_status(session)


@router.post(
    "/admin/business-identification/start",
    response_model=BusinessIdentificationStatus,
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_business_identification(
    session: Session = Depends(get_session),
    session_factory: Callable[[], Session] = Depends(get_session_factory),
    manager: BusinessIdentificationJobManager = Depends(get_business_job_manager),
) -> BusinessIdentificationStatus:
    if not manager.start(session_factory):
        raise HTTPException(status_code=409, detail="Business identification job is already running")
    return manager.get_status(session)


@router.post("/admin/business-identification/cancel", response_model=BusinessIdentificationStatus)
async def cancel_business_identification(
    session: Session = Depends(get_session),
    manager: BusinessIdentificationJobManager = Depends(get_business_job_manager),
) -> BusinessIdentificationStatus:
    manager.cancel()
    return manager.get_status(session)
