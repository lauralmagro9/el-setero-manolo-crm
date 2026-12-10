"""Endpoints of the "Lo que hay que saber" block of each company."""

import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from .... import schemas as s
from ...services import company_facts as svc
from ..deps import get_db

router = APIRouter(tags=["company-facts"])


@router.get("/companies/{company_id}/facts", response_model=s.CompanyFactsOut)
def list_facts(company_id: uuid.UUID, include_archived: bool = False, db: Session = Depends(get_db)):
    """Return the facts of a company (active ones unless include_archived) and the topics in use."""
    return s.CompanyFactsOut(facts=svc.list_facts(db, company_id, include_archived), known_topics=svc.known_topics(db))


@router.post("/companies/{company_id}/facts", response_model=s.CompanyFactOut, status_code=status.HTTP_201_CREATED)
def add_fact(company_id: uuid.UUID, data: s.CompanyFactIn, db: Session = Depends(get_db)):
    """Add a fact by hand."""
    return svc.add_fact(db, company_id, data.topic, data.text)


@router.post("/companies/{company_id}/facts/seen", status_code=status.HTTP_204_NO_CONTENT)
def mark_seen(company_id: uuid.UUID, db: Session = Depends(get_db)):
    """Mark the new facts of a company as seen."""
    svc.mark_seen(db, company_id)


@router.patch("/facts/{fact_id}", response_model=s.CompanyFactOut)
def edit_fact(fact_id: uuid.UUID, data: s.CompanyFactUpdate, db: Session = Depends(get_db)):
    """Change the text or topic of a fact."""
    return svc.edit_fact(db, fact_id, text=data.text, topic=data.topic)


@router.post("/facts/{fact_id}/archive", response_model=s.CompanyFactOut)
def archive_fact(fact_id: uuid.UUID, db: Session = Depends(get_db)):
    """Archive a fact that is no longer true."""
    return svc.archive_fact(db, fact_id)
