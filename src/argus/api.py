from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import Session, col, select

from argus.ai import ask_llm
from argus.db import get_session
from argus.models import AskRequest, AskResponse, Note, NoteCreate

router = APIRouter(prefix="/api", tags=["api"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "app": "argus"}


@router.get("/notes", response_model=list[Note])
def list_notes(session: Session = Depends(get_session)) -> list[Note]:
    return list(session.exec(select(Note).order_by(col(Note.id).desc())).all())


@router.post("/notes", response_model=Note, status_code=status.HTTP_201_CREATED)
def create_note(payload: NoteCreate, session: Session = Depends(get_session)) -> Note:
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Note text cannot be empty")
    note = Note(text=text)
    session.add(note)
    session.commit()
    session.refresh(note)
    return note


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
