"""Shared pytest fixtures."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from el_setero_manolo_app import models as m
from el_setero_manolo_app.crm.api import auth
from el_setero_manolo_app.crm.api.app import create_app
from el_setero_manolo_app.config import settings
from el_setero_manolo_app.db import get_engine, get_session
from el_setero_manolo_app.security import secure_public_schema, secure_workspace_schema
from el_setero_manolo_app.crm.services import transcription
from el_setero_manolo_app.crm.views import create_views, drop_views

from tests.utils.auth import generate_key, make_token
from tests.utils.blog_api import WP_BASE
from tests.utils.database import drop_all_tables, ensure_database
from tests.utils.llm import ScriptedLLM


def pytest_configure(config):
    """Abort the whole run when APP_ENVIRONMENT is the protected one (prod): tests wipe databases."""
    if settings.app.environment == settings.app.protected_environment:
        pytest.exit(
            f"Tests are blocked when APP_ENVIRONMENT={settings.app.environment!r}; "
            "run them with APP_ENVIRONMENT=dev",
            returncode=2,
        )


def pytest_collection_modifyitems(config, items):
    """List the e2e tests everywhere but skip them unless they were selected on purpose.

    They empty the app database, so running the whole suite (or "Run all" in the test explorer)
    must not trigger them: use `-m e2e`, the tests/e2e path or a single test's node id.
    """
    markexpr = config.getoption("markexpr") or ""
    args = [str(arg) for arg in config.args]
    skip_e2e = not ("e2e" in markexpr or any("e2e" in arg for arg in args))
    # The llm tests call the real model (tokens, network): same rule, `-m llm` or the tests/dev path
    skip_llm = not ("llm" in markexpr or any("dev" in arg.replace("\\", "/").split("/") for arg in args))
    for item in items:
        if skip_e2e and "e2e" in item.keywords:
            item.add_marker(pytest.mark.skip(
                reason="e2e wipes the database: run it with `pytest -m e2e` or select it explicitly"))
        if skip_llm and "llm" in item.keywords:
            item.add_marker(pytest.mark.skip(
                reason="calls the real model: run it with `pytest -m llm` or `pytest tests/dev`"))


@pytest.fixture
def engine():
    """Yield an engine on the test database with all tables and views, and clean it afterwards."""
    # Never the app database: drop_all would remove its tables and leave alembic_version at head
    ensure_database(settings.database.url)
    engine = get_engine(settings.database.url)
    # Start from a clean slate even if a previous run was interrupted
    with engine.begin() as conn:
        drop_views(conn)
    drop_all_tables(engine, m.Base.metadata)
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{settings.workspace.schema}"'))
    m.Base.metadata.create_all(engine)
    with engine.begin() as conn:
        create_views(conn)
        secure_public_schema(conn)
        secure_workspace_schema(conn)
    yield engine
    with engine.begin() as conn:
        drop_views(conn)
    drop_all_tables(engine, m.Base.metadata)
    engine.dispose()


@pytest.fixture
def session(engine):
    """Yield a session on the test database."""
    with get_session(engine) as s:
        yield s


@pytest.fixture
def signing_key(monkeypatch):
    """Return a throw-away EC key and make the API trust it instead of Supabase's keys."""
    key = generate_key()
    monkeypatch.setattr(auth, "get_signing_key", lambda token, algorithm: key.public_key())
    return key


@pytest.fixture
def anonymous_client(engine, signing_key):
    """Return a test client of the API that sends no token."""
    return TestClient(create_app(engine))


@pytest.fixture
def client(anonymous_client, signing_key):
    """Return a test client of the API authenticated as laura@example.com."""
    anonymous_client.headers["Authorization"] = f"Bearer {make_token(signing_key)}"
    return anonymous_client


@pytest.fixture
def fake_transcription(monkeypatch):
    """Replace the Groq call with a stub; return the list of calls it receives."""
    calls = []

    def fake(data, mime_type):
        calls.append((data, mime_type))
        return "Pide tres kilos de boletus para mañana"

    monkeypatch.setattr(transcription, "transcribe_audio", fake)
    return calls


@pytest.fixture
def issuer(monkeypatch):
    """Configure the seller's data that invoices print."""
    data = settings.issuer.as_dict()
    monkeypatch.setitem(data, "name", "Manuel Test Titular")
    monkeypatch.setitem(data, "tax_id", "VDA00000000X")
    monkeypatch.setitem(data, "address", "Parauta (España)")
    monkeypatch.setitem(data, "home_address", "Calle Prueba 1, Cádiz")


@pytest.fixture
def consent_not_required(monkeypatch):
    """Let active communication preferences be saved without consent."""
    monkeypatch.setitem(settings.communications.as_dict(), "require_consent", False)


@pytest.fixture
def email_enabled(monkeypatch):
    """Turn invoice emailing on with a configured recipient."""
    data = settings.email.as_dict()
    monkeypatch.setitem(data, "enabled", True)
    monkeypatch.setitem(data, "invoice_recipient", "facturas@example.com")


@pytest.fixture
def sent_emails(monkeypatch):
    """Replace the SMTP sender with a stub; return the list of emails it receives."""
    from el_setero_manolo_app.crm.services import invoices

    sent = []
    monkeypatch.setattr(invoices, "send_email", lambda **kwargs: sent.append(kwargs))
    return sent


@pytest.fixture
def unsent_invoice(monkeypatch):
    """Make send_invoice find a pending invoice without using the database."""
    from types import SimpleNamespace

    from el_setero_manolo_app import enums as e
    from el_setero_manolo_app.crm.services import invoices

    invoice = SimpleNamespace(invoice_number="VDA2026-0001", email_status=e.EmailStatus.PENDING)
    monkeypatch.setattr(invoices, "get_invoice", lambda session, invoice_id: invoice)
    return invoice


@pytest.fixture
def toml_file(tmp_path):
    """Return the path of a small settings.toml written in a temporary folder."""
    SETTINGS_TOML = """
        [app]
        environment = "dev"
        allowed_environments = ["dev", "prod"]

        [database]
        url = "sqlite:///default.db"

        [services]
        groq_api = "from-toml"
        timeout = 30
        debug = false
        tags = ["a"]
    """
    path = tmp_path / "settings.toml"
    path.write_text(SETTINGS_TOML, encoding="utf8")
    return path


@pytest.fixture
def scripted_llm():
    """Return the ScriptedLLM class: build one with the replies the agent should receive."""
    return ScriptedLLM


@pytest.fixture(autouse=True)
def no_real_api_keys(request, monkeypatch):
    """Blank the Groq keys of .env so no test can reach the real API by accident.

    The tests marked `llm` are the only ones meant to call the real model, so they keep the key.
    """
    if request.node.get_closest_marker("llm"):
        return
    monkeypatch.setitem(settings.agents.as_dict(), "api_key", "")
    monkeypatch.setitem(settings.transcription.as_dict(), "api_key", "")


@pytest.fixture
def groq_key(monkeypatch):
    """Pretend the Groq keys are configured (no call is ever made: the agents get a scripted model)."""
    monkeypatch.setitem(settings.agents.as_dict(), "api_key", "test-key")
    monkeypatch.setitem(settings.transcription.as_dict(), "api_key", "test-key")


@pytest.fixture
def no_retry_wait(monkeypatch):
    """Retry without waiting between attempts (3 attempts), recording the waits in the returned list."""
    from el_setero_manolo_app import utils

    waits: list[float] = []
    monkeypatch.setattr(utils.time, "sleep", waits.append)
    monkeypatch.setitem(settings.http_retry.as_dict(), "attempts", 3)
    monkeypatch.setitem(settings.http_retry.as_dict(), "wait_seconds", 5)
    return waits


@pytest.fixture
def memo_env(monkeypatch, tmp_path):
    """Configure the memo export credentials and send its files to a temporary folder (returned)."""
    monkeypatch.setitem(settings.supabase.as_dict(), "anon_key", "anon")
    monkeypatch.setitem(settings.supabase.as_dict(), "username", "laura@example.com")
    monkeypatch.setitem(settings.supabase.as_dict(), "password", "secret")
    monkeypatch.setitem(settings.memo_export.as_dict(), "output_dir", str(tmp_path / "inbox"))
    return tmp_path / "inbox"


@pytest.fixture
def note_agent_env(monkeypatch, tmp_path):
    """Configure the notes agent CLI credentials and send its files to a temporary folder (returned)."""
    monkeypatch.setitem(settings.supabase.as_dict(), "anon_key", "anon")
    monkeypatch.setitem(settings.supabase.as_dict(), "username", "laura@example.com")
    monkeypatch.setitem(settings.supabase.as_dict(), "password", "secret")
    monkeypatch.setitem(settings.note_agent_client.as_dict(), "output_dir", str(tmp_path / "notes"))
    return tmp_path / "notes"


@pytest.fixture
def article_env(monkeypatch, tmp_path):
    """Configure the article export and WordPress credentials and send the files to a temporary folder (returned)."""
    monkeypatch.setitem(settings.supabase.as_dict(), "anon_key", "anon")
    monkeypatch.setitem(settings.supabase.as_dict(), "username", "laura@example.com")
    monkeypatch.setitem(settings.supabase.as_dict(), "password", "secret")
    monkeypatch.setitem(settings.article_export.as_dict(), "output_dir", str(tmp_path / "articles"))
    monkeypatch.setitem(settings.wordpress.as_dict(), "api_url", WP_BASE)
    monkeypatch.setitem(settings.wordpress.as_dict(), "user", "user")
    monkeypatch.setitem(settings.wordpress.as_dict(), "password", "pass")
    return tmp_path / "articles"
