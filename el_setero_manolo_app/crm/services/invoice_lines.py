"""Lines of a document as they stand once its rectifications by differences are applied.

Shared by the invoice service and the PDFs (which the service imports, so they cannot import it).
"""

from datetime import date
from decimal import Decimal

from ... import enums as e
from ... import models as m


def copy_line(line: m.InvoiceItem, position: int) -> m.InvoiceItem:
    """A new invoice line equal to `line` (same product, quantity, price and VAT)."""
    return m.InvoiceItem(
        position=position, order_item_id=line.order_item_id, product_id=line.product_id,
        product_name=line.product_name, species=line.species, description=line.description,
        quantity=line.quantity, unit=line.unit, unit_price=line.unit_price, tax_rate=line.tax_rate,
    )


def same_item(a, b) -> bool:
    """Whether two lines are for the same product, description and unit (price and quantity aside)."""
    return (a.product_id == b.product_id and a.description.strip() == b.description.strip()
            and a.unit.strip() == b.unit.strip())


def _order(invoice: m.Invoice) -> tuple[date, int, int]:
    """Issue order of the documents of one rectifying series."""
    return invoice.issue_date or date.min, invoice.fiscal_year or 0, invoice.sequence_number or 0


def chain_root(invoice: m.Invoice) -> m.Invoice:
    """The document a chain of rectifications by differences starts from (itself if it is not one)."""
    while invoice.rectification_type == e.RectificationType.DIFFERENCES and invoice.rectified_invoice is not None:
        invoice = invoice.rectified_invoice
    return invoice


def differences_of(
    invoice: m.Invoice, until: m.Invoice | None = None,
    status: e.InvoiceStatus | tuple[e.InvoiceStatus, ...] = e.InvoiceStatus.ISSUED,
) -> list[m.Invoice]:
    """Rectifications by differences after `invoice` in its chain (each one rectifies the previous one),
    oldest first, up to `until` included; only those with `status` (one or several), through which the
    chain goes on."""
    statuses = status if isinstance(status, tuple) else (status,)
    found: list[m.Invoice] = []
    pending = [invoice]
    while pending:
        current = pending.pop()
        for d in current.rectifications:
            if d.rectification_type == e.RectificationType.DIFFERENCES and d.status in statuses and d not in found:
                found.append(d)
                pending.append(d)
    found.sort(key=_order)
    if until is not None and until in found:
        found = found[:found.index(until) + 1]
    return found


def replaced_documents(invoice: m.Invoice) -> list[m.Invoice]:
    """What a rectification by substitution replaces: its original and the rectifications by differences
    of the original issued before it (the whole chain), oldest first; nothing for other documents.

    Derived from the chain, so it holds also once the substitution is voided (the chain counts again).
    """
    original = invoice.rectified_invoice
    if original is None or invoice.rectification_type == e.RectificationType.DIFFERENCES:
        return []
    chain = differences_of(original, status=(e.InvoiceStatus.ISSUED, e.InvoiceStatus.RECTIFIED))
    return [original, *[d for d in chain if _order(d) < _order(invoice)]]


def chain_end(invoice: m.Invoice) -> m.Invoice:
    """The latest issued document of the chain of `invoice`: the only one that is rectified or voided."""
    root = chain_root(invoice)
    differences = differences_of(root)
    return differences[-1] if differences else root


def current_lines(invoice: m.Invoice, until: m.Invoice | None = None) -> list[m.InvoiceItem]:
    """The lines of `invoice` with its rectifications by differences added (up to `until`).

    They are new, unsaved lines; lines whose quantity ends at zero are left out.
    """
    lines = [copy_line(line, index) for index, line in enumerate(invoice.items)]
    for difference in differences_of(invoice, until):
        for item in difference.items:
            same = next((
                line for line in lines
                if same_item(line, item) and Decimal(line.unit_price) == Decimal(item.unit_price)
            ), None)
            if same is None:
                lines.append(copy_line(item, len(lines)))
            else:
                same.quantity = Decimal(same.quantity) + Decimal(item.quantity)
    kept = [line for line in lines if Decimal(line.quantity) != 0]
    for index, line in enumerate(kept):
        line.position = index
    return kept
