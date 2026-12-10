"""Tests for el_setero_manolo_app.crm.note_agent_cli (the API and Supabase are simulated)."""

import json

import pytest

from el_setero_manolo_app.config import settings
from el_setero_manolo_app.crm import note_agent_cli

from tests.utils.note_agent_api import FakeNoteAgentApi, make_claimed_note, plug


class TestClaim:
    """Tests for claim."""

    def test_0_writes_the_claimed_notes(self, monkeypatch, note_agent_env):
        """The claimed notes are written to a JSON file in the output folder."""
        plug(monkeypatch, FakeNoteAgentApi([make_claimed_note(1), make_claimed_note(2)]))
        path = note_agent_cli.claim(settings, limit=2)
        assert path.parent == note_agent_env
        notes = json.loads(path.read_text(encoding="utf-8"))["notes"]
        assert [n["transcript"] for n in notes] == ["nota 1", "nota 2"]

    def test_1_nothing_pending_writes_no_file(self, monkeypatch, note_agent_env):
        """With no notes claim returns None and writes only the token cache."""
        plug(monkeypatch, FakeNoteAgentApi([]))
        assert note_agent_cli.claim(settings) is None
        assert [p.name for p in note_agent_env.iterdir()] == [note_agent_cli.TOKEN_FILE]

    def test_2_dry_run_is_sent(self, monkeypatch, note_agent_env):
        """--dry-run reaches the API as a query parameter."""
        api = FakeNoteAgentApi([])
        plug(monkeypatch, api)
        note_agent_cli.claim(settings, dry_run=True)
        assert api.requests[-1].url.params["dry_run"] == "true"


class TestTool:
    """Tests for tool, finish and the token cache."""

    def test_0_input_and_reasoning_are_sent(self, monkeypatch, note_agent_env):
        """A tool call sends its input and reasoning to the execution's URL."""
        api = FakeNoteAgentApi()
        plug(monkeypatch, api)
        result = note_agent_cli.tool(settings, "exec-1", "find_customer", {"text": "Casa Pepe"}, "La nota lo nombra")
        assert result["echo"] == {"input": {"text": "Casa Pepe"}, "reasoning": "La nota lo nombra"}
        assert api.requests[-1].url.path.endswith("/api/note-agent/executions/exec-1/tools/find_customer")

    def test_1_login_is_cached_between_calls(self, monkeypatch, note_agent_env):
        """Several commands log in only once."""
        api = FakeNoteAgentApi()
        plug(monkeypatch, api)
        note_agent_cli.tool(settings, "exec-1", "find_product", {"text": "boletus"})
        note_agent_cli.finish(settings, "exec-1", "Hecho")
        assert api.logins == 1

    def test_2_refused_run_raises(self, monkeypatch, note_agent_env):
        """A finished execution (HTTP 409) stops with the API's explanation."""
        plug(monkeypatch, FakeNoteAgentApi(tool_status=409))
        with pytest.raises(note_agent_cli.ExportError, match="ya ha terminado"):
            note_agent_cli.tool(settings, "exec-1", "find_product", {"text": "boletus"})


class TestMain:
    """Tests for the command line."""

    def test_0_tool_prints_json(self, monkeypatch, note_agent_env, capsys):
        """`tool` reads --input and prints the answer as JSON."""
        plug(monkeypatch, FakeNoteAgentApi())
        note_agent_cli.main(["tool", "exec-1", "find_customer", "--input", '{"text": "Peña"}'])
        assert json.loads(capsys.readouterr().out)["echo"]["input"] == {"text": "Peña"}

    def test_1_bad_input_stops_without_calling(self, monkeypatch, note_agent_env):
        """An --input that is not a JSON object ends with an error and no request."""
        api = FakeNoteAgentApi()
        plug(monkeypatch, api)
        with pytest.raises(SystemExit, match="JSON"):
            note_agent_cli.main(["tool", "exec-1", "find_customer", "--input", "[1, 2]"])
        assert api.requests == []
