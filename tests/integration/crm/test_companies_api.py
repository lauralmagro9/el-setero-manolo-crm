"""Tests for the companies and contacts endpoints."""

import uuid

from sqlalchemy import select

from el_setero_manolo_app import models as m

from tests.utils.factories import make_company, make_contact

NEW_COMPANY = {"name": "Bar Sol", "roles": ["Cliente"], "type": ["restaurante"], "address": "Calle Sol 1, Cádiz"}


class TestCompanies:
    """Tests for /api/companies."""

    def test_0_create_and_get(self, client):
        """A created company can be read back with an empty contact list."""
        created = client.post("/api/companies", json=NEW_COMPANY)
        assert created.status_code == 201
        detail = client.get(f"/api/companies/{created.json()['id']}").json()
        assert detail["name"] == "Bar Sol"
        assert detail["contacts"] == []

    def test_1b_address_is_mandatory_on_creation(self, client):
        """A company cannot be created without an address (or with a blank one)."""
        without = {k: v for k, v in NEW_COMPANY.items() if k != "address"}
        assert client.post("/api/companies", json=without).status_code == 422
        assert client.post("/api/companies", json={**NEW_COMPANY, "address": "  "}).status_code in (201, 422)
        assert client.post("/api/companies", json={**NEW_COMPANY, "address": ""}).status_code == 422

    def test_1_invalid_enum_is_rejected(self, client):
        """An unknown role fails validation."""
        response = client.post("/api/companies", json={**NEW_COMPANY, "roles": ["Alien"]})
        assert response.status_code == 422

    def test_2_missing_company_is_404(self, client):
        """Asking for an unknown id returns 404."""
        assert client.get(f"/api/companies/{uuid.uuid4()}").status_code == 404

    def test_3_duplicate_tax_id_is_409(self, client):
        """Two companies cannot share a tax id."""
        client.post("/api/companies", json={**NEW_COMPANY, "tax_id": "B123"})
        response = client.post("/api/companies", json={**NEW_COMPANY, "name": "Otro", "tax_id": "B123"})
        assert response.status_code == 409

    def test_4_partial_update_keeps_other_fields(self, client, session):
        """PATCH changes only the fields sent."""
        company = make_company(session, city="Algeciras")
        response = client.patch(f"/api/companies/{company.id}", json={"name": "Nuevo nombre"})
        assert response.status_code == 200
        assert response.json()["name"] == "Nuevo nombre"
        assert response.json()["city"] == "Algeciras"

    def test_5_required_field_cannot_be_nulled(self, client, session):
        """Sending name: null is rejected."""
        company = make_company(session)
        assert client.patch(f"/api/companies/{company.id}", json={"name": None}).status_code == 422

    def test_6_search_and_filters(self, client, session):
        """Search, role, status and city filters narrow the listing."""
        make_company(session, "Restaurante El Faro", city="Algeciras", customer_status="Interesado")
        make_company(session, "Frutería La Huerta", city="La Línea", type=["frutería"])
        make_company(session, "Recolector Antonio", roles=["Proveedor"], customer_status=None,
                     supplier_status="Activo")
        names = lambda **p: sorted(c["name"] for c in client.get("/api/companies", params=p).json()["items"])
        assert names(search="faro") == ["Restaurante El Faro"]
        assert names(role="Proveedor") == ["Recolector Antonio"]
        assert names(type="frutería") == ["Frutería La Huerta"]
        assert names(customer_status="Interesado") == ["Restaurante El Faro"]
        assert names(city="la línea") == ["Frutería La Huerta"]
        assert len(names()) == 3

    def test_6b_search_ignores_accents_and_word_order(self, client, session):
        """Accents, case and word order do not matter; the search wildcards are plain characters."""
        make_company(session, "Bar Ángel", city="Málaga")
        make_company(session, "Bar Sol", city="Cádiz")
        names = lambda **p: [c["name"] for c in client.get("/api/companies", params=p).json()["items"]]
        assert names(search="angel") == names(search="MALAGA bar") == names(search="málaga") == ["Bar Ángel"]
        assert names(city="malaga") == ["Bar Ángel"]
        assert names(search="%") == names(search="angel cadiz") == []
        assert names(search="  ") == ["Bar Ángel", "Bar Sol"]

    def test_7_pagination(self, client, session):
        """page and page_size split the listing and report the total."""
        for i in range(5):
            make_company(session, f"Empresa {i}")
        body = client.get("/api/companies", params={"page": 2, "page_size": 2}).json()
        assert body["total"] == 5
        assert [c["name"] for c in body["items"]] == ["Empresa 2", "Empresa 3"]

    def test_8_change_customer_status(self, client, session):
        """The pipeline endpoint moves a company to another status."""
        company = make_company(session)
        response = client.put(f"/api/companies/{company.id}/customer-status",
                              json={"customer_status": "Muy interesado"})
        assert response.status_code == 200
        assert response.json()["customer_status"] == "Muy interesado"

    def test_9_detail_includes_contacts(self, client, session):
        """The company detail lists its contacts."""
        company = make_company(session)
        make_contact(session, company, "Marta")
        detail = client.get(f"/api/companies/{company.id}").json()
        assert [c["first_name"] for c in detail["contacts"]] == ["Marta"]

    def test_10_billing_address_defaults_to_the_address(self, client):
        """A company created without billing address bills to its normal address."""
        created = client.post("/api/companies", json={**NEW_COMPANY, "address": "Calle Sol 5, Cádiz"}).json()
        assert created["billing_address"] == "Calle Sol 5, Cádiz"
        other = client.post("/api/companies", json={
            **NEW_COMPANY, "name": "Otro", "address": "Calle Sol 5", "billing_address": "Calle Luna 2"}).json()
        assert other["billing_address"] == "Calle Luna 2"


    def test_11_list_includes_primary_contact(self, client, session):
        """The companies list carries the contact marked as primary, or none."""
        company = make_company(session, "A")
        make_company(session, "B")
        make_contact(session, company, "Ana")
        make_contact(session, company, "Bea", is_primary=True)
        first, second = client.get("/api/companies").json()["items"]
        assert first["primary_contact"]["first_name"] == "Bea"
        assert second["primary_contact"] is None


class TestContacts:
    """Tests for /api/contacts."""

    def test_0_create_update_delete(self, client, session):
        """A contact goes through its whole life cycle."""
        company = make_company(session)
        created = client.post("/api/contacts", json={"company_id": str(company.id), "first_name": "Luis"})
        assert created.status_code == 201
        cid = created.json()["id"]
        assert created.json()["company"]["name"] == company.name
        updated = client.patch(f"/api/contacts/{cid}", json={"position": "Chef"})
        assert updated.json()["position"] == "Chef"
        assert client.delete(f"/api/contacts/{cid}").status_code == 204
        assert client.get(f"/api/contacts/{cid}").status_code == 404

    def test_1_unknown_company_is_404(self, client):
        """Creating a contact in a company that does not exist fails."""
        response = client.post("/api/contacts", json={"company_id": str(uuid.uuid4()), "first_name": "X"})
        assert response.status_code == 404

    def test_2_only_one_primary_contact(self, client, session):
        """Marking a contact as primary unmarks the previous one."""
        company = make_company(session)
        first = make_contact(session, company, "Ana", is_primary=True)
        client.post("/api/contacts", json={"company_id": str(company.id), "first_name": "Bea", "is_primary": True})
        assert client.get(f"/api/contacts/{first.id}").json()["is_primary"] is False

    def test_3_list_by_company_and_search(self, client, session):
        """Listing can be limited to one company and searched by name."""
        a, b = make_company(session, "A"), make_company(session, "B")
        make_contact(session, a, "Ana")
        make_contact(session, b, "Bruno")
        by_company = client.get("/api/contacts", params={"company_id": str(a.id)}).json()
        assert [c["first_name"] for c in by_company["items"]] == ["Ana"]
        by_search = client.get("/api/contacts", params={"search": "brun"}).json()
        assert [c["first_name"] for c in by_search["items"]] == ["Bruno"]
        nested = client.get(f"/api/companies/{b.id}/contacts").json()
        assert [c["first_name"] for c in nested] == ["Bruno"]

    def test_3b_search_by_full_name(self, client, session):
        """First and last name can be typed together, with or without accents."""
        company = make_company(session)
        make_contact(session, company, "Ana", last_name="García")
        make_contact(session, company, "Ana", last_name="Ruiz")
        found = client.get("/api/contacts", params={"search": "ana garcia"}).json()["items"]
        assert [c["last_name"] for c in found] == ["García"]

    def test_4_delete_detaches_interactions(self, client, session):
        """Deleting a contact keeps its interactions, without contact."""
        from tests.utils.factories import make_interaction
        company = make_company(session)
        contact = make_contact(session, company)
        interaction = make_interaction(session, company, contact_id=contact.id)
        assert client.delete(f"/api/contacts/{contact.id}").status_code == 204
        assert client.get(f"/api/interactions/{interaction.id}").json()["contact"] is None


class TestContactStatuses:
    """Tests for the commercial status: it belongs to the company, or to a private customer."""

    def test_0_company_contact_shows_the_company_status(self, client, session):
        """A contact of a company has no status of its own: it shows the company's one."""
        company = make_company(session, customer_status="Interesado")
        body = client.post("/api/contacts", json={"company_id": str(company.id), "first_name": "Ana"}).json()
        assert body["customer_status"] == "Interesado"
        client.put(f"/api/companies/{company.id}/customer-status", json={"customer_status": "Cliente"})
        assert client.get(f"/api/contacts/{body['id']}").json()["customer_status"] == "Cliente"

    def test_1_status_sent_for_a_contact_only_fills_an_empty_company(self, client, session):
        """A status given to a company contact goes to a company without one, and never overwrites it."""
        empty = make_company(session, "A", customer_status=None)
        client.post("/api/contacts", json={"company_id": str(empty.id), "first_name": "Ana", "supplier_status": "Activo"})
        assert client.get(f"/api/companies/{empty.id}").json()["supplier_status"] == "Activo"
        known = make_company(session, "B", customer_status="Interesado")
        bea = make_contact(session, known, "Bea")
        client.patch(f"/api/contacts/{bea.id}", json={"customer_status": "Perdido"})
        assert client.get(f"/api/companies/{known.id}").json()["customer_status"] == "Interesado"
        session.expire_all()
        assert session.get(m.Contact, bea.id).customer_status is None

    def test_2_company_change_reaches_contacts(self, client, session):
        """Editing the company status changes what its contacts show."""
        company = make_company(session)
        contact = make_contact(session, company)
        client.patch(f"/api/companies/{company.id}", json={"supplier_status": "Inactivo"})
        assert client.get(f"/api/contacts/{contact.id}").json()["supplier_status"] == "Inactivo"

    def test_3_moving_a_contact_takes_the_new_company_status(self, client, session):
        """A contact moved to another company shows the new company's status, which does not change."""
        old = make_company(session, "A", customer_status="Perdido")
        new = make_company(session, "B", customer_status="Cliente")
        contact = make_contact(session, old)
        body = client.patch(f"/api/contacts/{contact.id}", json={
            "company_id": str(new.id), "customer_status": "Perdido"}).json()
        assert body["customer_status"] == "Cliente"
        assert client.get(f"/api/companies/{new.id}").json()["customer_status"] == "Cliente"

    def test_4_sections(self, client, session):
        """Each section lists company contacts, private people or suppliers."""
        client_company = make_company(session, "A")
        supplier = make_company(session, "B", roles=["Proveedor"])
        make_contact(session, client_company, "Ana")
        make_contact(session, supplier, "Bruno")
        client.post("/api/contacts", json={"first_name": "Carla"})
        client.post("/api/contacts", json={"first_name": "Dario", "supplier_status": "Activo"})
        names = lambda section: [c["first_name"] for c in client.get(
            "/api/contacts", params={"section": section}).json()["items"]]
        assert names("empresas") == ["Ana"]
        assert names("particulares") == ["Carla"]
        assert names("proveedores") == ["Bruno", "Dario"]

    def test_5_private_customer_has_its_own_status(self, client, session):
        """A contact that leaves its company keeps the company's status as its own; later changes are its own."""
        company = make_company(session, customer_status="Interesado")
        contact = make_contact(session, company)
        body = client.patch(f"/api/contacts/{contact.id}", json={"company_id": None}).json()
        assert body["customer_status"] == "Interesado"
        client.put(f"/api/contacts/{contact.id}/customer-status", json={"customer_status": "Cliente"})
        assert client.get(f"/api/contacts/{contact.id}").json()["customer_status"] == "Cliente"
        assert client.get(f"/api/companies/{company.id}").json()["customer_status"] == "Interesado"

    def test_6_company_contact_cannot_be_moved_alone(self, client, session):
        """The pipeline endpoint of contacts is only for private customers."""
        contact = make_contact(session, make_company(session))
        response = client.put(f"/api/contacts/{contact.id}/customer-status", json={"customer_status": "Cliente"})
        assert response.status_code == 409

    def test_7_fiscal_data_of_a_private_customer(self, client, session):
        """A private customer can keep a DNI/NIE and a billing address."""
        body = client.post("/api/contacts", json={
            "first_name": "Lola", "tax_id": "12345678Z", "billing_address": "Calle Luna 2, Tarifa"}).json()
        assert (body["tax_id"], body["billing_address"]) == ("12345678Z", "Calle Luna 2, Tarifa")


class TestStatusHistory:
    """Tests for the history of commercial statuses."""

    def test_0_company_changes_are_recorded_newest_first(self, client, session):
        """Creating a company with a status and moving it leave one entry each, with the author."""
        created = client.post("/api/companies", json={**NEW_COMPANY, "customer_status": "Contactado"}).json()
        client.put(f"/api/companies/{created['id']}/customer-status", json={"customer_status": "Interesado"})
        client.put(f"/api/companies/{created['id']}/customer-status", json={"customer_status": "Interesado"})
        history = client.get(f"/api/companies/{created['id']}").json()["status_changes"]
        assert [(h["old_value"], h["new_value"]) for h in history] == [("Contactado", "Interesado"), (None, "Contactado")]
        assert history[0]["created_by"] == "laura@example.com"

    def test_1_private_customer_changes_are_recorded(self, client, session):
        """The status of a private customer is recorded too."""
        contact = client.post("/api/contacts", json={"first_name": "Lola", "customer_status": "Contactado"}).json()
        client.put(f"/api/contacts/{contact['id']}/customer-status", json={"customer_status": "Cliente"})
        rows = session.scalars(select(m.StatusChange).where(m.StatusChange.contact_id == uuid.UUID(contact["id"]))).all()
        assert sorted((r.old_value or "", r.new_value) for r in rows) == [("", "Contactado"), ("Contactado", "Cliente")]


class TestPipeline:
    """Tests for GET /api/pipeline."""

    def test_0_companies_leads_and_private_customers(self, client, session):
        """Customers, leads without the customer role and private customers with a status are listed."""
        make_company(session, "Cliente sin estado", customer_status=None)
        make_company(session, "Lead", roles=["Proveedor"], customer_status="Contactado")
        make_company(session, "Solo proveedor", roles=["Proveedor"], customer_status=None)
        client.post("/api/contacts", json={"first_name": "Lola", "customer_status": "Interesado"})
        client.post("/api/contacts", json={"first_name": "Sin estado"})
        cards = {(c["kind"], c["name"], c["customer_status"]) for c in client.get("/api/pipeline").json()}
        assert cards == {("empresa", "Cliente sin estado", "Contactado"), ("empresa", "Lead", "Contactado"),
                         ("particular", "Lola", "Interesado")}

    def test_0b_companies_to_contact(self, client, session):
        """A company nobody has talked to yet keeps its own status in the pipeline, the list and the dashboard."""
        created = client.post("/api/companies", json={**NEW_COMPANY, "customer_status": "Por contactar"})
        assert created.status_code == 201, created.text
        assert [c["customer_status"] for c in client.get("/api/pipeline").json()] == ["Por contactar"]
        assert client.get("/api/companies", params={"customer_status": "Por contactar"}).json()["total"] == 1
        assert client.get("/api/dashboard").json()["customers_by_status"][0] == {"customer_status": "Por contactar", "count": 1}

    def test_1_kind_filter(self, client, session):
        """`kind` keeps only companies or only private customers."""
        make_company(session, "Bar Sol")
        client.post("/api/contacts", json={"first_name": "Lola", "customer_status": "Interesado"})
        assert [c["name"] for c in client.get("/api/pipeline", params={"kind": "particular"}).json()] == ["Lola"]
        assert [c["name"] for c in client.get("/api/pipeline", params={"kind": "empresa"}).json()] == ["Bar Sol"]
