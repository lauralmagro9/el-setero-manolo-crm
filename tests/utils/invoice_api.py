"""Helpers to issue invoices through the API in tests."""

import uuid

from el_setero_manolo_app import enums as e
from el_setero_manolo_app import models as m
from el_setero_manolo_app.crm.services import payments as payments_svc

BILLING = {"billing_name": "Juan Autónomo", "tax_id": "X1234567L", "billing_address": "Calle Sol 5, Cádiz"}


def issue_invoice(client, product, **overrides):
    """Issue a receipt of 10 kg at 20 EUR/kg to an individual (unless overridden); return its body."""
    data = {
        "invoice_type": "VDA", "buyer_type": "particular",
        "lines": [{"product_id": str(product.id), "description": "Boletus frescos", "unit": "kg",
                   "quantity": "10", "unit_price": "20"}],
    }
    data.update(overrides)
    response = client.post("/api/invoices", json=data)
    assert response.status_code == 201, response.text
    return response.json()


def issue_company_document(client, session, product, company, **overrides):
    """Issue a VDA receipt with the billing data of `company` (a traceability document); return its body.

    Plain VDA receipts are always issued as tickets to individuals, so this issues a ticket and gives it
    the company's data in the database, as the documents issued before that rule, or released again by
    voiding their REAGP receipt, have.
    """
    ticket = issue_invoice(client, product, **overrides)
    invoice = session.get(m.Invoice, uuid.UUID(ticket["id"]))
    invoice.company_id, invoice.buyer_type = company.id, e.BuyerType.COMPANY
    invoice.customer_name, invoice.customer_tax_id = company.billing_name, company.tax_id
    invoice.customer_address = company.billing_address
    invoice.due_date = payments_svc.due_date(company, invoice.issue_date)
    if invoice.order is not None and invoice.order.company_id is None:
        invoice.order.company_id = company.id
    session.commit()
    return client.get(f"/api/invoices/{ticket['id']}").json()


def kg_line(product, quantity="10", unit_price="20"):
    """Return an invoice line of `quantity` kg of `product` at `unit_price` EUR/kg."""
    return {"product_id": str(product.id), "description": "Boletus frescos", "unit": "kg",
            "quantity": quantity, "unit_price": unit_price}


def order_line(order, product, quantity="5", unit_price="20"):
    """Return a document line of `quantity` kg for the only line of `order`."""
    return {**kg_line(product, quantity, unit_price), "order_item_id": str(order.items[0].id)}


def convert(client, source, **extra):
    """Cover the traceability document `source` (API body) with a REAGP receipt; return the response."""
    return client.post("/api/invoices/convert", json={"source_id": source["id"], **extra})


def void(client, invoice, reason="Error al emitir"):
    """Void an issued document (API body); return the response."""
    return client.post(f"/api/invoices/{invoice['id']}/void", json={"reason": reason})


def rectify(client, invoice, lines, reason="Precio mal puesto", **extra):
    """Rectify an issued document (API body) with the right `lines` (and fiscal data in `extra`); return the response."""
    return client.post(f"/api/invoices/{invoice['id']}/rectify", json={"reason": reason, "lines": lines, **extra})


def final_line(product, quantity="10", final_price="20"):
    """Return a line of `quantity` kg of `product` at `final_price` EUR/kg paid by the customer (REAGP receipts)."""
    return {**kg_line(product, quantity), "unit_price": None, "final_unit_price": final_price}


def deliver(client, company, product, quantity="10", unit_price="20", **overrides):
    """Save a truffle delivery note to `company` of `quantity` kg at `unit_price` EUR/kg; return its body."""
    data = {"invoice_type": "Trufa", "company_id": str(company.id), "lines": [kg_line(product, quantity, unit_price)]}
    data.update(overrides)
    response = client.post("/api/delivery-notes", json=data)
    assert response.status_code == 201, response.text
    return response.json()


def invoice_notes(client, delivery_notes, **extra):
    """Invoice `delivery_notes` (API bodies) together; return the response."""
    ids = [note["id"] for note in delivery_notes]
    return client.post("/api/delivery-notes/invoice", json={"delivery_note_ids": ids, **extra})
