"""Tests for turning invoice emailing off with [email] enabled."""

import pytest

from el_setero_manolo_app import enums as e
from el_setero_manolo_app.config import settings
from el_setero_manolo_app.crm.services import invoices


class TestEmailEnabled:
    """Tests for [email] enabled."""

    def test_0_nothing_is_sent_when_disabled(self, sent_emails, unsent_invoice, monkeypatch):
        """With email disabled no email leaves and the invoice stays pending."""
        monkeypatch.setitem(settings.email.as_dict(), "enabled", False)
        result = invoices.send_invoice(None, None)
        assert result.email_status == e.EmailStatus.PENDING
        assert sent_emails == []

    @pytest.mark.parametrize("enabled", [True, False])
    def test_1_the_form_config_reports_it(self, enabled, monkeypatch):
        """The frontend learns from the config whether to disable the send buttons."""
        monkeypatch.setitem(settings.email.as_dict(), "enabled", enabled)
        assert invoices.get_config().email_enabled is enabled
