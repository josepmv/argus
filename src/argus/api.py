from typing import TypeVar

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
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
from argus.db import get_session
from argus.models import (
    AskRequest,
    AskResponse,
    Project,
    ProjectCreate,
    ProjectRead,
    ProjectUpdate,
    Tag,
    TagCreate,
    TagRead,
    TagUpdate,
)

router = APIRouter(prefix="/api", tags=["api"])

NamedModel = TypeVar("NamedModel", Project, Tag)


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
    session.delete(tag)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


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
