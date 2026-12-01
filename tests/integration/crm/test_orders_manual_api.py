"""Tests for creating orders by hand."""

from tests.utils.factories import make_company, make_product


class TestCreateOrder:
    """Tests for POST /api/orders."""

    def test_0_company_order_with_price(self, client, session):
        """A company order is created with its lines, agreed price and notes."""
        company, product = make_company(session), make_product(session)
        response = client.post("/api/orders", json={
            "company_id": str(company.id), "notes": "Urgente",
            "items": [{"product_id": str(product.id), "quantity": "3", "agreed_unit_price_after_tax": "18"}]})
        assert response.status_code == 201, response.text
        body = response.json()
        assert (body["company"]["name"], body["status"], body["notes"]) == (company.name, "Nuevo", "Urgente")
        assert float(body["items"][0]["agreed_unit_price_after_tax"]) == 18

    def test_1_private_customer_order(self, client, session):
        """An order without company is accepted, with no price."""
        product = make_product(session)
        response = client.post("/api/orders", json={"items": [{"product_id": str(product.id), "quantity": "1"}]})
        assert response.status_code == 201, response.text
        assert response.json()["company_id"] is None
        assert response.json()["items"][0]["agreed_unit_price_after_tax"] is None

    def test_2_lines_are_mandatory(self, client):
        """An order without lines is refused."""
        assert client.post("/api/orders", json={"items": []}).status_code == 422
