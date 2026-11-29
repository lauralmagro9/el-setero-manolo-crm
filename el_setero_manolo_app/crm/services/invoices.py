"""Business logic for manually issued invoices: numbering, saving, PDF and email."""

import logging
import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from ... import enums as e
from ... import models as m
from ... import schemas as s
from ...audit import current_actor
from ...config import settings
from ...utils import InvoiceAmounts, calculate_invoice_amounts, format_money, paginate, series_letters, stored_invoice_amounts
from .companies import get_company
from .errors import ConfigurationError, ConflictError, EmailError, InvalidReferenceError, NotFoundError
from .invoice_pdf import render_invoice_pdf, render_traceability_pdf
from .mailer import send_email

logger = logging.getLogger(__name__)


def vat_rate(invoice_type: e.InvoiceType | None = None) -> Decimal:
    """Return the VAT rate of a series (invoicing.vat_rates), falling back to invoicing.vat_rate."""
    rates = settings.invoicing.as_dict().get("vat_rates", {})
    if invoice_type is not None and invoice_type.value in rates:
        return Decimal(str(rates[invoice_type.value]))
    return Decimal(str(settings.invoicing.vat_rate))


def reagp_rates(invoice_type: e.InvoiceType | None, reagp_receipt: bool) -> tuple[Decimal, Decimal]:
    """Return (compensation, withholding) rates: the REAGP ones for a REAGP receipt, else zero."""
    if invoice_type == e.InvoiceType.VDA and reagp_receipt:
        reagp = settings.invoicing.reagp
        return Decimal(str(reagp.compensation_rate)), Decimal(str(reagp.withholding_rate))
    return Decimal("0"), Decimal("0")


def get_config() -> s.InvoiceConfig:
    """Return what the invoice form needs: the series that can be issued, their VAT and the REAGP rates."""
    compensation, withholding = reagp_rates(e.InvoiceType.VDA, True)
    return s.InvoiceConfig(
        enabled_types=[t for t in e.InvoiceType if t.value in settings.invoicing.enabled_types],
        vat_rate=vat_rate(),
        vat_rates={t: vat_rate(t) for t in e.InvoiceType},
        compensation_rate=compensation,
        withholding_rate=withholding,
        weight_unit=settings.invoicing.reagp.weight_unit,
        email_enabled=settings.email.enabled,
    )


def _totals_out(amounts: InvoiceAmounts, vat: Decimal, compensation: Decimal, withholding: Decimal) -> s.InvoiceTotals:
    """Build the API totals from the computed amounts and the rates used."""
    return s.InvoiceTotals(
        line_amounts=amounts.line_amounts, taxable_base=amounts.taxable_base, vat_rate=vat,
        vat_amount=amounts.vat_amount, compensation_rate=compensation,
        compensation_amount=amounts.compensation_amount, withholding_rate=withholding,
        withholding_amount=amounts.withholding_amount, total=amounts.total,
    )


def preview_totals(
    lines: list[s.PreviewLineIn],
    invoice_type: e.InvoiceType | None = None,
    reagp: bool = False,
) -> s.InvoiceTotals:
    """Compute the amounts of some lines of a series without saving anything."""
    rate = vat_rate(invoice_type)
    compensation, withholding = reagp_rates(invoice_type, reagp)
    amounts = calculate_invoice_amounts([(l.quantity, l.unit_price) for l in lines], rate, compensation, withholding)
    return _totals_out(amounts, rate, compensation, withholding)


def to_out(invoice: m.Invoice) -> s.InvoiceOut:
    """Build the API representation of an invoice, totals included."""
    out = s.InvoiceOut.model_validate(invoice)
    rate = Decimal(str(invoice.items[0].tax_rate)) if invoice.items else vat_rate()
    out.totals = _totals_out(
        stored_invoice_amounts(invoice, rate), rate,
        Decimal(invoice.compensation_rate or 0), Decimal(invoice.withholding_rate or 0),
    )
    return out


def _check_issuer(reagp: bool) -> None:
    """Refuse to issue invoices while the seller's data is not configured."""
    if not settings.issuer.name or not settings.issuer.tax_id:
        raise ConfigurationError("Faltan los datos del emisor (ISSUER_NAME e ISSUER_TAX_ID en .env)")
    if reagp and not settings.issuer.home_address:
        raise ConfigurationError("Falta la dirección del emisor (ISSUER_HOME_ADDRESS en .env)")


def _company_series_key(session: Session, company: m.Company) -> str:
    """Return the key of the company's own REAGP series, assigning it the first time.

    An advisory lock held until the transaction ends keeps two companies from getting the same number.
    """
    if company.receipt_series is None:
        session.execute(text("SELECT pg_advisory_xact_lock(hashtext('company.receipt_series'))"))
        # Plain SQL on purpose: deleted companies keep their number, it is never reused
        company.receipt_series = session.execute(
            text("SELECT COALESCE(MAX(receipt_series), 0) + 1 FROM company")
        ).scalar_one()
        session.flush()
    return series_letters(company.receipt_series, settings.invoicing.reagp.company_letters)


def _next_number(
    session: Session, invoice_type: e.InvoiceType, year: int, series_key: str = ""
) -> tuple[int, str]:
    """Reserve the next sequence number of a series/year; return (sequence, formatted number).

    With `series_key` (a company's REAGP series) the numbering is independent of the general one,
    never restarts (one counter for all years) and follows [invoicing.reagp] number_format.

    The counter row is locked until the surrounding transaction ends, so concurrent invoices
    never get the same number and a rolled-back invoice does not leave a gap.
    """
    sequence = session.execute(
        text(
            "INSERT INTO invoice_counter (invoice_type, series_key, fiscal_year, last_number, created_at, modified_at, created_by) "
            "VALUES (:t, :k, :y, 1, :now, :now, :actor) ON CONFLICT (invoice_type, series_key, fiscal_year) "
            "DO UPDATE SET last_number = invoice_counter.last_number + 1, modified_at = :now "
            "RETURNING last_number"
        ),
        {"t": invoice_type.value, "k": series_key, "y": 0 if series_key else year, "now": datetime.now(), "actor": current_actor()},
    ).scalar_one()
    if series_key:
        number_format = settings.invoicing.reagp.number_format
    else:
        formats = settings.invoicing.as_dict().get("number_formats", {})
        number_format = formats.get(invoice_type.value, settings.invoicing.number_format)
    return sequence, number_format.format(
        key=series_key, year=year, prefix=settings.invoicing.series.as_dict()[invoice_type.value],
        sequence=f"{sequence:0{settings.invoicing.sequence_digits}d}",
    )


def _resolve_company(session: Session, data: s.InvoiceCreate) -> m.Company | None:
    """Return the company to invoice: the chosen one, a new one from `new_company`, or none (individual)."""
    if data.buyer_type == e.BuyerType.INDIVIDUAL:
        return None
    if data.company_id:
        company = get_company(session, data.company_id)
        missing = [
            label for label, value in (
                ("nombre fiscal", company.billing_name), ("dirección fiscal", company.billing_address),
                ("NIF/CIF fiscal", company.tax_id),
            ) if not value
        ]
        if missing:
            raise InvalidReferenceError(
                f"Faltan los datos de facturación de la empresa: {', '.join(missing)}"
            )
        return company

    new = data.new_company
    if new.tax_id and session.scalar(select(m.Company.id).where(m.Company.tax_id == new.tax_id)):
        raise ConflictError("Ya existe una empresa con ese NIF/CIF: selecciónala en el buscador")
    company = m.Company(**new.model_dump(mode="json"))
    session.add(company)
    session.flush()
    return company


def create_invoice(session: Session, data: s.InvoiceCreate, created_by: str | None) -> m.Invoice:
    """Validate, number and save an invoice with its lines (one transaction).

    The company's billing data is copied into the invoice so later edits to the company do not
    alter it. Emailing is a separate step (`send_invoice`) so a mail failure never loses the invoice.
    """
    if data.invoice_type.value not in settings.invoicing.enabled_types:
        raise InvalidReferenceError(f"El tipo de factura {data.invoice_type.value} no está disponible todavía")
    _check_issuer(data.reagp)
    products = {}
    for line in data.lines:
        product = session.get(m.Product, line.product_id)
        if product is None:
            raise InvalidReferenceError("Producto no encontrado")
        products[line.product_id] = product
    try:
        company = _resolve_company(session, data)
        today = date.today()
        issue_date = data.issue_date or today
        reagp = data.reagp
        series_key = _company_series_key(session, company) if reagp else ""
        sequence, number = _next_number(session, data.invoice_type, issue_date.year, series_key)
        # The traceability document takes the next number of the general series (shared with individual receipts)
        traceability_number = _next_number(session, data.invoice_type, issue_date.year)[1] if reagp and data.traceability else None
        compensation, withholding = reagp_rates(data.invoice_type, reagp)
        invoice = m.Invoice(
            company_id=company.id if company else None, invoice_type=data.invoice_type, invoice_number=number,
            fiscal_year=issue_date.year, sequence_number=sequence, issue_date=issue_date,
            operation_date=data.operation_date or today, status=e.InvoiceStatus.ISSUED,
            customer_name=company.billing_name if company else None,
            customer_tax_id=company.tax_id if company else None,
            customer_address=company.billing_address if company else None, buyer_type=data.buyer_type,
            compensation_rate=compensation, withholding_rate=withholding, notes=data.notes,
            series_key=series_key, traceability_number=traceability_number,
            email_status=e.EmailStatus.PENDING, created_by=created_by,
            created_at=datetime.now().replace(microsecond=0),
        )
        invoice.items = [
            m.InvoiceItem(
                position=index, product_id=line.product_id, product_name=products[line.product_id].name,
                species=products[line.product_id].species,
                description=line.description, quantity=line.quantity, unit=line.unit,
                unit_price=line.unit_price, tax_rate=vat_rate(data.invoice_type),
            )
            for index, line in enumerate(data.lines)
        ]
        session.add(invoice)
        session.commit()
    except Exception:
        session.rollback()
        raise
    logger.info("Invoice %s issued for company %s (by %s)", invoice.invoice_number, invoice.company_id, created_by)
    return get_invoice(session, invoice.id)


def get_invoice(session: Session, invoice_id: uuid.UUID) -> m.Invoice:
    """Return an invoice with its lines or raise NotFoundError."""
    invoice = session.get(m.Invoice, invoice_id)
    if invoice is None:
        raise NotFoundError("Factura no encontrada")
    return invoice


def list_invoices(
    session: Session,
    *,
    invoice_type: e.InvoiceType | None = None,
    email_status: e.EmailStatus | None = None,
    company_id: uuid.UUID | None = None,
    search: str | None = None,
    page: int = 1,
    page_size: int = 25,
):
    """Return (invoices, total), newest first."""
    query = select(m.Invoice).order_by(m.Invoice.issue_date.desc(), m.Invoice.created_at.desc(), m.Invoice.id)
    if invoice_type:
        query = query.where(m.Invoice.invoice_type == invoice_type)
    if email_status:
        query = query.where(m.Invoice.email_status == email_status)
    if company_id:
        query = query.where(m.Invoice.company_id == company_id)
    if search:
        like = f"%{search.strip()}%"
        query = query.where(or_(m.Invoice.invoice_number.ilike(like), m.Invoice.traceability_number.ilike(like), m.Invoice.customer_name.ilike(like)))
    return paginate(session, query, page, page_size)


def invoice_attachments(invoice: m.Invoice) -> list[tuple[str, bytes, str]]:
    """PDFs emailed with an invoice: the document itself and its traceability when it has one."""
    files = [(f"{invoice.invoice_number}.pdf", render_invoice_pdf(invoice), "application/pdf")]
    if invoice.traceability_number:
        files.append((traceability_filename(invoice), render_traceability_pdf(invoice), "application/pdf"))
    return files


def traceability_filename(invoice: m.Invoice) -> str:
    """File name of the traceability document of a receipt."""
    return f"Trazabilidad-{invoice.traceability_number}.pdf"


def get_traceability(session: Session, invoice_id: uuid.UUID) -> m.Invoice:
    """Return a receipt that has a traceability document or raise NotFoundError."""
    invoice = get_invoice(session, invoice_id)
    if not invoice.traceability_number:
        raise NotFoundError("Este recibo no tiene documento de trazabilidad")
    return invoice


def send_invoice(session: Session, invoice_id: uuid.UUID) -> m.Invoice:
    """Email the PDF to the configured address and record the outcome (sent / failed).

    With email.enabled = false nothing is sent and the status stays "pending".
    """
    invoice = get_invoice(session, invoice_id)
    if invoice.email_status == e.EmailStatus.SENT:
        raise ConflictError("La factura ya se envió")
    cfg = settings.email
    if not cfg.enabled:
        logger.info("Email disabled: invoice %s stays pending", invoice.invoice_number)
        return invoice
    try:
        if not cfg.invoice_recipient:
            raise EmailError("Falta la dirección de destino (EMAIL_INVOICE_RECIPIENT)")
        total = to_out(invoice).totals.total
        send_email(
            recipient=cfg.invoice_recipient,
            subject=cfg.invoice_subject.format(number=invoice.invoice_number),
            body=cfg.invoice_body.format(
                number=invoice.invoice_number, customer=invoice.customer_name or e.BuyerType.INDIVIDUAL.value, total=format_money(total)
            ),
            attachments=invoice_attachments(invoice),
        )
    except EmailError as exc:
        invoice.email_status = e.EmailStatus.FAILED
        invoice.email_error = str(exc)[:1000]
        logger.warning("Invoice %s could not be emailed: %s", invoice.invoice_number, exc)
    else:
        invoice.email_status = e.EmailStatus.SENT
        invoice.email_sent_at = datetime.now().replace(microsecond=0)
        invoice.email_recipient = cfg.invoice_recipient
        invoice.email_error = None
        logger.info("Invoice %s emailed to %s", invoice.invoice_number, cfg.invoice_recipient)
    session.commit()
    return invoice
