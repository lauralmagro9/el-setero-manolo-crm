"""Load the sample customers, products, orders and voice notes of sample_notes.json into a TEST database.

    DATABASE_URL=postgresql+psycopg://...@127.0.0.1:54322/setero_agent_eval python -m tests.dev.note_agent.load_samples

It is for trying the notes agent (ideally with `claim --dry-run`) and comparing what it does with the
`expected` tools of each note. It refuses any database that is not local, and any that already has companies.
"""

import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select

from el_setero_manolo_app import models as m
from el_setero_manolo_app.config import settings
from el_setero_manolo_app.db import get_session

SAMPLES = Path(__file__).with_name("sample_notes.json")
LOCAL_HOSTS = ("127.0.0.1", "localhost")


def load(session, data: dict) -> int:
    """Insert the sample data and return how many voice notes were created."""
    products = {}
    for item in data["products"]:
        product = m.Product(name=item["name"], species=item["species"], aliases=item["aliases"], format="Fresco",
                            tax_rate=Decimal("0.10"), target_net_margin=Decimal("0.30"))
        session.add(product)
        products[item["name"]] = product
    companies = {}
    for item in data["customers"]:
        company = m.Company(name=item["name"], roles=["Cliente"], type=item["type"], city=item["city"],
                            customer_status=item["status"])
        company.contacts = [m.Contact(first_name=name) for name in item["contacts"]]
        session.add(company)
        session.flush()
        for topic, text in item.get("facts", []):
            session.add(m.CompanyFact(company_id=company.id, topic=topic, text=text, seen_at=datetime.now()))
        companies[item["name"]] = company
    session.flush()
    for item in data["open_orders"]:
        order = m.Order(company_id=companies[item["customer"]].id, requested_at=datetime.now(), status=item["status"])
        order.items = [m.OrderItem(product_id=products[name].id, quantity=Decimal(qty), unit="kg") for name, qty in item["lines"]]
        session.add(order)
    for note in data["notes"]:
        session.add(m.Interaction(occurred_at=datetime.now(), type="Otro", source="nota_de_voz", transcript=note["transcript"],
                                  processing_status="pendiente", external_id=f"sample:{note['id']}"))
    session.commit()
    return len(data["notes"])


def main() -> None:
    """Load the samples into the database of DATABASE_URL after checking it is a local, empty one."""
    url = settings.database.url
    if not any(host in url for host in LOCAL_HOSTS):
        raise SystemExit("Solo se cargan muestras en una base de datos local")
    session = get_session()
    if session.scalar(select(func.count()).select_from(m.Company)):
        raise SystemExit("La base de datos ya tiene empresas: usa una vacía para las pruebas")
    count = load(session, json.loads(SAMPLES.read_text(encoding="utf-8")))
    print(f"{count} notas de ejemplo cargadas")


if __name__ == "__main__":
    main()
