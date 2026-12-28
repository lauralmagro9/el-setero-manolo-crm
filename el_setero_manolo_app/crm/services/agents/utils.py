"""Helpers shared by the agents."""

import difflib
import re
import unicodedata
from datetime import date, timedelta
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import select
from sqlalchemy.orm import Session

from .... import models as m
from ....audit import reset_actor, set_actor
from ....config import settings


CONTAINED_MANY_WORDS = 0.97  # candidate of several words found whole inside the query
CONTAINED_ONE_WORD = 0.9  # single-word candidate found inside the query
WORD_MATCH_FACTOR = 0.95  # a match on one word of a longer name counts a little less than a full match
MIN_WORD_LENGTH = 4  # shorter queries are too ambiguous to be matched word by word
SCORE_TIE_MARGIN = 0.05  # candidates this close to the best one are considered equally good
WEEKDAYS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def normalize_text(value: str | None) -> str:
    """Lower-case `value`, drop accents and punctuation, and collapse spaces ("Frutería  Ñu" -> "fruteria nu")."""
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def match_score(query: str, candidate: str | None) -> float:
    """Return how well `candidate` matches `query` (0-1), ignoring case and accents.

    1.0 is an exact match, 0.95 means every word of the query appears in the candidate
    ("alberto" in "alberto garcia"), anything else is the fuzzy similarity of the two texts.
    """
    a, b = normalize_text(query), normalize_text(candidate)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if set(a.split()) <= set(b.split()):
        return 0.95
    # The candidate is named inside a longer query ("marta del bar y" contains "bar y"): a name made of
    # several words is stronger evidence than a single first name
    if set(b.split()) <= set(a.split()):
        return CONTAINED_MANY_WORDS if len(b.split()) > 1 else CONTAINED_ONE_WORD
    whole = difflib.SequenceMatcher(None, a, b).ratio()
    # A misspelt word of the query against each word of the candidate ("rebosuelos" ~ "rebozuelos frescos")
    words = max((difflib.SequenceMatcher(None, a, word).ratio() for word in b.split()), default=0.0)
    return max(whole, words * WORD_MATCH_FACTOR if len(a) >= MIN_WORD_LENGTH else 0.0)


@contextmanager
def system_actor() -> Iterator[None]:
    """Record everything written inside the block as done by the default actor (not by a user)."""
    token = set_actor(None)
    try:
        yield
    finally:
        reset_actor(token)


def calendar_hint(today: date, days: int) -> str:
    """Return one line per day from today on ("viernes 2026-11-13"), so a model need not do date arithmetic."""
    return "\n".join(
        f"- {WEEKDAYS[d.weekday()]} {d.isoformat()}" for d in (today + timedelta(n) for n in range(days))
    )



def top_tier(candidates: list[dict]) -> list[dict]:
    """Return the candidates whose score is within SCORE_TIE_MARGIN of the best one (best first)."""
    if not candidates:
        return []
    return [c for c in candidates if c["score"] >= candidates[0]["score"] - SCORE_TIE_MARGIN]


def rank_candidates(scored: list[dict]) -> list[dict]:
    """Keep the candidates above agents.match_cutoff, best first, limited to agents.max_candidates."""
    cfg = settings.agents
    kept = [c for c in scored if c["score"] >= cfg.match_cutoff]
    kept.sort(key=lambda c: -c["score"])
    return kept[: cfg.max_candidates]


def find_customers(session: Session, name: str) -> dict:
    """Fuzzy search of `name` over company contacts (person or company name) and companies.

    Return {"candidates": [...], "ambiguous": bool}; each candidate has contact_id, contact_name,
    company_id, company_name and score. Private customers are left out: an agent never guesses one.
    """
    scored = []
    contacts = session.scalars(select(m.Contact).where(m.Contact.company_id.is_not(None))).unique().all()
    for contact in contacts:
        full_name = f"{contact.first_name} {contact.last_name or ''}".strip()
        score = max(match_score(name, full_name), match_score(name, contact.first_name),
                    match_score(name, contact.company.name))
        scored.append({
            "contact_id": str(contact.id), "contact_name": full_name,
            "company_id": str(contact.company_id), "company_name": contact.company.name,
            "score": round(score, 2),
        })
    with_contacts = {c.company_id for c in contacts}
    for company in session.scalars(select(m.Company)).unique().all():
        if company.id in with_contacts:
            continue  # already offered through its contacts
        scored.append({
            "contact_id": None, "contact_name": None, "company_id": str(company.id),
            "company_name": company.name, "score": round(match_score(name, company.name), 2),
        })
    candidates = rank_candidates(scored)
    top = top_tier(candidates)
    ambiguous = (
        len({c["company_id"] for c in top}) > 1
        or len({c["contact_id"] for c in top if c["contact_id"]}) > 1
    )
    return {"candidates": candidates, "ambiguous": ambiguous}


def find_products(session: Session, name: str) -> dict:
    """Fuzzy search of `name` over the active products (name, species and aliases).

    Of the products that share their name, those whose species or description was said leave out the rest.
    """
    scored, said, named = [], set(normalize_text(name).split()), set()
    for product in session.scalars(select(m.Product).where(m.Product.is_active)):
        names = [product.name, product.species, *(product.aliases or [])]
        # "trufa melanosporum" tells apart two products called "Trufa"
        names += [f"{product.name} {extra}" for extra in (product.species, product.description) if extra]
        if said <= set(normalize_text(product.label).split()):
            named.add(str(product.id))
        scored.append({
            "product_id": str(product.id), "name": product.name, "label": product.label, "unit": product.base_unit,
            "score": round(max(match_score(name, n) for n in names), 2),
        })
    precise = {c["name"] for c in scored if c["product_id"] in named}
    candidates = rank_candidates([c for c in scored if c["product_id"] in named or c["name"] not in precise])
    return {"candidates": candidates, "ambiguous": len(top_tier(candidates)) > 1}
