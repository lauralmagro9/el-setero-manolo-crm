"""Endpoints of delivery notes ("hojas de entrega")."""

import uuid

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from .... import schemas as s
from ...services import delivery_notes as svc
from ...services import invoices as invoices_svc
from ...services.invoice_pdf import delivery_note_filename, render_delivery_note_pdf
from ..auth import AuthUser, current_user
from ..deps import PageParams, get_db

router = APIRouter(prefix="/delivery-notes", tags=["delivery-notes"])


@router.get("", response_model=s.Page[s.DeliveryNoteOut])
def list_delivery_notes(
    company_id: uuid.UUID | None = None,
    pending: bool | None = None,
    paging: PageParams = Depends(),
    db: Session = Depends(get_db),
):
    """List delivery notes, newest first; `pending=true` only those not invoiced yet."""
    items, total = svc.list_delivery_notes(
        db, company_id=company_id, pending=pending, page=paging.page, page_size=paging.page_size,
    )
    return s.Page(items=[svc.to_out(n) for n in items], total=total, page=paging.page, page_size=paging.page_size)


@router.post("", response_model=s.DeliveryNoteOut, status_code=status.HTTP_201_CREATED)
def create_delivery_note(
    data: s.DeliveryNoteCreate, db: Session = Depends(get_db), user: AuthUser = Depends(current_user)
):
    """Save a delivery note (no number, no VAT)."""
    return svc.to_out(svc.create_delivery_note(db, data, created_by=user.email))


@router.post("/invoice", response_model=s.InvoiceOut, status_code=status.HTTP_201_CREATED)
def invoice_delivery_notes(
    data: s.DeliveryNotesInvoiceIn, db: Session = Depends(get_db), user: AuthUser = Depends(current_user)
):
    """Issue one invoice for pending delivery notes of the same company and email it."""
    invoice = svc.invoice_delivery_notes(db, data, created_by=user.email)
    return invoices_svc.to_out(invoices_svc.send_invoice(db, invoice.id))


@router.get("/{note_id}", response_model=s.DeliveryNoteOut)
def get_delivery_note(note_id: uuid.UUID, db: Session = Depends(get_db)):
    """Return one delivery note."""
    return svc.to_out(svc.get_delivery_note(db, note_id))


@router.get("/{note_id}/pdf")
def download_pdf(note_id: uuid.UUID, db: Session = Depends(get_db)):
    """Download the PDF of a delivery note."""
    note = svc.get_delivery_note(db, note_id)
    return Response(
        render_delivery_note_pdf(note), media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{delivery_note_filename(note)}"'},
    )


@router.put("/{note_id}/order", response_model=s.DeliveryNoteOut)
def link_order(note_id: uuid.UUID, data: s.DeliveryNoteOrderIn, db: Session = Depends(get_db)):
    """Link a pending delivery note made without an order to the order it delivers."""
    return svc.to_out(svc.link_order(db, note_id, data.order_id))


@router.delete("/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_delivery_note(note_id: uuid.UUID, db: Session = Depends(get_db)):
    """Delete a pending delivery note (an invoiced one cannot be deleted: 409)."""
    svc.delete_delivery_note(db, note_id)
