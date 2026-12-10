"""Tests for the "Lo que hay que saber" block of a company."""

import pytest

from el_setero_manolo_app.crm.services import company_facts as facts_svc
from el_setero_manolo_app.crm.services.errors import InvalidReferenceError

from tests.utils.factories import make_company


class TestAddFact:
    """Tests for company_facts.add_fact."""

    def test_0_same_topic_written_differently_is_reused(self, session):
        """A topic already used in another company keeps its spelling ("reparto" -> "Reparto")."""
        one, other = make_company(session, "A"), make_company(session, "B")
        facts_svc.add_fact(session, one.id, "Reparto", "Martes")
        fact = facts_svc.add_fact(session, other.id, "  repárto ", "Jueves")
        assert fact.topic == "Reparto"

    def test_1_new_topics_are_allowed(self, session):
        """A topic no other company has is created as given."""
        company = make_company(session)
        fact = facts_svc.add_fact(session, company.id, "Carta de temporada", "Cambian en octubre y marzo")
        assert fact.topic == "Carta de temporada"
        assert "Carta de temporada" in facts_svc.known_topics(session)

    def test_2_positions_follow_each_other_within_a_topic(self, session):
        """Facts of the same topic are placed one after the other."""
        company = make_company(session)
        first = facts_svc.add_fact(session, company.id, "Preferencias", "Shiitake")
        second = facts_svc.add_fact(session, company.id, "Preferencias", "Sin bandejas")
        assert (first.position, second.position) == (0, 1)

    def test_3_empty_text_is_refused(self, session):
        """A fact needs some text."""
        with pytest.raises(InvalidReferenceError):
            facts_svc.add_fact(session, make_company(session).id, "Pago", "  ")

    def test_4_agent_facts_are_new_until_seen(self, session):
        """A fact written by the agent shows as new until the user sees the company; a manual one does not."""
        company = make_company(session)
        agent = facts_svc.add_fact(session, company.id, "Pago", "Bizum", created_by_agent=True)
        manual = facts_svc.add_fact(session, company.id, "Pago", "Al entregar")
        assert agent.seen_at is None and manual.seen_at is not None
        assert facts_svc.mark_seen(session, company.id) == 1


class TestReplaceFact:
    """Tests for company_facts.replace_fact and archive_fact."""

    def test_0_old_fact_is_archived_and_linked(self, session):
        """Replacing keeps the topic and place, archives the old fact and points it to the new one."""
        company = make_company(session)
        old = facts_svc.add_fact(session, company.id, "Reparto", "Martes antes de las 11")
        new = facts_svc.replace_fact(session, old.id, "Jueves por la mañana (los martes cierran)")
        assert (new.topic, new.position) == ("Reparto", old.position)
        assert old.archived_at is not None and old.replaced_by_id == new.id
        assert [f.text for f in facts_svc.list_facts(session, company.id)] == [new.text]
        assert len(facts_svc.list_facts(session, company.id, include_archived=True)) == 2

    def test_1_archived_fact_cannot_be_replaced(self, session):
        """Only active facts can be replaced."""
        company = make_company(session)
        fact = facts_svc.archive_fact(session, facts_svc.add_fact(session, company.id, "Pago", "Bizum").id)
        with pytest.raises(InvalidReferenceError):
            facts_svc.replace_fact(session, fact.id, "Efectivo")
