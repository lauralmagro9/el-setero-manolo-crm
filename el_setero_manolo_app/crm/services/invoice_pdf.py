"""PDFs of an invoice, of its traceability document and of a delivery note, laid out like the El Setero template."""

import io
import re
import unicodedata
from datetime import date
from decimal import Decimal
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from ... import enums as e
from ... import models as m
from ...config import PROJECT_ROOT, settings
from ...utils import (
    calculate_invoice_amounts, format_money, format_quantity, format_sale_code, series_settings,
    stored_invoice_amounts, strip_sale_code,
)
from .invoice_lines import chain_root, current_lines, differences_of, replaced_documents

GREY = colors.HexColor("#555555")
LIGHT = colors.HexColor("#EFEFEF")
LINE = colors.HexColor("#E3E3E3")


def _styles() -> dict[str, ParagraphStyle]:
    """Paragraph styles used by the document."""
    base = ParagraphStyle("base", fontName="Helvetica", fontSize=10, leading=14, textColor=GREY)
    return {
        "base": base,
        "bold": ParagraphStyle("bold", parent=base, fontName="Helvetica-Bold"),
        "number": ParagraphStyle("number", parent=base, fontSize=12, alignment=2, textColor=colors.black),
        "title": ParagraphStyle("title", parent=base, fontName="Helvetica-Bold", fontSize=28, leading=34,
                                textColor=colors.black),
        "head": ParagraphStyle("head", parent=base, fontName="Helvetica-Bold", fontSize=8, textColor=GREY),
        "cell": ParagraphStyle("cell", parent=base, fontSize=9, leading=12, textColor=colors.black),
        "right": ParagraphStyle("right", parent=base, alignment=2, textColor=colors.black),
        "total": ParagraphStyle("total", parent=base, fontName="Helvetica-Bold", fontSize=12, alignment=2,
                                textColor=colors.black),
    }


def _labelled(label: str, value: str | None, st: dict) -> Paragraph | None:
    """'Label: value' with the value in bold; None when there is no value."""
    if not value:
        return None
    return Paragraph(f"{escape(label)}: <b>{escape(value)}</b>", st["base"])


def _signature_box(width: float, st: dict) -> Table:
    """Box where the holder signs: their signature image when configured, blank space otherwise."""
    issuer = settings.issuer
    signature_file = issuer.as_dict().get("signature_file") or ""
    signature_path = PROJECT_ROOT / signature_file if signature_file else None
    if signature_path and signature_path.is_file():
        signature = Image(str(signature_path), width=5 * cm, height=2.2 * cm, kind="proportional")
    else:
        signature = Spacer(1, 2.2 * cm)
    label = issuer.as_dict().get("signature_label") or "Firma del titular de la explotación"
    box = Table(
        [[Paragraph(escape(label), st["head"])], [signature], [Paragraph(escape(issuer.name), st["base"])]],
        colWidths=[width * 0.45], hAlign="LEFT",
    )
    box.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.5, LINE),
        ("BACKGROUND", (0, 0), (-1, 0), LIGHT),
        ("LINEBELOW", (0, 0), (-1, 0), 0.5, LINE),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    return box


def _sale_code() -> str:
    """The holder's direct-sale code as printed on the documents."""
    issuer = settings.issuer
    return format_sale_code(issuer.tax_id, issuer.sale_code_prefix, issuer.sale_code_separator)


def _frame_width() -> float:
    """Usable width: page minus margins minus the frame padding."""
    return A4[0] - 4 * cm - 12


def _date(value: date | None) -> str:
    """A date as dd/mm/yyyy ('' when there is none)."""
    return value.strftime("%d/%m/%Y") if value else ""


def _header(title: str, references: list[str], st: dict, logo_file: str | None = None) -> list:
    """Logo (`logo_file`, else the issuer's one) and document numbers (one per line) on top, then the title."""
    width = _frame_width()
    logo_file = settings.issuer.logo_file if logo_file is None else logo_file
    logo_path = PROJECT_ROOT / logo_file if logo_file else None
    logo = (Image(str(logo_path), width=3 * cm, height=3 * cm, kind="proportional")
            if logo_path and logo_path.is_file() else "")
    header = Table([[logo, Paragraph("<br/>".join(escape(r) for r in references), st["number"])]],
                   colWidths=[width * 0.35, width * 0.65], hAlign="LEFT")
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (0, 0), 0)]))
    return [header, Spacer(1, 1.2 * cm), Paragraph(escape(title), st["title"]), Spacer(1, 0.8 * cm)]


def _parties(invoice: m.Invoice | m.DeliveryNote, left: list, st: dict) -> list:
    """Seller block (`left`, empty entries skipped) beside the buyer's data copied in the document."""
    width = _frame_width()
    right = [
        _labelled("Cliente", invoice.customer_name, st),
        _labelled("NIF/CIF", invoice.customer_tax_id, st),
        _labelled("Dirección", invoice.customer_address, st),
    ]
    parties = Table([[[p for p in left if p], [p for p in right if p]]],
                    colWidths=[width * 0.5, width * 0.5], hAlign="LEFT")
    parties.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (0, 0), 0)]))
    return [parties, Spacer(1, 1 * cm)]


def _grid(rows: list, col_widths: list[float]) -> Table:
    """Table of lines with a shaded header row."""
    table = Table(rows, colWidths=col_widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), LIGHT),
        ("GRID", (0, 0), (-1, -1), 0.5, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    return table


def _build(story: list, title: str) -> bytes:
    """Lay the story out on A4 and return the PDF bytes."""
    buffer = io.BytesIO()
    SimpleDocTemplate(
        buffer, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.5 * cm, bottomMargin=1.5 * cm,
        title=title,
    ).build(story)
    return buffer.getvalue()


def _own_issuer_block(own, issue_date: str, operation_date: str, st: dict) -> list:
    """Seller block of a series issued by another company ([invoicing.issuers]): name, tax id, address, registry."""
    return [
        Paragraph(escape(own.name), st["bold"]),
        _labelled(own.tax_id_label, own.tax_id, st),
        _labelled(own.address_label, own.address, st),
        _labelled(own.registry_label, own.registry, st),
        _labelled("Fecha de expedición", issue_date, st),
        _labelled("Fecha de operación", operation_date, st),
    ]


def render_invoice_pdf(invoice: m.Invoice) -> bytes:
    """Return the PDF of `invoice`, built only from what is stored in it (a historical copy)."""
    st = _styles()
    issuer = settings.issuer
    own = series_settings(settings.invoicing, "issuers", invoice.invoice_type.value)
    vat_rate = Decimal(str(invoice.items[0].tax_rate)) if invoice.items else Decimal(str(settings.invoicing.vat_rate))
    totals_ = stored_invoice_amounts(invoice, vat_rate)
    amounts, base, vat, total = totals_.line_amounts, totals_.taxable_base, totals_.vat_amount, totals_.total
    compensation_rate = Decimal(invoice.compensation_rate or 0)
    withholding_rate = Decimal(invoice.withholding_rate or 0)
    reagp = compensation_rate > 0  # VDA receipt to a company: REAGP receipt
    width = _frame_width()
    title = settings.invoicing.titles.as_dict().get(invoice.invoice_type.value, "Factura")
    if reagp:
        title = settings.invoicing.reagp.title
    original = invoice.rectified_invoice
    if original is not None:
        rectification = (series_settings(settings.invoicing.rectification, "types", invoice.invoice_type.value)
                         or settings.invoicing.rectification)
        title = rectification.title
        if invoice.rectification_type == e.RectificationType.DIFFERENCES:
            title = rectification.differences_title
    tax_id = strip_sale_code(issuer.tax_id, issuer.sale_code_prefix) if reagp else issuer.tax_id
    issue_date = _date(invoice.issue_date)
    references = [f"Nº: {invoice.invoice_number or ''}"]
    if original is not None:
        # By substitution it rectifies the whole chain: the original and its rectifications by differences
        rectified = replaced_documents(invoice) or [original]
        references.append("Rectifica al Nº: " + ", ".join(d.invoice_number or "" for d in rectified))
    story = _header(title, references, st, own.logo_file if own is not None else None)
    if invoice.status == e.InvoiceStatus.VOIDED:
        story += [Paragraph(escape(f"DOCUMENTO ANULADO: {invoice.void_reason or ''}"), st["bold"]), Spacer(1, 0.4 * cm)]
    # A REAGP receipt goes straight to the name, with the holder's own address and the place of operation
    holder = None if reagp else Paragraph(escape(issuer.holder_label) + ":", st["base"])
    address = (_labelled(issuer.home_address_label, issuer.home_address, st) if reagp
               else _labelled(issuer.address_label, issuer.address, st))
    place = (_labelled(settings.invoicing.reagp.operation_place_label,
                       settings.invoicing.reagp.operation_place, st) if reagp else None)
    operation_date = _date(invoice.operation_date) or issue_date
    story += _parties(invoice, _own_issuer_block(own, issue_date, operation_date, st) if own is not None else [
        holder,
        Paragraph(escape(issuer.name), st["bold"]),
        _labelled("NIF", tax_id, st) if reagp else Paragraph(escape(_sale_code()), st["bold"]),
        address,
        _labelled("Fecha de expedición", issue_date, st),
        _labelled("Fecha de operación", operation_date, st),
        place,
    ], st)

    cell, head = st["cell"], st["head"]
    with_vat = vat_rate > 0  # a series without VAT (e.g. VDA receipts) prints no VAT column or lines
    titles = ["PRODUCTO", "ESPECIE", "DESCRIPCIÓN", "PRECIO<br/>UNIDAD", "CANTIDAD"] + (["IVA"] if with_vat else []) + ["PRECIO TOTAL"]
    rows = [[Paragraph(t, head) for t in titles]]
    for item, amount in zip(invoice.items, amounts):
        rows.append([
            Paragraph(escape(item.product_name or ""), cell),
            Paragraph(escape(item.species or ""), cell),
            Paragraph(escape(item.description), cell),
            Paragraph(f"{format_money(item.unit_price)}/{escape(item.unit)}", cell),
            Paragraph(f"{format_quantity(item.quantity)} {escape(item.unit)}", cell),
            *([Paragraph(f"{format_quantity(Decimal(item.tax_rate) * 100)}%", cell)] if with_vat else []),
            Paragraph(format_money(amount), cell),
        ])
    fractions = (0.14, 0.17, 0.20, 0.15, 0.13, 0.07, 0.14) if with_vat else (0.16, 0.19, 0.22, 0.15, 0.13, 0.15)
    table = _grid(rows, [width * f for f in fractions])
    story += [table, Spacer(1, 0.6 * cm)]

    def money_row(label: str, value: Decimal, style: str = "right") -> list[Paragraph]:
        """One 'label | amount' row of the totals block."""
        return [Paragraph(escape(label), st[style]), Paragraph(escape(format_money(value)), st[style])]

    total_rows = []
    if with_vat or reagp:
        total_rows.append(money_row("Base imponible", base))
    if with_vat:
        total_rows.append(money_row(f"IVA ({format_quantity(vat_rate * 100)}%)", vat))
    if reagp:
        total_rows.append(money_row(f"Compensación REAGP ({format_quantity(compensation_rate * 100)}%)",
                                    totals_.compensation_amount))
        total_rows.append(money_row(f"Retención IRPF ({format_quantity(withholding_rate * 100)}%)",
                                    -totals_.withholding_amount))
    total_rows.append(money_row("Total recibo" if reagp else "Total", total, "total"))
    totals = Table(total_rows, colWidths=[width * 0.75, width * 0.25], hAlign="LEFT")
    totals.setStyle(TableStyle([("LINEABOVE", (0, -1), (-1, -1), 0.5, LINE)]))
    story.append(totals)
    if original is not None:
        story += [Spacer(1, 0.8 * cm), _labelled("Motivo de la rectificación", invoice.rectification_reason, st)]
    if reagp:
        story += [Spacer(1, 0.8 * cm), Paragraph(escape(settings.invoicing.reagp.legend), st["base"])]
    if invoice.notes:
        story += [Spacer(1, 0.8 * cm), Paragraph(escape(invoice.notes), st["base"])]
    if reagp:
        story += [Spacer(1, 1 * cm), _signature_box(width, st)]

    return _build(story, invoice.invoice_number or title)


def _previous_traceability(invoice: m.Invoice) -> m.Invoice | None:
    """The document whose traceability a rectifying receipt replaced: its original or, by differences, the
    latest earlier rectification by differences that issued a traceability document."""
    original = invoice.rectified_invoice
    if original is None:
        return None
    if invoice.rectification_type == e.RectificationType.DIFFERENCES:
        root = chain_root(invoice)
        earlier = [d for d in differences_of(root, until=invoice) if d is not invoice and d.traceability_number]
        return earlier[-1] if earlier else root
    # By substitution: the latest document of the replaced chain that issued a traceability document
    return next((d for d in reversed(replaced_documents(invoice)) if d.traceability_number), original)


def _replaced_traceability(invoice: m.Invoice) -> str | None:
    """Number of the traceability document a rectifying receipt replaces, when it issued a new one."""
    previous = _previous_traceability(invoice)
    number = previous.traceability_number if previous is not None else None
    return number if number and number != invoice.traceability_number else None


def _traceability_items(invoice: m.Invoice) -> list[m.InvoiceItem]:
    """The goods a traceability document records: all of them, also for a rectification by differences."""
    if invoice.rectification_type != e.RectificationType.DIFFERENCES:
        return list(invoice.items)
    if invoice.sources:
        return list(invoice.sources[0].items)  # the VDA receipt issued with it
    return current_lines(chain_root(invoice), until=invoice)


def render_traceability_pdf(invoice: m.Invoice) -> bytes:
    """Return the traceability document of a REAGP receipt: who, what and how much; no prices."""
    st = _styles()
    issuer = settings.issuer
    reagp = settings.invoicing.reagp
    width = _frame_width()
    references = [f"Nº: {invoice.traceability_number or ''}", f"Recibo asociado Nº: {invoice.invoice_number or ''}"]
    replaced = _replaced_traceability(invoice)
    if replaced:
        references.append(f"{settings.invoicing.rectification.traceability_label}: {replaced}")
    story = _header(reagp.traceability_title, references, st)
    story += _parties(invoice, [
        _labelled(issuer.sale_code_label, _sale_code(), st),
        Paragraph(escape(issuer.holder_label) + ":", st["base"]),
        Paragraph(escape(issuer.name), st["bold"]),
        _labelled("NIF", strip_sale_code(issuer.tax_id, issuer.sale_code_prefix), st),
        _labelled(issuer.address_label, issuer.address, st),
        _labelled("Fecha", _date(invoice.operation_date or invoice.issue_date), st),
    ], st)

    cell, head = st["cell"], st["head"]
    rows = [[Paragraph(t, head) for t in ("ESPECIE", "PRODUCTO", "DESCRIPCIÓN", "PESO")]]
    for item in _traceability_items(invoice):
        rows.append([
            Paragraph(escape(item.species or item.product_name or ""), cell),
            Paragraph(escape(item.product_name or ""), cell),
            Paragraph(escape(item.description), cell),
            Paragraph(f"{format_quantity(item.quantity)} {escape(item.unit)}", cell),
        ])
    story.append(_grid(rows, [width * f for f in (0.28, 0.24, 0.31, 0.17)]))
    return _build(story, f"Trazabilidad {invoice.traceability_number or ''}")


def _delivery_issuer_block(invoice_type: e.InvoiceType, delivery_date: str, st: dict) -> list:
    """Seller block of a delivery note: the company of its series ([invoicing.issuers]), else the holder."""
    own = series_settings(settings.invoicing, "issuers", invoice_type.value)
    if own is not None:
        return [
            Paragraph(escape(own.name), st["bold"]),
            _labelled(own.tax_id_label, own.tax_id, st),
            _labelled(own.address_label, own.address, st),
            _labelled(own.registry_label, own.registry, st),
            _labelled("Fecha de entrega", delivery_date, st),
        ]
    issuer = settings.issuer
    return [
        Paragraph(escape(issuer.name), st["bold"]),
        _labelled("NIF", issuer.tax_id, st),
        _labelled(issuer.address_label, issuer.address, st),
        _labelled("Fecha de entrega", delivery_date, st),
    ]


def render_delivery_note_pdf(note: m.DeliveryNote) -> bytes:
    """Return the PDF of a delivery note: like the invoice of its series, but with no number and no VAT."""
    st = _styles()
    cfg = settings.invoicing.delivery_notes
    own = series_settings(settings.invoicing, "issuers", note.invoice_type.value)
    width = _frame_width()
    amounts = calculate_invoice_amounts(
        [(Decimal(item.quantity), Decimal(item.unit_price)) for item in note.items], Decimal("0"), Decimal("0"), Decimal("0"),
    )
    delivery_date = _date(note.delivery_date)
    story = _header(cfg.title, [], st, own.logo_file if own is not None else None)
    story += _parties(note, _delivery_issuer_block(note.invoice_type, delivery_date, st), st)

    cell, head = st["cell"], st["head"]
    rows = [[Paragraph(t, head) for t in ("PRODUCTO", "ESPECIE", "DESCRIPCIÓN", "PRECIO<br/>UNIDAD", "CANTIDAD", "PRECIO TOTAL")]]
    for item, amount in zip(note.items, amounts.line_amounts):
        rows.append([
            Paragraph(escape(item.product_name or ""), cell),
            Paragraph(escape(item.species or ""), cell),
            Paragraph(escape(item.description), cell),
            Paragraph(f"{format_money(item.unit_price)}/{escape(item.unit)}", cell),
            Paragraph(f"{format_quantity(item.quantity)} {escape(item.unit)}", cell),
            Paragraph(format_money(amount), cell),
        ])
    story += [_grid(rows, [width * f for f in (0.16, 0.19, 0.22, 0.15, 0.13, 0.15)]), Spacer(1, 0.6 * cm)]
    totals = Table(
        [[Paragraph("Total", st["total"]), Paragraph(escape(format_money(amounts.total)), st["total"])]],
        colWidths=[width * 0.75, width * 0.25], hAlign="LEFT",
    )
    totals.setStyle(TableStyle([("LINEABOVE", (0, 0), (-1, 0), 0.5, LINE)]))
    story.append(totals)
    if cfg.legend:
        story += [Spacer(1, 0.8 * cm), Paragraph(escape(cfg.legend), st["base"])]
    if note.notes:
        story += [Spacer(1, 0.8 * cm), Paragraph(escape(note.notes), st["base"])]
    return _build(story, f"{cfg.title} {delivery_date}")


def delivery_note_filename(note: m.DeliveryNote) -> str:
    """File name of the PDF of a delivery note (they have no number: date and customer tell them apart)."""
    # HTTP headers are safest in ASCII: accents are dropped ("Autónomo" -> "Autonomo")
    plain = unicodedata.normalize("NFKD", note.customer_name or "").encode("ascii", "ignore").decode()
    customer = re.sub(r"[^A-Za-z0-9]+", "-", plain).strip("-")
    return "-".join(part for part in ("Hoja-entrega", note.delivery_date.isoformat(), customer) if part) + ".pdf"
