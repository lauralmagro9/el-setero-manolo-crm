"""Business logic for companies and their contacts."""

import logging
import uuid

from sqlalchemy import Select, and_, cast, func, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from ... import enums as e
from ... import models as m
from ... import schemas as s
from ...utils import paginate
from . import deletion
from .errors import ConflictError, InvalidReferenceError, NotFoundError

logger = logging.getLogger(__name__)

# Commercial statuses: they belong to the company, or to the contact when it is a private customer
STATUS_FIELDS = m.STATUS_FIELDS


def list_companies(
    session: Session,
    *,
    search: str | None = None,
    role: e.Role | None = None,
    company_type: e.CompanyType | None = None,
    customer_status: e.CustomerStatus | None = None,
    city: str | None = None,
    page: int = 1,
    page_size: int = 25,
):
    """Return (companies, total) matching the filters, ordered by name."""
    query = select(m.Company).order_by(func.lower(m.Company.name), m.Company.id)
    if search:
        like = f"%{search.strip()}%"
        query = query.where(or_(
            m.Company.name.ilike(like), m.Company.city.ilike(like),
            m.Company.tax_id.ilike(like), m.Company.phone.ilike(like),
        ))
    if role:
        query = query.where(cast(m.Company.roles, JSONB).contains([role.value]))
    if company_type:
        query = query.where(cast(m.Company.type, JSONB).contains([company_type.value]))
    if customer_status:
        query = query.where(m.Company.customer_status == customer_status)
    if city:
        query = query.where(m.Company.city.ilike(city.strip()))
    return paginate(session, query.options(selectinload(m.Company.contacts)), page, page_size)


def get_company(session: Session, company_id: uuid.UUID) -> m.Company:
    """Return a company with its contacts or raise NotFoundError."""
    company = session.scalar(
        select(m.Company).where(m.Company.id == company_id).options(selectinload(m.Company.contacts))
    )
    if company is None:
        raise NotFoundError("Empresa no encontrada")
    return company


def _save(session: Session, what: str) -> None:
    """Commit, turning a uniqueness violation into ConflictError."""
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ConflictError(f"{what} duplicado") from exc


def create_company(session: Session, data: s.CompanyIn) -> m.Company:
    """Create a company."""
    company = m.Company(**data.model_dump(mode="json"))
    session.add(company)
    _save(session, "CIF/NIF")
    logger.info("Company created: %s (%s)", company.name, company.id)
    return get_company(session, company.id)


def create_pending_company(
    session: Session,
    *,
    name: str,
    company_types: list[e.CompanyType] | None = None,
    city: str | None = None,
    address: str | None = None,
    phone: str | None = None,
    customer_status: e.CustomerStatus = e.CustomerStatus.CONTACTED,
) -> m.Company:
    """Create a customer found in a voice note with only what the note says, marked for review.

    Unlike `create_company` the address and the type may be missing: the user completes them when
    confirming it.
    """
    name = (name or "").strip()
    if not name:
        raise InvalidReferenceError("La empresa necesita un nombre")
    company = m.Company(
        name=name, roles=[e.Role.CUSTOMER.value], type=[t.value for t in company_types or []],
        city=city, address=address, phone=phone, customer_status=customer_status, pending_review=True,
    )
    session.add(company)
    _save(session, "CIF/NIF")
    logger.info("Company created for review: %s (%s)", company.name, company.id)
    return get_company(session, company.id)


def confirm_reviewed(session: Session, model: type[m.Company] | type[m.Contact], record_id: uuid.UUID) -> None:
    """Mark a company or contact created by the agent as checked by the user."""
    record = session.get(model, record_id)
    if record is None:
        raise NotFoundError("Registro no encontrado")
    record.pending_review = False
    session.commit()


def update_company(session: Session, company_id: uuid.UUID, data: s.CompanyUpdate) -> m.Company:
    """Apply the fields sent in `data` to a company."""
    company = get_company(session, company_id)
    changes = data.model_dump(mode="json", exclude_unset=True)
    for key, value in changes.items():
        setattr(company, key, value)
    _save(session, "CIF/NIF")
    return get_company(session, company_id)


def set_customer_status(
    session: Session, company_id: uuid.UUID, status: e.CustomerStatus | None
) -> m.Company:
    """Move a company along the customer pipeline."""
    company = get_company(session, company_id)
    company.customer_status = status
    session.commit()
    return company


def list_pipeline(session: Session, kind: str | None = None) -> list[s.PipelineCard]:
    """Companies and private customers with a customer status, plus customers still without one.

    `kind` "empresa" or "particular" keeps only one of them. Leads count even before the company
    has the role Cliente: having a customer status is enough.
    """
    cards: list[s.PipelineCard] = []
    if kind in (None, "empresa"):
        companies = session.scalars(
            select(m.Company).where(or_(
                m.Company.customer_status.is_not(None),
                cast(m.Company.roles, JSONB).contains([e.Role.CUSTOMER.value]),
            )).order_by(func.lower(m.Company.name))
        ).unique()
        cards += [
            s.PipelineCard(kind="empresa", id=c.id, name=c.name, city=c.city, phone=c.phone,
                           customer_status=c.customer_status or e.CustomerStatus.CONTACTED)
            for c in companies
        ]
    if kind in (None, "particular"):
        contacts = session.scalars(
            select(m.Contact).where(m.Contact.company_id.is_(None), m.Contact.customer_status.is_not(None))
            .order_by(func.lower(m.Contact.first_name))
        ).unique()
        cards += [
            s.PipelineCard(kind="particular", id=c.id, name=f"{c.first_name} {c.last_name or ''}".strip(),
                           phone=c.phone, customer_status=c.customer_status)
            for c in contacts
        ]
    return cards


# --------------------------------------------------------------------- Contacts


def _in_section(section: e.ContactSection):
    """SQL condition selecting the contacts listed in a section of the contacts page."""
    private = m.Contact.company_id.is_(None)
    supplier = m.Contact.supplier_status.is_not(None)
    if section == e.ContactSection.PRIVATE:
        # A private person who is only a supplier is listed with the suppliers
        return and_(private, or_(m.Contact.supplier_status.is_(None), m.Contact.customer_status.is_not(None)))
    role = e.Role.SUPPLIER if section == e.ContactSection.SUPPLIERS else e.Role.CUSTOMER
    of_company = m.Contact.company.has(cast(m.Company.roles, JSONB).contains([role.value]))
    if section == e.ContactSection.SUPPLIERS:
        return or_(of_company, and_(private, supplier))
    return of_company


def _place_statuses(session: Session, contact: m.Contact, left: m.Company | None) -> None:
    """Keep the commercial status where it belongs after creating or editing a contact.

    A contact of a company has no status of its own: one it brings is given to the company when the
    company has none yet (nothing already known about the company is overwritten), then cleared.
    A contact that `left` a company to become a private customer starts with that company's status.
    """
    if contact.company_id:
        company = get_company(session, contact.company_id)
        for field in STATUS_FIELDS:
            if getattr(contact, field) is not None and getattr(company, field) is None:
                setattr(company, field, getattr(contact, field))
            setattr(contact, field, None)
    elif left is not None:
        for field in STATUS_FIELDS:
            if getattr(contact, field) is None:
                setattr(contact, field, getattr(left, field))


def set_contact_status(session: Session, contact_id: uuid.UUID, status: e.CustomerStatus | None) -> m.Contact:
    """Move a private customer along the customer pipeline (a company's contact follows its company)."""
    contact = get_contact(session, contact_id)
    if contact.company_id:
        raise ConflictError("El estado de este contacto es el de su empresa: cámbialo en la empresa")
    contact.customer_status = status
    session.commit()
    return contact


def list_contacts(
    session: Session,
    *,
    company_id: uuid.UUID | None = None,
    section: e.ContactSection | None = None,
    search: str | None = None,
    page: int = 1,
    page_size: int = 25,
):
    """Return (contacts, total), optionally of one company, ordered by name."""
    query = select(m.Contact).order_by(func.lower(m.Contact.first_name), m.Contact.id)
    if company_id:
        query = query.where(m.Contact.company_id == company_id)
    if section:
        query = query.where(_in_section(section))
    if search:
        like = f"%{search.strip()}%"
        query = query.where(or_(
            m.Contact.first_name.ilike(like), m.Contact.last_name.ilike(like),
            m.Contact.phone.ilike(like), m.Contact.email.ilike(like),
        ))
    return paginate(session, query, page, page_size)


def get_contact(session: Session, contact_id: uuid.UUID) -> m.Contact:
    """Return a contact or raise NotFoundError."""
    contact = session.get(m.Contact, contact_id)
    if contact is None:
        raise NotFoundError("Contacto no encontrado")
    return contact


def _unset_other_primaries(session: Session, company_id: uuid.UUID, keep: uuid.UUID | None) -> None:
    """Make sure a company has a single primary contact."""
    for other in session.scalars(
        select(m.Contact).where(m.Contact.company_id == company_id, m.Contact.is_primary)
    ).unique():
        if other.id != keep:
            other.is_primary = False


def create_contact(session: Session, data: s.ContactIn) -> m.Contact:
    """Create a contact, in an existing company or without one (private customer)."""
    if data.company_id:
        get_company(session, data.company_id)
    contact = m.Contact(**data.model_dump())
    # Statuses are placed before anything is written (a company contact cannot be saved with them)
    with session.no_autoflush:
        _place_statuses(session, contact, left=None)
    session.add(contact)
    session.flush()
    if contact.is_primary and contact.company_id:
        _unset_other_primaries(session, contact.company_id, keep=contact.id)
    session.commit()
    return get_contact(session, contact.id)


def update_contact(session: Session, contact_id: uuid.UUID, data: s.ContactUpdate) -> m.Contact:
    """Apply the fields sent in `data` to a contact."""
    contact = get_contact(session, contact_id)
    changes = data.model_dump(exclude_unset=True)
    if changes.get("company_id"):
        get_company(session, changes["company_id"])
    left = contact.company if "company_id" in changes and changes["company_id"] != contact.company_id else None
    with session.no_autoflush:
        for key, value in changes.items():
            setattr(contact, key, value)
        _place_statuses(session, contact, left)
    session.flush()
    if contact.is_primary and contact.company_id:
        _unset_other_primaries(session, contact.company_id, keep=contact.id)
    session.commit()
    session.refresh(contact)
    return contact


def delete_contact(session: Session, contact_id: uuid.UUID) -> None:
    """Soft-delete a contact; the interactions and orders that mention it are kept without contact."""
    deletion.delete_record(session, m.Contact, contact_id)
