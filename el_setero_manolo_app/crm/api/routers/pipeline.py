"""Endpoints of the customer pipeline (companies and private customers by status)."""

from typing import Literal

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .... import schemas as s
from ...services import companies as svc
from ..deps import get_db

router = APIRouter(prefix="/pipeline", tags=["pipeline"])


@router.get("", response_model=list[s.PipelineCard])
def list_pipeline(kind: Literal["empresa", "particular"] | None = None, db: Session = Depends(get_db)):
    """Every company and private customer of the pipeline; `kind` keeps only one of them."""
    return svc.list_pipeline(db, kind)
