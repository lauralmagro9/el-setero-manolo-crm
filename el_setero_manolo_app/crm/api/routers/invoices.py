"""Endpoints of invoices."""

import uuid
from datetime import date

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from .... import enums as e
from .... import schemas as s
from ...services import invoices as svc
from ...services import payments as payments_svc
from ...services.invoice_pdf import render_invoice_pdf, render_traceability_pdf
from ..auth import AuthUser, current_user
from ..deps import PageParams, get_db

router = APIRouter(prefix="/invoices", tags=["invoices"])


@router.get("/config", response_model=s.InvoiceConfig)
def invoice_config():
    """Series that can be issued today and their VAT rates."""
    return svc.get_config()


@router.post("/preview", response_model=s.InvoiceTotals)
def preview(data: s.InvoicePreviewIn):
    """Compute amounts, VAT, REAGP compensation/withholding and total of some lines without saving."""
    return svc.preview_totals(data.lines, data.invoice_type, data.reagp, data.vat_rate)


@router.get("", response_model=s.Page[s.InvoiceOut])
def list_invoices(
    invoice_type: e.InvoiceType | None = None,
    email_status: e.EmailStatus | None = None,
    company_id: uuid.UUID | None = None,
    search: str | None = None,
    payment: e.PaymentFilter | None = None,
    issued_from: date | None = None,
    issued_to: date | None = None,
    convertible: bool = False,
    include_superseded: bool = False,
    paging: PageParams = Depends(),
    db: Session = Depends(get_db),
):
    """List final invoices (issued or voided), newest first; `convertible` only the traceability documents
    still without REAGP receipt; `include_superseded` also the ones another document replaced."""
    items, total = svc.list_invoices(
        db, invoice_type=invoice_type, email_status=email_status, company_id=company_id,
        search=search, payment=payment, issued_from=issued_from, issued_to=issued_to, convertible=convertible, include_superseded=include_superseded,
        page=paging.page, page_size=paging.page_size,
    )
    return s.Page(items=[svc.to_out(i) for i in items], total=total, page=paging.page, page_size=paging.page_size)


@router.post("", response_model=s.InvoiceOut, status_code=status.HTTP_201_CREATED)
def create_invoice(
    data: s.InvoiceCreate, db: Session = Depends(get_db), user: AuthUser = Depends(current_user)
):
    """Issue an invoice: save it, number it and email the PDF (the result is in `email_status`)."""
    invoice = svc.create_invoice(db, data, created_by=user.email)
    return svc.to_out(svc.send_invoice(db, invoice.id))


@router.get("/receivables", response_model=s.ReceivablesOut)
def receivables(company_id: uuid.UUID | None = None, db: Session = Depends(get_db)):
    """What is still to collect, grouped by days overdue and document by document (optionally of one company)."""
    return payments_svc.receivables(db, company_id=company_id)


@router.get("/fiscal-alerts", response_model=list[s.FiscalChangeAlert])
def fiscal_alerts(db: Session = Depends(get_db)):
    """Issued documents whose company changed its fiscal data since: one alert each, to rectify or dismiss."""
    return svc.fiscal_change_alerts(db)


@router.post("/{invoice_id}/fiscal-alert/dismiss", status_code=status.HTTP_204_NO_CONTENT)
def dismiss_fiscal_alert(invoice_id: uuid.UUID, db: Session = Depends(get_db)):
    """"No rectificar esta factura": hide its alert until the company's fiscal data change again."""
    svc.dismiss_fiscal_alert(db, invoice_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/convert", response_model=s.InvoiceOut, status_code=status.HTTP_201_CREATED)
def convert_to_reagp(
    data: s.InvoiceConvertIn, db: Session = Depends(get_db), user: AuthUser = Depends(current_user)
):
    """Cover a traceability document with a REAGP receipt and email it."""
    receipt = svc.convert_to_reagp(db, data, created_by=user.email)
    return svc.to_out(svc.send_invoice(db, receipt.id))


@router.post("/{invoice_id}/void", response_model=s.InvoiceOut)
def void_invoice(invoice_id: uuid.UUID, data: s.InvoiceVoidIn, db: Session = Depends(get_db)):
    """Void an issued document (it keeps its number but no longer counts)."""
    return svc.to_out(svc.void_invoice(db, invoice_id, data.reason))


@router.post("/{invoice_id}/rectify", response_model=s.InvoiceOut, status_code=status.HTTP_201_CREATED)
def rectify_invoice(
    invoice_id: uuid.UUID, data: s.InvoiceRectifyIn, db: Session = Depends(get_db),
    user: AuthUser = Depends(current_user),
):
    """Rectify an issued document (by substitution or by differences) and email it."""
    rectifying = svc.rectify_invoice(db, invoice_id, data, created_by=user.email)
    return svc.to_out(svc.send_invoice(db, rectifying.id))


@router.get("/{invoice_id}", response_model=s.InvoiceOut)
def get_invoice(invoice_id: uuid.UUID, db: Session = Depends(get_db)):
    """Return one invoice with the history of the earlier documents that led to it."""
    return svc.to_out(svc.get_invoice(db, invoice_id), with_history=True)


@router.put("/{invoice_id}/contact", response_model=s.InvoiceOut)
def set_contact(invoice_id: uuid.UUID, data: s.InvoiceContactIn, db: Session = Depends(get_db)):
    """Associate a receipt to an individual with a contact."""
    return svc.to_out(svc.set_contact(db, invoice_id, data.contact_id))


@router.put("/{invoice_id}/payment", response_model=s.InvoiceOut)
def set_payment(invoice_id: uuid.UUID, data: s.InvoicePaymentIn, db: Session = Depends(get_db)):
    """Mark an invoice as paid (everything outstanding, optionally how and when) or pending payment."""
    payments_svc.set_paid(db, svc.get_invoice(db, invoice_id).id, data.paid, data.method, data.paid_at)
    db.expire_all()
    return svc.to_out(svc.get_invoice(db, invoice_id))


@router.post("/{invoice_id}/payments", response_model=s.InvoiceOut, status_code=status.HTTP_201_CREATED)
def add_payment(invoice_id: uuid.UUID, data: s.PaymentIn, db: Session = Depends(get_db)):
    """Record a payment, possibly partial, of a document."""
    payments_svc.add_payment(db, svc.get_invoice(db, invoice_id).id, data)
    db.expire_all()
    return svc.to_out(svc.get_invoice(db, invoice_id))


@router.patch("/{invoice_id}/payments/{payment_id}", response_model=s.InvoiceOut)
def set_payment_method(
    invoice_id: uuid.UUID, payment_id: uuid.UUID, data: s.PaymentMethodIn, db: Session = Depends(get_db)
):
    """Correct how a payment was made."""
    payments_svc.set_payment_method(db, invoice_id, payment_id, data.method)
    db.expire_all()
    return svc.to_out(svc.get_invoice(db, invoice_id))


@router.delete("/{invoice_id}/payments/{payment_id}", response_model=s.InvoiceOut)
def delete_payment(invoice_id: uuid.UUID, payment_id: uuid.UUID, db: Session = Depends(get_db)):
    """Remove a payment recorded by mistake."""
    payments_svc.delete_payment(db, invoice_id, payment_id)
    db.expire_all()
    return svc.to_out(svc.get_invoice(db, invoice_id))


@router.put("/{invoice_id}/email-status", response_model=s.InvoiceOut)
def set_email_status(invoice_id: uuid.UUID, data: s.InvoiceEmailStatusIn, db: Session = Depends(get_db)):
    """Mark an invoice as sent or pending without emailing it."""
    return svc.to_out(svc.set_email_status(db, invoice_id, data.sent))


@router.post("/{invoice_id}/send", response_model=s.InvoiceOut)
def send_invoice(invoice_id: uuid.UUID, db: Session = Depends(get_db)):
    """Email the invoice again (after a failure, or when it was pending)."""
    return svc.to_out(svc.send_invoice(db, invoice_id))


@router.get("/{invoice_id}/pdf")
def download_pdf(invoice_id: uuid.UUID, db: Session = Depends(get_db)):
    """Download the PDF of an invoice."""
    invoice = svc.get_invoice(db, invoice_id)
    return Response(
        render_invoice_pdf(invoice), media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{invoice.invoice_number}.pdf"'},
    )


@router.get("/{invoice_id}/traceability")
def download_traceability(invoice_id: uuid.UUID, db: Session = Depends(get_db)):
    """Download the traceability document of a REAGP receipt (VDA to a company)."""
    invoice = svc.get_traceability(db, invoice_id)
    return Response(
        render_traceability_pdf(invoice), media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{svc.traceability_filename(invoice)}"'},
    )


@router.delete("/{invoice_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_invoice(invoice_id: uuid.UUID, db: Session = Depends(get_db)):
    """Delete a draft with its lines, payments and order (soft delete). Issued documents are voided instead (409)."""
    svc.delete_invoice(db, invoice_id)
