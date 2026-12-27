"""Endpoints of tasks (the "Pendientes" of the home panel and of each company)."""

import uuid
from datetime import date

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from .... import enums as e
from .... import schemas as s
from ...services import tasks as svc
from ..deps import PageParams, get_db

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.get("", response_model=s.Page[s.TaskOut])
def list_tasks(
    status: e.TaskStatus | None = e.TaskStatus.PENDING,
    company_id: uuid.UUID | None = None,
    order_id: uuid.UUID | None = None,
    due_until: date | None = None,
    paging: PageParams = Depends(),
    db: Session = Depends(get_db),
):
    """List tasks (pending ones by default): dated first, by due date; `due_until` hides later ones."""
    items, total = svc.list_tasks(db, status=status, company_id=company_id, order_id=order_id, due_until=due_until,
                                  page=paging.page, page_size=paging.page_size)
    return s.Page(items=items, total=total, page=paging.page, page_size=paging.page_size)


@router.post("", response_model=s.TaskOut, status_code=status.HTTP_201_CREATED)
def create_task(data: s.TaskIn, db: Session = Depends(get_db)):
    """Create a task by hand (tied to a customer, an order or an invoice)."""
    return svc.create_task(db, **data.model_dump())


@router.patch("/{task_id}", response_model=s.TaskOut)
def update_task(task_id: uuid.UUID, data: s.TaskUpdate, db: Session = Depends(get_db)):
    """Edit the title, the description or the due date of a task."""
    return svc.update_task(db, task_id, data)


@router.post("/{task_id}/done", response_model=s.TaskOut)
def complete_task(task_id: uuid.UUID, db: Session = Depends(get_db)):
    """Mark a task as done."""
    return svc.complete_task(db, task_id)


@router.post("/{task_id}/dismiss", response_model=s.TaskOut)
def dismiss_task(task_id: uuid.UUID, db: Session = Depends(get_db)):
    """Ignore a task."""
    return svc.dismiss_task(db, task_id)


@router.post("/{task_id}/reopen", response_model=s.TaskOut)
def reopen_task(task_id: uuid.UUID, db: Session = Depends(get_db)):
    """Put a closed task back to pending."""
    return svc.reopen_task(db, task_id)
