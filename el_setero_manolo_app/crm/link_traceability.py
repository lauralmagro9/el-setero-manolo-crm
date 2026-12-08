"""Exceptional fix: make an issued VDA receipt the traceability document of a REAGP receipt.

For a sale invoiced twice (a VDA receipt to the individual, then a REAGP receipt without traceability to
the company, same total). Without --apply it only shows what would change.

    python -m el_setero_manolo_app.crm.link_traceability VDA2026-0012 A-0007
    python -m el_setero_manolo_app.crm.link_traceability VDA2026-0012 A-0007 --apply
"""

import argparse

from .. import models as m
from ..db import get_session
from ..logging_config import setup_logging
from .services import deletion
from .services import invoices as svc
from .services.errors import ConflictError


def main(argv: list[str] | None = None) -> None:
    """Link the two documents given; commit only with --apply, then delete the ticket's former order."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("ticket", help="Número del recibo VDA (el documento de trazabilidad)")
    parser.add_argument("receipt", help="Número del recibo REAGP emitido sin trazabilidad")
    parser.add_argument("--apply", action="store_true", help="Guardar los cambios (por defecto solo se muestran)")
    args = parser.parse_args(argv)
    setup_logging()
    with get_session() as session:
        changes, former_order = svc.link_traceability(session, args.ticket, args.receipt)
        for change in changes:
            print(f"- {change}")
        if former_order is not None:
            print(f"- Se borra el pedido anterior ({former_order})")
        if not args.apply:
            session.rollback()
            print("Simulación: no se ha guardado nada. Repite con --apply para aplicarlo.")
            return
        session.commit()
        print("Guardado.")
        if former_order is not None:
            try:
                deletion.delete_record(session, m.Order, former_order)
                print("Pedido anterior borrado.")
            except ConflictError as error:
                print(f"El pedido anterior se conserva: {error}")


if __name__ == "__main__":
    main()
