"""Tests for el_setero_manolo_app.utils (HTTP calls are simulated)."""

import httpx
import pytest

from el_setero_manolo_app.config import settings
from el_setero_manolo_app.utils import check_allowed, request_with_retry

from tests.utils.scripted_client import make_client


class TestRequestWithRetry:
    """Tests for request_with_retry."""

    def test_0_retries_after_a_timeout(self, no_retry_wait):
        """A timeout is retried and the next answer is returned."""
        client, calls = make_client([httpx.ReadTimeout("timed out"), httpx.Response(200)])
        response = request_with_retry(settings, client, "GET", "http://api/x")
        assert response.status_code == 200
        assert len(calls) == 2
        assert no_retry_wait == [5]

    def test_1_wait_grows_with_each_attempt(self, no_retry_wait):
        """The wait is multiplied by the attempt number."""
        client, _ = make_client([httpx.ReadTimeout("t"), httpx.ConnectError("c"), httpx.Response(200)])
        request_with_retry(settings, client, "GET", "http://api/x")
        assert no_retry_wait == [5, 10]

    def test_2_gives_up_after_the_configured_attempts(self, no_retry_wait):
        """When every attempt times out the last error is raised."""
        client, calls = make_client([httpx.ReadTimeout("t")] * 3)
        with pytest.raises(httpx.ReadTimeout):
            request_with_retry(settings, client, "GET", "http://api/x")
        assert len(calls) == 3

    def test_3_http_errors_are_not_retried(self, no_retry_wait):
        """An error status is returned at once, without retrying."""
        client, calls = make_client([httpx.Response(500), httpx.Response(200)])
        assert request_with_retry(settings, client, "GET", "http://api/x").status_code == 500
        assert len(calls) == 1
        assert no_retry_wait == []


class TestCheckAllowed:
    """Tests for check_allowed."""

    def test_0_returns_the_configured_spelling(self):
        """The match ignores case and surrounding spaces and returns the option as written."""
        assert check_allowed("  setas ", ["Setas", "Trufa"], "Familia") == "Setas"

    def test_1_unknown_value_names_the_options(self):
        """An unknown value raises ValueError listing the options."""
        with pytest.raises(ValueError, match="Setas, Trufa"):
            check_allowed("Frutas", ["Setas", "Trufa"], "Familia")
