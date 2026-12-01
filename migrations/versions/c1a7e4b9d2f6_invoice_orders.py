"""orders of invoices: optional company, private contacts, backfill of old invoices

Contacts and orders may have no company (private customers). Every invoice without order gets one,
so it shows up in the orders of its company; the invoice stays pending payment (it has no payments).

Revision ID: c1a7e4b9d2f6
Revises: b5d9e2a7c4f1
Create Date: 2026-11-29

"""
import uuid
from datetime import datetime
from typing import Sequence, Union

from alembic import op
from sqlalchemy import text

from el_setero_manolo_app.config import settings
from el_setero_manolo_app.crm.views import ORDER_ITEM_PRICING
from el_setero_manolo_app.security import secure_public_schema

# revision identifiers, used by Alembic.
revision: str = 'c1a7e4b9d2f6'
down_revision: Union[str, Sequence[str], None] = 'b5d9e2a7c4f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _backfill_orders() -> None:
    """Create the order of every live invoice that has none, from its lines."""
    conn = op.get_bind()
    invoices = conn.execute(text(
        "SELECT id, company_id, operation_date, created_at FROM invoice "
        "WHERE order_id IS NULL AND deleted_at IS NULL"
    )).mappings().all()
    for invoice in invoices:
        order_id = uuid.uuid4()
        audit = {"now": datetime.now(), "actor": settings.audit.default_actor}
        conn.execute(text(
            "INSERT INTO orders (id, company_id, requested_at, requested_delivery_date, status, "
            "created_by_agent, created_at, modified_at, created_by) "
            "VALUES (:id, :company, :requested, :delivery, :status, FALSE, :now, :now, :actor)"
        ), {
            "id": order_id, "company": invoice["company_id"], "requested": invoice["created_at"],
            "delivery": invoice["operation_date"], "status": settings.invoicing.order_status, **audit,
        })
        lines = conn.execute(text(
            "SELECT id, product_id, quantity, unit, unit_price, tax_rate FROM invoice_item "
            "WHERE invoice_id = :id AND deleted_at IS NULL AND product_id IS NOT NULL ORDER BY position"
        ), {"id": invoice["id"]}).mappings().all()
        for line in lines:
            item_id = uuid.uuid4()
            conn.execute(text(
                "INSERT INTO order_item (id, order_id, product_id, quantity, unit, agreed_unit_price_after_tax, "
                "created_at, modified_at, created_by) "
                "VALUES (:id, :order, :product, :quantity, :unit, :price, :now, :now, :actor)"
            ), {
                "id": item_id, "order": order_id, "product": line["product_id"], "quantity": line["quantity"],
                "unit": line["unit"], "price": line["unit_price"] * (1 + line["tax_rate"]), **audit,
            })
            conn.execute(
                text("UPDATE invoice_item SET order_item_id = :item WHERE id = :id"),
                {"item": item_id, "id": line["id"]},
            )
        conn.execute(
            text("UPDATE invoice SET order_id = :order WHERE id = :id"),
            {"order": order_id, "id": invoice["id"]},
        )


def upgrade() -> None:
    """Make the company optional, keep orders without company in the pricing view and backfill."""
    op.alter_column("contact", "company_id", nullable=True)
    op.alter_column("orders", "company_id", nullable=True)
    op.execute("DROP VIEW IF EXISTS order_item_pricing")
    op.execute(ORDER_ITEM_PRICING)
    _backfill_orders()
    secure_public_schema(op.get_bind())


def downgrade() -> None:
    """Require the company again; it fails while there are private contacts or orders."""
    op.alter_column("orders", "company_id", nullable=False)
    op.alter_column("contact", "company_id", nullable=False)
