"""Helpers to issue invoices through the API in tests."""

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
