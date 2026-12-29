"""Tests for what keeps the app fast: queries per list and how the built frontend is served."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from el_setero_manolo_app.config import settings
from el_setero_manolo_app.crm.api.app import create_app

from tests.utils.factories import make_company, make_order, make_product
from tests.utils.invoice_api import BILLING, deliver, issue_invoice, kg_line, rectify


class TestQueriesPerList:
    """The queries of a list must not grow with the records it shows."""

    @pytest.fixture
    def count_queries(self, client, engine):
        """Return a function that gives how many queries a GET runs."""
        queries = []
        event.listen(engine, "before_cursor_execute", lambda *args: queries.append(args[2]))

        def count(path):
            queries.clear()
            assert client.get(path).status_code == 200
            return len(queries)

        return count

    def test_0_invoices(self, client, session, issuer, count_queries):
        """Listing invoices takes the same queries for two as for six, rectified ones included."""
        product = make_product(session)

        def issue_two():
            issue_invoice(client, product)
            assert rectify(client, issue_invoice(client, product), [kg_line(product, "12")]).status_code == 201

        issue_two()
        few = count_queries("/api/invoices")
        issue_two()
        issue_two()
        assert count_queries("/api/invoices") <= few

    def test_1_orders_and_delivery_notes(self, client, session, issuer, count_queries):
        """Listing orders and delivery notes takes the same queries for one as for four."""
        company, product = make_company(session, **BILLING), make_product(session)

        def add():
            make_order(session, company, product)
            deliver(client, company, product)

        add()
        few = [count_queries("/api/orders"), count_queries("/api/delivery-notes")]
        for _ in range(3):
            add()
        assert [count_queries("/api/orders"), count_queries("/api/delivery-notes")] == few


class TestFrontendFiles:
    """Tests for serving the built frontend."""

    @pytest.fixture
    def site(self, engine, tmp_path, monkeypatch):
        """Return a client of the app serving a small built frontend."""
        (tmp_path / "assets").mkdir()
        (tmp_path / "index.html").write_text("<p>index</p>")
        (tmp_path / "assets" / "page-abc.js").write_text("x = 1;" * 1000)
        monkeypatch.setitem(settings.api.as_dict(), "static_dir", str(tmp_path))
        return TestClient(create_app(engine))

    def test_0_assets_are_kept_and_compressed(self, site):
        """Files with a hash in the name are kept by the browser and travel compressed."""
        response = site.get("/assets/page-abc.js")
        assert response.status_code == 200
        assert "immutable" in response.headers["cache-control"]
        assert response.headers["content-encoding"] == "gzip"

    def test_1_missing_asset_is_not_the_index(self, site):
        """A file of an earlier version is a 404, so the app knows it has to reload."""
        assert site.get("/assets/page-old.js").status_code == 404

    def test_2_any_other_address_is_the_index(self, site):
        """The addresses of the app return the index, checked on every visit."""
        response = site.get("/crm/pedidos")
        assert (response.status_code, response.text) == (200, "<p>index</p>")
        assert response.headers["cache-control"] == "no-cache"
