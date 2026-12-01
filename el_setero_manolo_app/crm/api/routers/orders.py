"""Endpoints of customer orders."""

import uuid

from fastapi import APIRouter, Depends, status as http_status
from sqlalchemy.orm import Session

from .... import enums as e
from .... import schemas as s
from ...services import orders as svc
from ..deps import PageParams, get_db

router = APIRouter(prefix="/orders", tags=["orders"])


@router.get("", response_model=s.Page[s.OrderOut])
def list_orders(
    status: e.OrderStatus | None = None,
    company_id: uuid.UUID | None = None,
    contact_id: uuid.UUID | None = None,
    created_by_agent: bool | None = None,
    paging: PageParams = Depends(),
    db: Session = Depends(get_db),
):
    """List orders, newest first."""
    items, total = svc.list_orders(
        db, status=status, company_id=company_id, contact_id=contact_id, created_by_agent=created_by_agent,
        page=paging.page, page_size=paging.page_size,
    )
    return s.Page(items=svc.to_out(db, items), total=total, page=paging.page, page_size=paging.page_size)


@router.post("", response_model=s.OrderOut, status_code=http_status.HTTP_201_CREATED)
def create_order(data: s.OrderCreate, db: Session = Depends(get_db)):
    """Take a new order by hand."""
    order = svc.create_order(
        db, company_id=data.company_id, contact_id=data.contact_id, delivery_date=data.requested_delivery_date,
        notes=data.notes, items=[item.model_dump(exclude={"id"}) for item in data.items],
    )
    return svc.to_out(db, [order])[0]


@router.get("/{order_id}", response_model=s.OrderOut)
def get_order(order_id: uuid.UUID, db: Session = Depends(get_db)):
    """Return one order."""
    return svc.to_out(db, [svc.get_order(db, order_id)])[0]


@router.patch("/{order_id}", response_model=s.OrderOut)
def update_order(order_id: uuid.UUID, data: s.OrderUpdate, db: Session = Depends(get_db)):
    """Edit an order: customer and contact, delivery date, status or notes."""
    return svc.to_out(db, [svc.update_order(db, order_id, data)])[0]
