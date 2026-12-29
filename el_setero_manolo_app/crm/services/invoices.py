"""Business logic for manually issued invoices: numbering, saving, PDF and email."""

import hashlib
import logging
import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session, object_session, selectinload

from ... import enums as e
from ... import models as m
from ... import schemas as s
from ...audit import current_actor
from ...config import settings
from ...utils import (
    CENT, PRICE_STEP, InvoiceAmounts, base_prices_for_total, calculate_invoice_amounts, final_amount, format_money,
    matches_search, paginate, series_letters, series_settings, stored_invoice_amounts, total_factor,
)
from . import deletion
from . import payments as payments_svc
from . import tasks as tasks_svc
from .companies import get_company, get_contact
from .errors import ConfigurationError, ConflictError, EmailError, InvalidReferenceError, NotFoundError
from ..view_models import InvoiceBalance
from .invoice_lines import (
    chain_end, chain_root, copy_line as _copy_line, current_lines, differences_of, replaced_documents, same_item,
)
from .invoice_pdf import render_invoice_pdf, render_traceability_pdf
from .mailer import send_email

logger = logging.getLogger(__name__)

# Rounding allowed between an agreed price (VAT included) and the one of the invoice line
PRICE_TOLERANCE = Decimal("0.005")  # half a cent: base prices have 4 decimals


def vat_rate(invoice_type: e.InvoiceType | None = None) -> Decimal:
    """Return the VAT rate of a series (invoicing.vat_rates), falling back to invoicing.vat_rate."""
    rates = settings.invoicing.as_dict().get("vat_rates", {})
    if invoice_type is not None and invoice_type.value in rates:
        return Decimal(str(rates[invoice_type.value]))
    return Decimal(str(settings.invoicing.vat_rate))


def base_price_types() -> list[e.InvoiceType]:
    """Series whose orders are agreed without VAT ([invoicing] base_price_types)."""
    return [e.InvoiceType(value) for value in settings.invoicing.base_price_types]


def vat_options() -> list[Decimal]:
    """VAT rates an issued invoice can be corrected to ([invoicing.vat_correction])."""
    return [Decimal(str(rate)) for rate in settings.invoicing.vat_correction.rates]


def _corrected_vat(original: m.Invoice, wanted: Decimal | None) -> Decimal:
    """VAT rate of the rectification of `original`: its own unless another allowed one is `wanted`."""
    current = Decimal(original.items[0].tax_rate) if original.items else vat_rate(original.invoice_type)
    if wanted is None or wanted == current:
        return current
    if current == 0:
        raise InvalidReferenceError("Este documento no lleva IVA")
    if wanted not in vat_options():
        raise InvalidReferenceError("Tipo de IVA no válido")
    return wanted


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
        vat_options=vat_options(),
        base_price_types=base_price_types(),
        compensation_rate=compensation,
        withholding_rate=withholding,
        weight_unit=settings.invoicing.reagp.weight_unit,
        email_enabled=settings.email.enabled,
        delivery_note_types=delivery_note_types(),
    )


def delivery_note_types() -> list[e.InvoiceType]:
    """Series that can be issued and whose sales can go first on a delivery note ([invoicing.delivery_notes])."""
    types = settings.invoicing.delivery_notes.types
    return [t for t in e.InvoiceType if t.value in types and t.value in settings.invoicing.enabled_types]


def _totals_out(amounts: InvoiceAmounts, vat: Decimal, compensation: Decimal, withholding: Decimal) -> s.InvoiceTotals:
    """Build the API totals from the computed amounts and the rates used."""
    return s.InvoiceTotals(
        line_amounts=amounts.line_amounts, taxable_base=amounts.taxable_base, vat_rate=vat,
        vat_amount=amounts.vat_amount, compensation_rate=compensation,
        compensation_amount=amounts.compensation_amount, withholding_rate=withholding,
        withholding_amount=amounts.withholding_amount, total=amounts.total,
    )


def resolve_base_prices(
    lines: list[s.PreviewLineIn], vat: Decimal, compensation: Decimal, withholding: Decimal
) -> None:
    """Fill the base price of the lines given with their final price (what the customer pays per unit).

    Those lines together total exactly quantity x final price once VAT and the REAGP amounts are applied.
    """
    finals = [line for line in lines if line.final_unit_price is not None]
    if not finals:
        return
    prices = base_prices_for_total(
        [(line.quantity, line.final_unit_price) for line in finals], vat, compensation, withholding
    )
    for line, price in zip(finals, prices):
        line.unit_price = price


def preview_totals(
    lines: list[s.PreviewLineIn],
    invoice_type: e.InvoiceType | None = None,
    reagp: bool = False,
    vat: Decimal | None = None,
) -> s.InvoiceTotals:
    """Compute the amounts of some lines of a series (at its VAT unless `vat`) without saving anything."""
    rate = vat_rate(invoice_type) if vat is None else vat
    compensation, withholding = reagp_rates(invoice_type, reagp)
    resolve_base_prices(lines, rate, compensation, withholding)
    amounts = calculate_invoice_amounts([(l.quantity, l.unit_price) for l in lines], rate, compensation, withholding)
    return _totals_out(amounts, rate, compensation, withholding)


def _counting_first(invoices: list[m.Invoice]) -> m.Invoice | None:
    """The document that counts among `invoices`, else the latest one that is not voided."""
    alive = [i for i in invoices if i.status != e.InvoiceStatus.VOIDED]
    return next((i for i in alive if i.status not in e.NOT_COUNTED_STATUSES), alive[-1] if alive else None)


def _ref(invoice: m.Invoice | None) -> s.InvoiceRef | None:
    """Reference to a related document, or None."""
    return s.InvoiceRef.model_validate(invoice) if invoice is not None else None


def company_fiscal_data(company: m.Company) -> s.FiscalData:
    """Fiscal data of a company as it is today."""
    return s.FiscalData(name=company.billing_name, tax_id=company.tax_id, address=company.billing_address)


def fiscal_data_changed(invoice: m.Invoice) -> bool:
    """Whether an issued document to a company shows fiscal data the company no longer has."""
    if invoice.status != e.InvoiceStatus.ISSUED or invoice.company is None:
        return False
    today = company_fiscal_data(invoice.company)
    return (invoice.customer_name, invoice.customer_tax_id, invoice.customer_address) != (
        today.name, today.tax_id, today.address
    )


def _fiscal_key(company: m.Company) -> str:
    """Fingerprint of a company's fiscal data today: a dismissed alert comes back if they change again."""
    data = company_fiscal_data(company)
    return hashlib.sha256("".join(v or "" for v in (data.name, data.tax_id, data.address)).encode()).hexdigest()


def fiscal_change_alerts(session: Session) -> list[s.FiscalChangeAlert]:
    """One alert per issued document whose company's fiscal data changed since it was issued.

    Only the last document of a chain of rectifications by differences (the one to rectify) and only
    while "No rectificar" was not chosen for the data the company has now. Rectifying it by substitution
    leaves it "rectificada", so its alert goes away.
    """
    company = m.Company
    candidates = session.scalars(
        select(m.Invoice).join(company, company.id == m.Invoice.company_id)
        .where(
            m.Invoice.status == e.InvoiceStatus.ISSUED, m.Invoice.deleted_at.is_(None),
            or_(m.Invoice.customer_name.is_distinct_from(company.billing_name),
                m.Invoice.customer_tax_id.is_distinct_from(company.tax_id),
                m.Invoice.customer_address.is_distinct_from(company.billing_address)),
        )
        .order_by(m.Invoice.issue_date, m.Invoice.invoice_number)
    ).unique().all()
    return [
        s.FiscalChangeAlert(
            invoice=_ref(invoice), issue_date=invoice.issue_date, company_id=invoice.company_id,
            company_name=invoice.company.name,
            printed=s.FiscalData(name=invoice.customer_name, tax_id=invoice.customer_tax_id,
                                 address=invoice.customer_address),
            current=company_fiscal_data(invoice.company),
        )
        for invoice in candidates
        if fiscal_data_changed(invoice) and chain_end(invoice) is invoice
        and invoice.fiscal_alert_dismissed_key != _fiscal_key(invoice.company)
    ]


def dismiss_fiscal_alert(session: Session, invoice_id: uuid.UUID) -> None:
    """"No rectificar esta factura": hide its alert until the company's fiscal data change again."""
    invoice = get_invoice(session, invoice_id)
    if not fiscal_data_changed(invoice):
        raise ConflictError("Los datos fiscales de este documento coinciden con los de la empresa")
    invoice.fiscal_alert_dismissed_key = _fiscal_key(invoice.company)
    session.commit()
    logger.info("Fiscal change alert of %s dismissed", invoice.invoice_number)


def suggested_company(invoice: m.Invoice) -> m.Company | None:
    """Company a ticket to an individual is converted for: the one of its contact, else the one of its order."""
    if invoice.buyer_type != e.BuyerType.INDIVIDUAL or invoice.order is None:
        return None
    contact = invoice.order.contact
    if contact is not None and contact.company is not None:
        return contact.company
    return invoice.order.company


def to_out_list(session: Session, invoices: list[m.Invoice]) -> list[s.InvoiceOut]:
    """Build the API representation of several invoices, reading all their balances at once."""
    ids = {i.id for i in invoices} | {i.rectified_invoice_id for i in invoices if i.rectified_invoice_id}
    # `to_out` finds them in the session, which only remembers them while this list is alive
    balances = session.scalars(select(InvoiceBalance).where(InvoiceBalance.invoice_id.in_(ids))).all()
    result = [to_out(invoice) for invoice in invoices]
    del balances
    return result


def to_out(invoice: m.Invoice, with_history: bool = False) -> s.InvoiceOut:
    """Build the API representation of an invoice, totals included (and its history with `with_history`)."""
    out = s.InvoiceOut.model_validate(invoice)
    if invoice.order and invoice.order.contact:
        out.contact = s.ContactRef.model_validate(invoice.order.contact)
    balance = object_session(invoice).get(InvoiceBalance, invoice.id)
    if balance is not None:
        out.paid = balance.status == payments_svc.PAID_STATUS
        out.paid_amount, out.outstanding_amount = balance.paid_amount, balance.outstanding_amount
        out.balance_status = balance.status
        out.due_amount = balance.due_amount
    out.converted_into = _ref(_counting_first(invoice.receipts))
    # The substitution that replaced it: of its original, or of the chain of differences it belongs to
    out.rectified_by = _ref(_counting_first([
        r for r in chain_root(invoice).rectifications
        if r.rectification_type != e.RectificationType.DIFFERENCES and invoice in replaced_documents(r)
    ]))
    out.replaced_documents = [_ref(d) for d in replaced_documents(invoice)]
    out.differences = [_ref(d) for d in differences_of(invoice)]
    root = chain_root(invoice)
    if differences_of(root):
        out.current_items = [s.CurrentLineOut.model_validate(line) for line in current_lines(root)]
    if root is not invoice:
        out.collected_on = _ref(root)
        root_balance = object_session(invoice).get(InvoiceBalance, root.id)
        out.current_total = root_balance.due_amount if root_balance is not None else None
    else:
        out.current_total = out.due_amount
    end = chain_end(invoice)
    out.chain_end = _ref(end) if end is not invoice else None
    out.replaces = _ref(invoice.replaces)
    out.replaced_by = _ref(_counting_first(invoice.replacements))
    out.convertible = is_convertible(invoice)
    company = suggested_company(invoice)
    out.suggested_company = s.CompanyRef.model_validate(company) if company is not None else None
    if invoice.company is not None:
        out.current_fiscal_data = company_fiscal_data(invoice.company)
        out.fiscal_data_changed = fiscal_data_changed(invoice)
    if with_history:
        out.history = document_family(invoice)
    rate = Decimal(str(invoice.items[0].tax_rate)) if invoice.items else vat_rate()
    out.totals = _totals_out(
        stored_invoice_amounts(invoice, rate), rate,
        Decimal(invoice.compensation_rate or 0), Decimal(invoice.withholding_rate or 0),
    )
    return out


def check_issuer(reagp: bool, invoice_type: e.InvoiceType = e.InvoiceType.VDA) -> None:
    """Refuse to issue invoices while the seller's data is not configured.

    A series issued by another company ([invoicing.issuers]) needs that company's name and tax id.
    """
    own = series_settings(settings.invoicing, "issuers", invoice_type.value)
    if own is not None:
        if not own.name or not own.tax_id:
            raise ConfigurationError(f"Faltan los datos del emisor de la serie {invoice_type.value} ([invoicing.issuers])")
        return
    if not settings.issuer.name or not settings.issuer.tax_id:
        raise ConfigurationError("Faltan los datos del emisor (ISSUER_NAME e ISSUER_TAX_ID en .env)")
    if reagp and not settings.issuer.home_address:
        raise ConfigurationError("Falta la dirección del emisor (ISSUER_HOME_ADDRESS en .env)")


def _company_series_key(session: Session, company: m.Company) -> str:
    """Return the key of the company's own REAGP series, assigning it the first time.

    An advisory lock held until the transaction ends keeps two companies from getting the same number.
    """
    reagp = settings.invoicing.reagp
    if company.receipt_series is None:
        session.execute(text("SELECT pg_advisory_xact_lock(hashtext('company.receipt_series'))"))
        # Plain SQL on purpose: deleted companies keep their number, it is never reused
        number = session.execute(text("SELECT COALESCE(MAX(receipt_series), 0) + 1 FROM company")).scalar_one()
        # Letters starting with the reserved prefix (R, RR...) belong to the rectifying series of the customers
        while series_letters(number, reagp.company_letters).startswith(tuple(reagp.skip_letter_prefixes)):
            number += 1
        company.receipt_series = number
        session.flush()
    return series_letters(company.receipt_series, reagp.company_letters)


def _next_number(
    session: Session, invoice_type: e.InvoiceType, year: int, series_key: str = "",
    *, number_format: str | None = None, yearly: bool | None = None,
) -> tuple[int, str]:
    """Reserve the next sequence number of a series/year; return (sequence, formatted number).

    With `series_key` (a company's REAGP series) the numbering is independent of the general one,
    never restarts (one counter for all years) and follows [invoicing.reagp] number_format.
    Other keyed series (e.g. the rectifying one) pass their own `number_format` and `yearly=True`.
    The general series of a type in [invoicing] continuous_types never restarts either.

    The counter row is locked until the surrounding transaction ends, so concurrent invoices
    never get the same number and a rolled-back invoice does not leave a gap.
    """
    if yearly is None:
        yearly = not series_key and invoice_type.value not in settings.invoicing.as_dict().get("continuous_types", [])
    sequence = session.execute(
        text(
            "INSERT INTO invoice_counter (invoice_type, series_key, fiscal_year, last_number, created_at, modified_at, created_by) "
            "VALUES (:t, :k, :y, 1, :now, :now, :actor) ON CONFLICT (invoice_type, series_key, fiscal_year) "
            "DO UPDATE SET last_number = invoice_counter.last_number + 1, modified_at = :now "
            "RETURNING last_number"
        ),
        {"t": invoice_type.value, "k": series_key, "y": year if yearly else 0, "now": datetime.now(), "actor": current_actor()},
    ).scalar_one()
    if number_format is None and series_key:
        number_format = settings.invoicing.reagp.number_format
    elif number_format is None:
        formats = settings.invoicing.as_dict().get("number_formats", {})
        number_format = formats.get(invoice_type.value, settings.invoicing.number_format)
    return sequence, number_format.format(
        key=series_key, year=year, short_year=f"{year % 100:02d}", prefix=settings.invoicing.series.as_dict()[invoice_type.value],
        sequence=f"{sequence:0{settings.invoicing.sequence_digits}d}",
    )


def _resolve_company(session: Session, data: s.InvoiceCreate) -> m.Company | None:
    """Return the company to invoice: the chosen one, a new one from `new_company`, or none (individual)."""
    if data.buyer_type == e.BuyerType.INDIVIDUAL:
        return None
    return billing_company(session, data.company_id, data.new_company)


def billing_company(
    session: Session, company_id: uuid.UUID | None, new: s.NewInvoiceCompany | None
) -> m.Company:
    """Return an existing company with complete billing data, or create `new`."""
    if company_id:
        company = get_company(session, company_id)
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

    if new is None:
        raise InvalidReferenceError("Indica la empresa que recibe el recibo")
    if new.tax_id and session.scalar(select(m.Company.id).where(m.Company.tax_id == new.tax_id)):
        raise ConflictError("Ya existe una empresa con ese NIF/CIF: selecciónala en el buscador")
    company = m.Company(**new.model_dump(mode="json"))
    session.add(company)
    session.flush()
    return company


def _line_final(line: m.InvoiceItem, invoice: m.Invoice) -> Decimal:
    """What the customer pays per unit on `line` of `invoice`: base price with VAT and REAGP amounts (4 decimals)."""
    factor = total_factor(line.tax_rate, invoice.compensation_rate or 0, invoice.withholding_rate or 0)
    return (Decimal(line.unit_price) * factor).quantize(PRICE_STEP)


def _order_prices(invoice: m.Invoice, finals: list[Decimal | None] | None = None) -> list[Decimal]:
    """The price per unit that the order of `invoice` keeps for each line.

    It is what the customer pays (the final price given, else `_line_final`), except in the series
    agreed without VAT ([invoicing] base_price_types): there it is the base price.
    """
    if invoice.invoice_type in base_price_types():
        return [Decimal(line.unit_price) for line in invoice.items]
    finals = finals or [None] * len(invoice.items)
    return [final if final is not None else _line_final(line, invoice) for line, final in zip(invoice.items, finals)]


def _build_order(
    invoice: m.Invoice, contact_id: uuid.UUID | None, finals: list[Decimal | None] | None = None,
    skip: set[int] = frozenset(),
) -> m.Order:
    """Return the order of an invoice, linking each invoice line to its order line.

    `skip` holds the positions of the lines that already belong to another order.

    The agreed price of each order line is the one of `_order_prices`.
    Invoice lines without product cannot be ordered and are left out.
    """
    order = m.Order(
        company_id=invoice.company_id, contact_id=contact_id,
        requested_at=invoice.created_at or datetime.now().replace(microsecond=0),
        requested_delivery_date=invoice.operation_date,
        status=e.OrderStatus(settings.invoicing.order_status),
    )
    for index, (line, price) in enumerate(zip(invoice.items, _order_prices(invoice, finals))):
        if line.product_id is None or index in skip:
            continue
        line.order_item = m.OrderItem(
            order=order, product_id=line.product_id, quantity=line.quantity, unit=line.unit,
            agreed_unit_price_after_tax=price,
        )
    return order


def order_to_document(
    session: Session, order_id: uuid.UUID, company_id: uuid.UUID | None, *, individual: bool = False,
) -> m.Order:
    """Return the existing order being invoiced or delivered, locked until the end of the transaction.

    It must belong to the same customer, not be cancelled and have no invoice nor delivery note yet. A
    ticket to an individual may invoice the order of a company (it gets the company's data if it becomes REAGP).
    """
    # The lock keeps two simultaneous requests from invoicing the same order twice
    session.execute(select(m.Order.id).where(m.Order.id == order_id).with_for_update())
    order = session.get(m.Order, order_id)
    if order is None:
        raise NotFoundError("Pedido no encontrado")
    if not individual and (company_id is None or order.company_id != company_id):
        raise InvalidReferenceError("El documento debe ser para el mismo cliente que el pedido")
    if order.status == e.OrderStatus.CANCELLED:
        raise InvalidReferenceError("No se puede facturar un pedido cancelado")
    if session.scalar(select(m.Invoice.id).where(m.Invoice.order_id == order.id).limit(1)):
        raise ConflictError("Este pedido ya tiene una factura")
    if session.scalar(select(m.DeliveryNote.id).where(m.DeliveryNote.order_id == order.id).limit(1)):
        raise ConflictError("Este pedido ya tiene una hoja de entrega: factúrala desde «Hojas de entrega»")
    return order


def link_order_lines(
    lines: list[m.InvoiceItem] | list[m.DeliveryNoteItem], order: m.Order, item_ids: list[uuid.UUID | None],
    prices: list[Decimal],
) -> None:
    """Link the lines of an invoice or delivery note to those of the existing order it documents.

    `item_ids` names the order line of each line. A line without it takes a free order line of the
    same product that has no price yet. An agreed price is binding: the line must use it. An order line
    without price gets the one of its line. `prices` is the one to compare or keep on each line.
    """
    free = {item.id: item for item in order.items}
    links: list[tuple[m.InvoiceItem | m.DeliveryNoteItem, m.OrderItem, Decimal]] = []
    for line, item_id, price in zip(lines, item_ids, prices):
        if item_id is None:
            continue
        item = free.pop(item_id, None)
        if item is None or item.product_id != line.product_id:
            raise InvalidReferenceError("Una línea del documento no corresponde a su línea del pedido")
        links.append((line, item, price))
    for line, item_id, price in zip(lines, item_ids, prices):
        if item_id is not None:
            continue
        item = next((i for i in free.values()
                     if i.product_id == line.product_id and i.agreed_unit_price_after_tax is None), None)
        if item is not None:
            links.append((line, free.pop(item.id), price))
    for line, item, price in links:
        line.order_item = item
        if item.agreed_unit_price_after_tax is None:
            item.agreed_unit_price_after_tax = price
        elif abs(item.agreed_unit_price_after_tax - price) > PRICE_TOLERANCE:
            raise InvalidReferenceError(
                f"El precio de «{line.description}» no coincide con el acordado en el pedido"
            )


def _link_order(
    invoice: m.Invoice, order: m.Order, item_ids: list[uuid.UUID | None], contact_id: uuid.UUID | None,
    finals: list[Decimal | None] | None = None,
) -> None:
    """Attach an invoice to an existing order, linking its lines to the order's ones (`link_order_lines`).

    Prices compared are those of `_order_prices`: VAT and REAGP amounts included, but in truffle.
    """
    link_order_lines(invoice.items, order, item_ids, _order_prices(invoice, finals))
    if contact_id:
        order.contact_id = contact_id
    invoice.order = order
    invoice.order_created = False


def _link_delivered_orders(invoice: m.Invoice, notes: list[m.DeliveryNote]) -> None:
    """Attach an invoice to the orders of the delivery notes it groups (its lines are theirs, in order).

    The notes made without an order get a new one with their lines, which is the order of the invoice;
    when every note has its order, the invoice takes the first one and the others are reached through
    their note.
    """
    delivered = [(note, item) for note in notes for item in note.items]
    ordered = {index for index, (note, _) in enumerate(delivered) if note.order_id is not None}
    for index in ordered:
        invoice.items[index].order_item = delivered[index][1].order_item
    if len(ordered) < len(delivered):
        invoice.order = _build_order(invoice, None, skip=ordered)
    else:
        invoice.order = notes[0].order
        invoice.order_created = False


def create_invoice(
    session: Session, data: s.InvoiceCreate, created_by: str | None,
    delivery_notes: list[m.DeliveryNote] | None = None,
) -> m.Invoice:
    """Validate, number and save an invoice with its lines and its order (one transaction).

    The order is a new one, unless `data.order_id` names an existing order. `delivery_notes` are the
    ones the invoice groups: they are linked to it in the same transaction.

    The company's billing data is copied into the invoice so later edits to the company do not
    alter it. Emailing is a separate step (`send_invoice`) so a mail failure never loses the invoice.
    """
    if data.invoice_type.value not in settings.invoicing.enabled_types:
        raise InvalidReferenceError(f"El tipo de factura {data.invoice_type.value} no está disponible todavía")
    check_issuer(data.reagp, data.invoice_type)
    if data.contact_id:
        get_contact(session, data.contact_id)
    products = {}
    for line in data.lines:
        product = session.get(m.Product, line.product_id)
        if product is None:
            raise InvalidReferenceError("Producto no encontrado")
        products[line.product_id] = product
    try:
        order = order_to_document(
            session, data.order_id, data.company_id, individual=data.buyer_type == e.BuyerType.INDIVIDUAL,
        ) if data.order_id else None
        company = _resolve_company(session, data)
        today = date.today()
        issue_date = data.issue_date or today
        reagp = data.reagp
        series_key = _company_series_key(session, company) if reagp else ""
        sequence, number = _next_number(session, data.invoice_type, issue_date.year, series_key)
        # The traceability document takes the next number of the general series (shared with individual receipts)
        traceability_number = _next_number(session, data.invoice_type, issue_date.year)[1] if reagp and data.traceability else None
        compensation, withholding = reagp_rates(data.invoice_type, reagp)
        finals = [line.final_unit_price for line in data.lines]
        resolve_base_prices(data.lines, vat_rate(data.invoice_type), compensation, withholding)
        invoice = m.Invoice(
            company_id=company.id if company else None, invoice_type=data.invoice_type, invoice_number=number,
            fiscal_year=issue_date.year, sequence_number=sequence, issue_date=issue_date,
            operation_date=data.operation_date or today, status=e.InvoiceStatus.ISSUED,
            due_date=payments_svc.due_date(company, issue_date),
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
        if order:
            _link_order(invoice, order, [line.order_item_id for line in data.lines], data.contact_id, finals)
        elif delivery_notes:
            _link_delivered_orders(invoice, delivery_notes)
        else:
            invoice.order = _build_order(invoice, data.contact_id, finals)
        session.add(invoice)
        for note in delivery_notes or []:
            note.invoice = invoice
        session.commit()
    except Exception:
        session.rollback()
        raise
    logger.info("Invoice %s issued for company %s (by %s)", invoice.invoice_number, invoice.company_id, created_by)
    tasks_svc.on_invoice_issued(session, invoice)
    return get_invoice(session, invoice.id)


def get_invoice(session: Session, invoice_id: uuid.UUID) -> m.Invoice:
    """Return an invoice with its lines or raise NotFoundError."""
    invoice = session.get(m.Invoice, invoice_id)
    if invoice is None:
        raise NotFoundError("Factura no encontrada")
    return invoice


def _list_loads() -> list:
    """What `to_out` reads of each invoice, loaded for the whole page instead of invoice by invoice."""
    invoice = m.Invoice
    return [
        *(selectinload(related) for related in (
            invoice.items, invoice.payments, invoice.sources, invoice.receipts, invoice.replaces,
            invoice.replacements, invoice.delivery_notes,
        )),
        selectinload(invoice.rectifications).selectinload(invoice.rectifications),
        selectinload(invoice.rectified_invoice).selectinload(invoice.rectifications),
    ]


def list_invoices(
    session: Session,
    *,
    invoice_type: e.InvoiceType | None = None,
    email_status: e.EmailStatus | None = None,
    company_id: uuid.UUID | None = None,
    search: str | None = None,
    payment: e.PaymentFilter | None = None,
    issued_from: date | None = None,
    issued_to: date | None = None,
    convertible: bool = False,
    include_superseded: bool = False,
    page: int = 1,
    page_size: int = 25,
):
    """Return (invoices, total), newest first; `convertible` keeps the documents that can become a REAGP receipt.

    Only final documents (issued or voided) are listed unless `include_superseded`: the ones another
    document replaced are in that document's history. A search that matches a replaced document
    (e.g. the number of an old ticket) finds the document that replaces it today. `company_id` includes
    the receipts to an individual of its orders and people; `issued_from` / `issued_to` are both included.
    """
    query = select(m.Invoice).order_by(m.Invoice.issue_date.desc(), m.Invoice.created_at.desc(), m.Invoice.id)
    if not include_superseded:
        query = query.where(m.Invoice.status.in_(e.FINAL_STATUSES))
    if convertible:
        query = query.where(
            m.Invoice.invoice_type == e.InvoiceType.VDA, m.Invoice.status == e.InvoiceStatus.ISSUED,
            m.Invoice.series_key == "", m.Invoice.compensation_rate == 0,
        )
    if invoice_type:
        query = query.where(m.Invoice.invoice_type == invoice_type)
    if email_status:
        query = query.where(m.Invoice.email_status == email_status)
    if company_id:
        query = query.where(m.Invoice.id.in_(payments_svc.invoices_of_company(company_id)))
    if payment:
        query = query.where(m.Invoice.id.in_(payments_svc.invoices_by_payment(payment)))
    if issued_from:
        query = query.where(m.Invoice.issue_date >= issued_from)
    if issued_to:
        query = query.where(m.Invoice.issue_date <= issued_to)
    if search:
        matches = session.scalars(select(m.Invoice).where(matches_search(
            search, m.Invoice.invoice_number, m.Invoice.traceability_number, m.Invoice.customer_name,
        ))).unique().all()
        found = {current_document(invoice).id for invoice in matches} | {invoice.id for invoice in matches}
        query = query.where(m.Invoice.id.in_(found))
    return paginate(session, query.options(*_list_loads()), page, page_size)


def current_document(invoice: m.Invoice) -> m.Invoice:
    """Follow the documents that replaced `invoice` (rectification, REAGP receipt, substitution) to the final one."""
    seen = set()
    while invoice.status not in e.FINAL_STATUSES and invoice.id not in seen:
        seen.add(invoice.id)
        following = _counting_first([*invoice.rectifications, *invoice.receipts, *invoice.replacements])
        if following is None:
            break
        invoice = following
    return invoice


def _document_kind(invoice: m.Invoice) -> str:
    """What a document is, in the story of a sale (see s.InvoiceHistoryEntry.kind)."""
    if invoice.rectified_invoice_id is not None:
        # rectify_invoice uses the rectifying series; _issue_traceability the general one (no key)
        return "rectificativo" if invoice.series_key else "trazabilidad_rectificativa"
    if Decimal(invoice.compensation_rate or 0):
        return "recibo_reagp"
    if invoice.invoice_type == e.InvoiceType.VDA:
        return "recibo_vda" if invoice.buyer_type == e.BuyerType.INDIVIDUAL else "recibo_vda_empresa"
    return "otro"


def _earlier_links(invoice: m.Invoice) -> list[tuple[str, m.Invoice]]:
    """The earlier documents `invoice` points at, and how: it replaces, rectifies or covers them."""
    rectified = replaced_documents(invoice) or [invoice.rectified_invoice]  # a substitution: the whole chain
    links = [("sustituye", invoice.replaces), *[("rectifica", document) for document in rectified]]
    links += [("trazabilidad", source) for source in invoice.sources]
    return [(relation, document) for relation, document in links if document is not None]


def document_family(invoice: m.Invoice) -> list[s.InvoiceHistoryEntry]:
    """Every document of the story of `invoice` (earlier and later ones, itself included), newest first.

    A document always comes after the ones it points at (`_earlier_links`); documents issued at the same
    moment are otherwise ordered by creation.
    """
    family: dict[uuid.UUID, m.Invoice] = {invoice.id: invoice}
    pending = [invoice]
    while pending:
        document = pending.pop()
        related = [linked for _, linked in _earlier_links(document)]
        related += [*document.rectifications, *document.replacements, *document.receipts]
        for other in related:
            if other.id not in family:
                family[other.id] = other
                pending.append(other)

    earlier = {doc_id: {linked.id for _, linked in _earlier_links(doc)} & family.keys() for doc_id, doc in family.items()}

    def rank(doc: m.Invoice) -> tuple:
        """Creation order, for documents with no link between them."""
        return doc.created_at or datetime.min, str(doc.id)

    ordered: list[m.Invoice] = []
    placed: set[uuid.UUID] = set()
    while len(ordered) < len(family):
        ready = [doc for doc in family.values() if doc.id not in placed and earlier[doc.id] <= placed]
        # A cycle cannot happen; if data ever had one, take the oldest left so the loop still ends
        chosen = min(ready or [doc for doc in family.values() if doc.id not in placed], key=rank)
        ordered.append(chosen)
        placed.add(chosen.id)

    entries: list[s.InvoiceHistoryEntry] = []
    for doc, number in _own_traceability(ordered):
        if number is not None:
            # A traceability number of its own: issued together with `doc`, just before it in the story
            entries.append(s.InvoiceHistoryEntry(
                id=None, invoice_number=number, traceability_number=None, status=_own_traceability_status(
                    doc, number, ordered), issue_date=doc.issue_date, kind="trazabilidad_propia",
                rectification_type=None, current=False,
                links=[s.HistoryLink(relation="emitido_con", id=doc.id, invoice_number=doc.invoice_number)],
            ))
        links = [s.HistoryLink(relation=relation, id=linked.id, invoice_number=linked.invoice_number)
                 for relation, linked in _earlier_links(doc)]
        if doc.traceability_number and not doc.sources and doc.traceability_number not in _numbers(ordered):
            links.append(s.HistoryLink(relation="trazabilidad", id=None, invoice_number=doc.traceability_number))
        entries.append(s.InvoiceHistoryEntry(
            id=doc.id, invoice_number=doc.invoice_number, traceability_number=doc.traceability_number,
            status=doc.status, issue_date=doc.issue_date, kind=_document_kind(doc),
            rectification_type=doc.rectification_type, current=doc.id == invoice.id, links=links,
        ))
    return list(reversed(entries))


def _numbers(documents: list[m.Invoice]) -> set[str]:
    """Invoice numbers of `documents`."""
    return {doc.invoice_number for doc in documents if doc.invoice_number}


def _own_traceability(ordered: list[m.Invoice]) -> list[tuple[m.Invoice, str | None]]:
    """Each document (oldest first) with the traceability number it introduced, if any.

    A receipt issued with a traceability number of its own (not another document of the story, as a
    converted ticket is) introduces it; a later document that keeps the same number does not.
    """
    numbers, seen, result = _numbers(ordered), set(), []
    for doc in ordered:
        number = doc.traceability_number
        own = number and not doc.sources and number not in numbers and number not in seen
        if own:
            seen.add(number)
        result.append((doc, number if own else None))
    return result


def _own_traceability_status(doc: m.Invoice, number: str, ordered: list[m.Invoice]) -> e.InvoiceStatus:
    """State of a traceability number of its own: voided with its receipt, replaced by a later one, or in use."""
    if doc.status == e.InvoiceStatus.VOIDED:
        return e.InvoiceStatus.VOIDED
    later = [n for d, n in _own_traceability(ordered)[ordered.index(doc) + 1:]
             if n is not None and d.status != e.InvoiceStatus.VOIDED]
    return e.InvoiceStatus.RECTIFIED if later else e.InvoiceStatus.CONVERTED


def set_contact(session: Session, invoice_id: uuid.UUID, contact_id: uuid.UUID | None) -> m.Invoice:
    """Associate a receipt to an individual with a contact (None removes it), through its order."""
    invoice = get_invoice(session, invoice_id)
    if invoice.buyer_type != e.BuyerType.INDIVIDUAL:
        raise InvalidReferenceError("Solo los recibos a particulares se asocian a un contacto")
    if contact_id:
        get_contact(session, contact_id)
    if invoice.order is None:
        invoice.order = _build_order(invoice, contact_id)
    else:
        invoice.order.contact_id = contact_id
    session.commit()
    session.expire_all()
    return get_invoice(session, invoice_id)


def delete_invoice(session: Session, invoice_id: uuid.UUID) -> None:
    """Soft-delete a draft and, when it created its order and no other invoice uses it, the order.

    An issued document is never deleted (it would leave an unexplained gap in its series): it is
    voided instead (`void_invoice`). An order that existed before the invoice is kept.
    """
    invoice = get_invoice(session, invoice_id)
    if invoice.status != e.InvoiceStatus.DRAFT:
        raise ConflictError("Un documento emitido no se borra: anúlalo indicando el motivo")
    order_id = invoice.order_id if invoice.order_created else None
    deletion.delete_record(session, m.Invoice, invoice_id)
    if order_id is None:
        return
    others = session.scalar(select(m.Invoice.id).where(m.Invoice.order_id == order_id).limit(1))
    if others is None and session.get(m.Order, order_id):
        deletion.delete_record(session, m.Order, order_id)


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


def set_email_status(session: Session, invoice_id: uuid.UUID, sent: bool) -> m.Invoice:
    """Mark an invoice as sent (e.g. handed over some other way) or pending, without emailing it."""
    invoice = get_invoice(session, invoice_id)
    if sent == (invoice.email_status == e.EmailStatus.SENT) and invoice.email_status != e.EmailStatus.FAILED:
        return invoice
    invoice.email_status = e.EmailStatus.SENT if sent else e.EmailStatus.PENDING
    invoice.email_sent_at = datetime.now().replace(microsecond=0) if sent else None
    invoice.email_recipient = None
    invoice.email_error = None
    session.commit()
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


# ---------------------------------------------------------- Conversion, voiding and rectification


def is_convertible(invoice: m.Invoice) -> bool:
    """Whether a document is an issued traceability document (plain VDA receipt) not yet covered by a REAGP receipt."""
    return (
        invoice.invoice_type == e.InvoiceType.VDA and invoice.status == e.InvoiceStatus.ISSUED
        and not invoice.series_key and not Decimal(invoice.compensation_rate or 0)
    )


def _lock(session: Session, invoice_ids: list[uuid.UUID]) -> list[m.Invoice]:
    """Return the invoices locked until the transaction ends (two requests cannot convert or void them twice)."""
    session.execute(select(m.Invoice.id).where(m.Invoice.id.in_(invoice_ids)).with_for_update())
    found = {i.id: i for i in session.scalars(select(m.Invoice).where(m.Invoice.id.in_(invoice_ids))).unique()}
    missing = [i for i in invoice_ids if i not in found]
    if missing:
        raise NotFoundError("Documento no encontrado")
    return [found[i] for i in invoice_ids]


def _move_payments(session: Session, from_ids: list[uuid.UUID], to_id: uuid.UUID) -> None:
    """Move the payments of replaced documents to the one that replaces them, so nothing is collected twice."""
    for payment in session.scalars(select(m.Payment).where(m.Payment.invoice_id.in_(from_ids))):
        payment.invoice_id = to_id


def _append_note(invoice: m.Invoice, note: str) -> None:
    """Add a line to the notes of a document."""
    invoice.notes = f"{invoice.notes}\n{note}" if invoice.notes else note


def _now() -> datetime:
    """The current moment, to the second (as stored in the audit columns)."""
    return datetime.now().replace(microsecond=0)


def _vda_prices(lines: list[tuple[Decimal, Decimal]]) -> list[Decimal]:
    """Base prices of VDA receipt lines (no REAGP amounts) that total exactly quantity x final price."""
    return base_prices_for_total(lines, vat_rate(e.InvoiceType.VDA), Decimal("0"), Decimal("0"))


def _substitute_ticket(
    session: Session, ticket: m.Invoice, company: m.Company, issue_date: date, created_by: str | None
) -> m.Invoice:
    """Replace a ticket to an individual with a VDA receipt with the company's data (one transaction step).

    The new receipt takes the next number of the general series and the same lines; the ticket stays,
    with status "sustituido", and both notes tell which one replaces which. Its payments move along.
    """
    notes = settings.invoicing.substitution
    sequence, number = _next_number(session, ticket.invoice_type, issue_date.year)
    document = m.Invoice(
        company_id=company.id, invoice_type=ticket.invoice_type, invoice_number=number,
        fiscal_year=issue_date.year, sequence_number=sequence, issue_date=issue_date,
        operation_date=ticket.operation_date or ticket.issue_date, status=e.InvoiceStatus.ISSUED,
        due_date=payments_svc.due_date(company, issue_date), customer_name=company.billing_name,
        customer_tax_id=company.tax_id, customer_address=company.billing_address,
        buyer_type=e.BuyerType.COMPANY, compensation_rate=Decimal("0"), withholding_rate=Decimal("0"),
        notes=ticket.notes, series_key="", order_id=ticket.order_id, order_created=ticket.order_created,
        replaces_invoice_id=ticket.id, email_status=e.EmailStatus.PENDING, created_by=created_by,
        created_at=_now(),
    )
    _append_note(document, notes.replaces_note.format(number=ticket.invoice_number))
    document.items = [_copy_line(line, index) for index, line in enumerate(ticket.items)]
    session.add(document)
    session.flush()
    ticket.status = e.InvoiceStatus.SUBSTITUTED
    _append_note(ticket, notes.replaced_note.format(number=number))
    _move_payments(session, [ticket.id], document.id)
    return document


def convert_to_reagp(session: Session, data: s.InvoiceConvertIn, created_by: str | None) -> m.Invoice:
    """Cover a traceability document (a VDA receipt) with a REAGP receipt (one transaction).

    A ticket to an individual is first replaced by a VDA receipt with the company's data (next
    number of the general series, see `_substitute_ticket`): that one is the traceability document.
    The receipt copies its lines, takes the next number of the company's letter series and keeps the
    document's number as the traceability number. The document is kept with status "convertido" (it
    no longer counts as a sale) and its payments move to the receipt.
    """
    check_issuer(True)
    try:
        source = _lock(session, [data.source_id])[0]
        if not is_convertible(source):
            raise InvalidReferenceError(
                f"{source.invoice_number} no es un documento de trazabilidad pendiente: no se puede convertir"
            )
        if source.company_id and (data.new_company or data.company_id not in (None, source.company_id)):
            raise InvalidReferenceError("El recibo debe ser para la misma empresa que el documento")
        company = billing_company(session, source.company_id or data.company_id, data.new_company)
        issue_date = data.issue_date or date.today()
        # The sale was really to the company: its order says so too
        if source.order is not None and source.order.company_id is None:
            source.order.company_id = company.id
        if source.buyer_type == e.BuyerType.INDIVIDUAL:
            source = _substitute_ticket(session, source, company, issue_date, created_by)
        series_key = _company_series_key(session, company)
        sequence, number = _next_number(session, e.InvoiceType.VDA, issue_date.year, series_key)
        compensation, withholding = reagp_rates(e.InvoiceType.VDA, True)
        receipt = m.Invoice(
            company_id=company.id, invoice_type=e.InvoiceType.VDA, invoice_number=number,
            fiscal_year=issue_date.year, sequence_number=sequence, issue_date=issue_date,
            operation_date=data.operation_date or source.operation_date or source.issue_date,
            status=e.InvoiceStatus.ISSUED, due_date=payments_svc.due_date(company, issue_date),
            customer_name=company.billing_name, customer_tax_id=company.tax_id,
            customer_address=company.billing_address, buyer_type=e.BuyerType.COMPANY,
            compensation_rate=compensation, withholding_rate=withholding, notes=data.notes,
            series_key=series_key, traceability_number=source.invoice_number,
            order_id=source.order_id, order_created=False,
            email_status=e.EmailStatus.PENDING, created_by=created_by, created_at=_now(),
        )
        receipt.items = [_copy_line(line, index) for index, line in enumerate(source.items)]
        # The customer pays the same with or without receipt: the prices agreed become final prices
        tax_rate = Decimal(source.items[0].tax_rate) if source.items else vat_rate(e.InvoiceType.VDA)
        prices = base_prices_for_total(
            [(Decimal(line.quantity), Decimal(line.unit_price)) for line in source.items],
            tax_rate, compensation, withholding, target_total=stored_invoice_amounts(source, tax_rate).total,
        )
        for item, price in zip(receipt.items, prices):
            item.unit_price = price
        session.add(receipt)
        session.flush()
        source.status = e.InvoiceStatus.CONVERTED
        session.add(m.InvoiceSource(receipt_id=receipt.id, source_id=source.id))
        _move_payments(session, [source.id], receipt.id)
        session.commit()
    except Exception:
        session.rollback()
        raise
    logger.info("Receipt %s covers %s (by %s)", receipt.invoice_number, source.invoice_number, created_by)
    session.expire_all()
    return get_invoice(session, receipt.id)


def _by_number(session: Session, number: str) -> m.Invoice:
    """Return the document with that number (not deleted) or raise NotFoundError."""
    invoice = session.scalar(select(m.Invoice).where(m.Invoice.invoice_number == number, m.Invoice.deleted_at.is_(None)))
    if invoice is None:
        raise NotFoundError(f"No hay ningún documento {number}")
    return invoice


def link_traceability(session: Session, ticket_number: str, receipt_number: str) -> tuple[list[str], uuid.UUID | None]:
    """Make an issued VDA receipt the traceability document of a REAGP receipt issued without one.

    An exceptional fix for a sale invoiced twice: first as a ticket (VDA receipt), then as a REAGP
    receipt to the company with the same total (up to [invoicing.linking] max_total_difference). The ticket stays as "convertido" (it no longer counts),
    covered by the receipt, which takes its number as traceability number; its payments move to the
    receipt and it moves to the receipt's order. Changes are left in `session`, not committed.

    Return the changes made, in words, and the ticket's former order when no document uses it any more.
    """
    ticket = _lock(session, [_by_number(session, ticket_number).id])[0]
    receipt = _lock(session, [_by_number(session, receipt_number).id])[0]
    if not is_convertible(ticket):
        raise InvalidReferenceError(f"{ticket_number} no es un recibo VDA emitido pendiente de convertir")
    if receipt.status != e.InvoiceStatus.ISSUED or not Decimal(receipt.compensation_rate or 0):
        raise InvalidReferenceError(f"{receipt_number} no es un recibo REAGP emitido")
    if receipt.traceability_number or receipt.sources:
        raise InvalidReferenceError(f"{receipt_number} ya tiene documento de trazabilidad")
    rate = vat_rate(e.InvoiceType.VDA)
    ticket_total = stored_invoice_amounts(ticket, rate).total
    receipt_total = stored_invoice_amounts(receipt, rate).total
    gap = receipt_total - ticket_total
    if abs(gap) > Decimal(str(settings.invoicing.linking.max_total_difference)):
        raise InvalidReferenceError(f"Los totales no coinciden: {ticket_total} € y {receipt_total} €")
    paid = session.scalars(select(m.Payment).where(m.Payment.invoice_id.in_([ticket.id, receipt.id]))).all()
    if sum((Decimal(p.amount) for p in paid), Decimal("0")) > receipt_total:
        raise ConflictError("Entre los dos documentos se ha cobrado más que el total: revisa los cobros antes")

    notes = settings.invoicing.linking
    changes = [
        f"{ticket_number}: estado emitida -> convertido (deja de contar como venta)",
        f"{receipt_number}: documento de trazabilidad {ticket_number}",
    ]
    if gap:
        changes.append(
            f"Aviso: los totales difieren en {gap} € ({ticket_total} € y {receipt_total} €); cuenta el de {receipt_number}"
        )
    ticket.status = e.InvoiceStatus.CONVERTED
    session.add(m.InvoiceSource(receipt_id=receipt.id, source_id=ticket.id))
    receipt.traceability_number = ticket.invoice_number
    _append_note(ticket, notes.ticket_note.format(number=receipt_number))
    _append_note(receipt, notes.receipt_note.format(number=ticket_number))
    moved = [p for p in paid if p.invoice_id == ticket.id]
    if moved:
        _move_payments(session, [ticket.id], receipt.id)
        changes.append(f"Cobros de {ticket_number} ({sum(Decimal(p.amount) for p in moved)} €) pasan a {receipt_number}")
    former = ticket.order_id if ticket.order_id != receipt.order_id else None
    if former is not None:
        ticket.order_id, ticket.order_created = receipt.order_id, False
        for line in ticket.items:
            line.order_item_id = None  # the lines of the former order go away with it
        changes.append(f"{ticket_number} pasa al pedido del recibo {receipt_number}")
    session.flush()
    if former is not None and session.scalar(
        select(m.Invoice.id).where(m.Invoice.order_id == former, m.Invoice.deleted_at.is_(None)).limit(1)
    ):
        changes.append("El pedido anterior lo usan otros documentos: se conserva")
        former = None
    return changes, former


def void_invoice(session: Session, invoice_id: uuid.UUID, reason: str) -> m.Invoice:
    """Void an issued document: it keeps its number but no longer counts.

    Voiding a REAGP receipt gives its traceability documents back their "emitida" status. Voiding a
    rectifying document voids the traceability document it issued (the one it rectified is covered
    again) and, by substitution, gives the original back (with its rectifications by differences).
    The delivery notes it grouped are pending again, so they can be invoiced once more.
    A document with payments cannot be voided until they are removed (the money would be left
    nowhere), nor one followed by a later rectification by differences in its chain. Its order is
    cancelled when no other document that counts uses it (`_cancel_orphan_order`).
    """
    try:
        invoice = _lock(session, [invoice_id])[0]
        if invoice.status != e.InvoiceStatus.ISSUED:
            raise ConflictError(f"Solo se anulan documentos emitidos (este está {invoice.status.value})")
        if session.scalar(select(m.Payment.id).where(m.Payment.invoice_id == invoice.id).limit(1)):
            raise ConflictError("El documento tiene cobros: quítalos antes de anularlo")
        end = chain_end(invoice)
        if end is not invoice:
            raise ConflictError(f"Anula antes la rectificación por diferencias posterior {end.invoice_number}")
        original = invoice.rectified_invoice
        by_differences = invoice.rectification_type == e.RectificationType.DIFFERENCES
        now = _now()
        invoice.status = e.InvoiceStatus.VOIDED
        invoice.void_reason = reason
        invoice.voided_at = now
        for note in list(invoice.delivery_notes):
            note.invoice = None
        if original is None:
            for source in invoice.sources:
                if source.status == e.InvoiceStatus.CONVERTED:
                    source.status = e.InvoiceStatus.ISSUED
        else:
            for source in invoice.sources:
                # Only the traceability document this rectification issued (no other receipt covers it)
                if (source.status == e.InvoiceStatus.CONVERTED and source.rectified_invoice is not None
                        and all(receipt.id == invoice.id for receipt in source.receipts)):
                    source.status, source.void_reason, source.voided_at = e.InvoiceStatus.VOIDED, reason, now
                    if source.rectified_invoice.status == e.InvoiceStatus.RECTIFIED:
                        source.rectified_invoice.status = e.InvoiceStatus.CONVERTED
            if not by_differences:
                if original.status == e.InvoiceStatus.RECTIFIED:
                    original.status = e.InvoiceStatus.ISSUED
                for difference in differences_of(original, status=e.InvoiceStatus.RECTIFIED):
                    difference.status = e.InvoiceStatus.ISSUED
        _cancel_orphan_order(session, invoice)
        session.commit()
    except Exception:
        session.rollback()
        raise
    logger.info("Invoice %s voided: %s", invoice.invoice_number, reason)
    session.expire_all()
    return get_invoice(session, invoice_id)


def _cancel_orphan_order(session: Session, invoice: m.Invoice) -> None:
    """Cancel the order of a voided document, however it was created, unless another document that
    counts still uses it: a voided sale is not invoiced again from its order."""
    if invoice.order is None:
        return
    # An order with a delivery note stays delivered: its note is pending again and will be invoiced later
    if session.scalar(select(m.DeliveryNote.id).where(m.DeliveryNote.order_id == invoice.order_id).limit(1)):
        return
    others = session.scalar(
        select(m.Invoice.id).where(
            m.Invoice.order_id == invoice.order_id, m.Invoice.id != invoice.id,
            m.Invoice.status.not_in(e.NOT_COUNTED_STATUSES),
        ).limit(1)
    )
    if others is None:
        invoice.order.status = e.OrderStatus.CANCELLED


Fiscal = tuple[str | None, str | None, str | None]  # name, tax id and address of the customer


def _traceability_line(line) -> tuple:
    """What the traceability document prints of a line: product, description, quantity and unit (no price)."""
    return line.product_id, line.description, Decimal(line.quantity), line.unit.strip()


def _fiscal(invoice: m.Invoice) -> Fiscal:
    """The customer's fiscal data printed on a document."""
    return invoice.customer_name, invoice.customer_tax_id, invoice.customer_address


def traceability_changed(before: list, lines: list[s.InvoiceLineIn], fiscal: Fiscal, original: m.Invoice) -> bool:
    """Whether lines and fiscal data change what the traceability document of `original` (lines `before`) says."""
    return [_traceability_line(line) for line in before] != [_traceability_line(line) for line in lines] or (
        fiscal != _fiscal(original)
    )


def _update_company_fiscal(session: Session, company: m.Company, data: s.InvoiceRectifyIn) -> None:
    """Save the fiscal data given in a rectification into the company record."""
    if data.customer_tax_id and data.customer_tax_id != company.tax_id and session.scalar(
        select(m.Company.id).where(m.Company.tax_id == data.customer_tax_id, m.Company.id != company.id)
    ):
        raise ConflictError("Ya existe otra empresa con ese NIF/CIF")
    company.billing_name = data.customer_name or company.billing_name
    company.tax_id = data.customer_tax_id or company.tax_id
    company.billing_address = data.customer_address or company.billing_address


def _rectification_number(session: Session, original: m.Invoice, year: int) -> tuple[str, int, str]:
    """Return (series key, sequence, number) of a rectifying document.

    Documents of a company use its own series (RA-0001 for the company A, never restarts); tickets to
    individuals the general yearly one (R2026-0001). A series listed in [invoicing.rectification.types]
    has a single rectifying series of its own (LR-0001, never restarts).
    """
    cfg = settings.invoicing.rectification
    own = series_settings(cfg, "types", original.invoice_type.value)
    if own is not None:
        sequence, number = _next_number(
            session, original.invoice_type, year, own.series_key, number_format=own.number_format, yearly=False,
        )
        return own.series_key, sequence, number
    if original.company is None:
        sequence, number = _next_number(
            session, original.invoice_type, year, cfg.series_key, number_format=cfg.number_format, yearly=True,
        )
        return cfg.series_key, sequence, number
    key = cfg.client_series_prefix + _company_series_key(session, original.company)
    sequence, number = _next_number(
        session, original.invoice_type, year, key, number_format=cfg.client_number_format, yearly=False,
    )
    return key, sequence, number


def _traceability_holder(invoice: m.Invoice) -> m.Invoice:
    """The document whose traceability is current: the latest rectification by differences that issued one."""
    return next((d for d in reversed(differences_of(invoice)) if d.traceability_number), invoice)


def _issue_traceability(
    session: Session, holder: m.Invoice, rectifying: m.Invoice, lines: list[m.InvoiceItem],
    finals: list[Decimal], reason: str, created_by: str | None,
) -> None:
    """Issue the new traceability document of a rectifying REAGP receipt whose content changed.

    It records all the goods (`lines`, with what the customer pays per unit in `finals`), also when the
    receipt only holds the differences. A receipt issued with its own traceability number (`holder` has
    no VDA receipt) gets a new one of the general series. Otherwise a new VDA receipt (next general
    number) rectifies the one of `holder`: the old one becomes "rectificada" and the new one is the
    traceability document.
    """
    year = rectifying.issue_date.year
    if not holder.sources:
        rectifying.traceability_number = _next_number(session, e.InvoiceType.VDA, year)[1]
        return
    sequence, number = _next_number(session, e.InvoiceType.VDA, year)
    document = m.Invoice(
        company_id=rectifying.company_id, invoice_type=e.InvoiceType.VDA, invoice_number=number,
        fiscal_year=year, sequence_number=sequence, issue_date=rectifying.issue_date,
        operation_date=rectifying.operation_date, status=e.InvoiceStatus.CONVERTED, due_date=rectifying.due_date,
        customer_name=rectifying.customer_name, customer_tax_id=rectifying.customer_tax_id,
        customer_address=rectifying.customer_address, buyer_type=e.BuyerType.COMPANY,
        compensation_rate=Decimal("0"), withholding_rate=Decimal("0"), series_key="",
        order_id=rectifying.order_id, order_created=False, rectified_invoice_id=holder.sources[0].id,
        rectification_reason=reason, rectification_type=e.RectificationType.SUBSTITUTION,
        email_status=e.EmailStatus.PENDING, created_by=created_by, created_at=_now(),
    )
    prices = _vda_prices([(Decimal(line.quantity), final) for line, final in zip(lines, finals)])
    tax_rate = vat_rate(e.InvoiceType.VDA)
    document.items = []
    for index, (line, price) in enumerate(zip(lines, prices)):
        copy = _copy_line(line, index)
        copy.order_item_id = None
        copy.unit_price, copy.tax_rate = price, tax_rate
        document.items.append(copy)
    session.add(document)
    session.flush()
    session.add(m.InvoiceSource(receipt_id=rectifying.id, source_id=document.id))
    rectifying.traceability_number = number
    for source in holder.sources:
        source.status = e.InvoiceStatus.RECTIFIED


def _same_price(current: m.InvoiceItem, line: s.InvoiceLineIn, invoice: m.Invoice) -> bool:
    """Whether a corrected line keeps the price of a current one (the final price, to the cent, when given)."""
    if line.final_unit_price is not None:
        return _line_final(current, invoice).quantize(CENT) == Decimal(line.final_unit_price).quantize(CENT)
    return Decimal(current.unit_price) == Decimal(line.unit_price)


def _adjustment(line: m.InvoiceItem, quantity: Decimal) -> m.InvoiceItem:
    """A line like `line` (same price) for `quantity`, positive or negative."""
    copy = _copy_line(line, 0)
    copy.quantity, copy.order_item_id = quantity, None
    return copy


def _new_line(line: s.InvoiceLineIn, product: m.Product, tax_rate: Decimal) -> m.InvoiceItem:
    """A stored line for a corrected line (its base price already resolved)."""
    return m.InvoiceItem(
        product_id=line.product_id, product_name=product.name, species=product.species,
        description=line.description, quantity=line.quantity, unit=line.unit, unit_price=line.unit_price,
        tax_rate=tax_rate,
    )


def difference_lines(
    original: m.Invoice, current: list[m.InvoiceItem], lines: list[s.InvoiceLineIn],
    products: dict[uuid.UUID, m.Product], tax_rate: Decimal, target_total: Decimal | None = None,
) -> list[m.InvoiceItem]:
    """The lines of a rectification by differences: what changes from `current` to the corrected `lines`.

    A line with the same product, description, unit and price only adds or takes off quantity. A line
    whose price changes is taken off whole and added again at the new price; lines removed are taken
    off and new ones added. Lines added with a final price get the base price that makes the document
    total `target_total` (what the customer pays more or less), else the one worked out from them alone.
    """
    pending = list(current)
    plan: list[tuple[m.InvoiceItem | None, s.InvoiceLineIn, bool]] = []  # (current line, corrected, same price)
    for line in lines:
        match = next((c for c in pending if same_item(c, line) and _same_price(c, line, original)), None)
        same_price = match is not None
        if match is None:
            match = next((c for c in pending if same_item(c, line)), None)
        if match is not None:
            pending.remove(match)
        plan.append((match, line.model_copy(), same_price))
    compensation, withholding = Decimal(original.compensation_rate or 0), Decimal(original.withholding_rate or 0)
    added = [line for _, line, same_price in plan if not same_price]
    tuned = target_total is not None and added and all(line.final_unit_price is not None for line in added)
    if not tuned:
        resolve_base_prices(added, tax_rate, compensation, withholding)
    items: list[m.InvoiceItem] = []
    added_items: list[m.InvoiceItem] = []
    for match, line, same_price in plan:
        if same_price:
            delta = Decimal(line.quantity) - Decimal(match.quantity)
            if delta:
                items.append(_adjustment(match, delta))
            continue
        if match is not None:
            items.append(_adjustment(match, -Decimal(match.quantity)))
        added_items.append(_new_line(line, products[line.product_id], tax_rate))
        items.append(added_items[-1])
    items += [_adjustment(line, -Decimal(line.quantity)) for line in pending]
    if tuned:
        fixed = [(Decimal(i.quantity), Decimal(i.unit_price)) for i in items if i not in added_items]
        prices = base_prices_for_total(
            [(line.quantity, line.final_unit_price) for line in added], tax_rate, compensation, withholding,
            target_total=target_total, fixed=fixed,
        )
        for item, price in zip(added_items, prices):
            item.unit_price = price
    for index, item in enumerate(items):
        item.position = index
    return items


def rectify_invoice(
    session: Session, invoice_id: uuid.UUID, data: s.InvoiceRectifyIn, created_by: str | None
) -> m.Invoice:
    """Rectify an issued document with the right lines and fiscal data (one transaction).

    When the fiscal data or the VAT rate change it is by substitution: the rectifying document holds all the lines,
    the original (and its rectifications by differences) stays with status "rectificada" and the new
    one inherits its payments. When only prices or quantities change it is by differences: the
    rectifying document holds only the adjustment (`difference_lines`) and both count; it is collected
    on the original. Only the last document of a chain (the original and its rectifications by
    differences, each one rectifying the previous one) is rectified: a new difference rectifies it and
    is computed against the sale with all the chain, and a substitution replaces the whole chain.

    The rectifying document keeps the series type and the REAGP rates of the original and takes the
    next number of the rectifying series of its customer (`_rectification_number`). A document to a
    company may also save the new fiscal data in the company record (`update_client`).

    A REAGP receipt whose goods or buyer change also gets a new traceability document with all the
    goods (`_issue_traceability`), so the customer gets both documents again.
    """
    try:
        target = _lock(session, [invoice_id])[0]
        if target.status != e.InvoiceStatus.ISSUED:
            raise ConflictError(f"Solo se rectifican documentos emitidos (este está {target.status.value})")
        end = chain_end(target)
        if end is not target:
            raise ConflictError(f"Tiene una rectificación por diferencias posterior: rectifica {end.invoice_number}")
        # The original of the chain holds the sale: lines, payments, traceability and fiscal data
        original = chain_root(target)
        if original is not target:
            _lock(session, [original.id])
        new_fiscal = data.customer_name or data.customer_tax_id or data.customer_address
        if original.company is None and (new_fiscal or data.update_client):
            raise InvalidReferenceError("Solo los documentos a una empresa llevan datos fiscales")
        fiscal: Fiscal = (
            data.customer_name or original.customer_name, data.customer_tax_id or original.customer_tax_id,
            data.customer_address or original.customer_address,
        )
        tax_rate = _corrected_vat(original, data.vat_rate)
        # A document has a single VAT rate, so another one cannot be issued as a difference
        vat_changed = bool(original.items) and tax_rate != Decimal(original.items[0].tax_rate)
        by_substitution = vat_changed or fiscal != _fiscal(target)
        products = {}
        for line in data.lines:
            product = session.get(m.Product, line.product_id)
            if product is None:
                raise InvalidReferenceError("Producto no encontrado")
            products[line.product_id] = product
        compensation, withholding = Decimal(original.compensation_rate or 0), Decimal(original.withholding_rate or 0)
        current = current_lines(original)
        holder = _traceability_holder(original)
        changed = traceability_changed(current, data.lines, fiscal, original)
        # Every corrected line with its base price: all the goods, for a new traceability document
        full = [line.model_copy() for line in data.lines]
        resolve_base_prices(full, tax_rate, compensation, withholding)
        if by_substitution:
            items = [_new_line(line, products[line.product_id], tax_rate) for line in full]
            for index, item in enumerate(items):
                item.position = index
        else:
            target_total = None
            if all(line.final_unit_price is not None for line in data.lines):
                # What the customer pays more (or less) than for the original and its earlier differences
                counted = [original, *differences_of(original)]
                target_total = final_amount([(line.quantity, line.final_unit_price) for line in data.lines]) - sum(
                    (stored_invoice_amounts(doc, tax_rate).total for doc in counted), Decimal("0")
                )
            items = difference_lines(original, current, data.lines, products, tax_rate, target_total)
            if not items:
                raise InvalidReferenceError("Las líneas son las del documento: no hay nada que rectificar")
        if data.update_client:
            _update_company_fiscal(session, original.company, data)
        issue_date = data.issue_date or date.today()
        series_key, sequence, number = _rectification_number(session, original, issue_date.year)
        rectifying = m.Invoice(
            company_id=original.company_id, invoice_type=original.invoice_type, invoice_number=number,
            fiscal_year=issue_date.year, sequence_number=sequence, issue_date=issue_date,
            operation_date=data.operation_date or original.operation_date, status=e.InvoiceStatus.ISSUED,
            customer_name=fiscal[0], customer_tax_id=fiscal[1], customer_address=fiscal[2],
            buyer_type=original.buyer_type, compensation_rate=original.compensation_rate,
            withholding_rate=original.withholding_rate, notes=data.notes, series_key=series_key,
            order_id=original.order_id, order_created=False,
            rectified_invoice_id=original.id if by_substitution else target.id,
            rectification_reason=data.reason, due_date=original.due_date,
            rectification_type=(
                e.RectificationType.SUBSTITUTION if by_substitution else e.RectificationType.DIFFERENCES
            ),
            email_status=e.EmailStatus.PENDING, created_by=created_by, created_at=_now(),
        )
        rectifying.items = items
        if by_substitution:
            # Stored first: the rectifying receipt may take over the original's traceability number
            original.status = e.InvoiceStatus.RECTIFIED
            for difference in differences_of(original):
                difference.status = e.InvoiceStatus.RECTIFIED
            session.flush()
        session.add(rectifying)
        session.flush()
        if holder.traceability_number or holder.sources:
            if changed:
                goods = [_new_line(line, products[line.product_id], tax_rate) for line in full]
                finals = [
                    Decimal(line.final_unit_price) if line.final_unit_price is not None else _line_final(item, original)
                    for line, item in zip(full, goods)
                ]
                _issue_traceability(session, holder, rectifying, goods, finals, data.reason, created_by)
            elif by_substitution:
                rectifying.traceability_number = holder.traceability_number
                for source in holder.sources:
                    session.add(m.InvoiceSource(receipt_id=rectifying.id, source_id=source.id))
        if by_substitution:
            _move_payments(session, [original.id], rectifying.id)
        if original.company is not None:
            # Its fiscal data were just chosen: no alert unless the company's change again
            rectifying.fiscal_alert_dismissed_key = _fiscal_key(original.company)
        session.commit()
    except Exception:
        session.rollback()
        raise
    logger.info("Invoice %s rectified by %s: %s", original.invoice_number, rectifying.invoice_number, data.reason)
    session.expire_all()
    return get_invoice(session, rectifying.id)
