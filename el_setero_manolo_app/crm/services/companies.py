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
from .errors import ConflictError, NotFoundError

logger = logging.getLogger(__name__)

# Fields a company shares with all its contacts
STATUS_FIELDS = ("customer_status", "supplier_status")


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


def update_company(session: Session, company_id: uuid.UUID, data: s.CompanyUpdate) -> m.Company:
    """Apply the fields sent in `data` to a company."""
    company = get_company(session, company_id)
    changes = data.model_dump(mode="json", exclude_unset=True)
    changed_statuses = [f for f in STATUS_FIELDS if f in changes and changes[f] != getattr(company, f)]
    for key, value in changes.items():
        setattr(company, key, value)
    _copy_to_contacts(company, changed_statuses)
    _save(session, "CIF/NIF")
    return get_company(session, company_id)


def set_customer_status(
    session: Session, company_id: uuid.UUID, status: e.CustomerStatus | None
) -> m.Company:
    """Move a company along the customer pipeline."""
    company = get_company(session, company_id)
    company.customer_status = status
    _copy_to_contacts(company, ["customer_status"])
    session.commit()
    return company


def _copy_to_contacts(company: m.Company, fields: list[str]) -> None:
    """Give every contact of `company` the company's value of each status in `fields`."""
    for contact in company.contacts:
        for field in fields:
            setattr(contact, field, getattr(company, field))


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


def _sync_statuses(session: Session, contact: m.Contact, edited: list[str], joined: bool) -> None:
    """Keep the statuses of a contact and its company equal.

    A status set on the contact (`edited`) goes to the company and to all its contacts. When the
    contact has just `joined` a company, an empty status takes the company's one instead.
    """
    if not contact.company_id:
        return
    company = get_company(session, contact.company_id)
    session.refresh(company, ["contacts"])
    pushed = [f for f in edited if not (joined and getattr(contact, f) is None)]
    for field in pushed:
        setattr(company, field, getattr(contact, field))
    if joined:
        for field in set(STATUS_FIELDS) - set(pushed):
            setattr(contact, field, getattr(company, field))
    _copy_to_contacts(company, pushed)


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
    session.add(contact)
    session.flush()
    _sync_statuses(session, contact, [f for f in STATUS_FIELDS if getattr(data, f) is not None], joined=True)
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
    joined = "company_id" in changes and changes["company_id"] != contact.company_id
    edited = [f for f in STATUS_FIELDS if f in changes and changes[f] != getattr(contact, f)]
    for key, value in changes.items():
        setattr(contact, key, value)
    session.flush()
    _sync_statuses(session, contact, edited, joined)
    if contact.is_primary and contact.company_id:
        _unset_other_primaries(session, contact.company_id, keep=contact.id)
    session.commit()
    session.refresh(contact)
    return contact


def delete_contact(session: Session, contact_id: uuid.UUID) -> None:
    """Soft-delete a contact; the interactions and orders that mention it are kept without contact."""
    deletion.delete_record(session, m.Contact, contact_id)
