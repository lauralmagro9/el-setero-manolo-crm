"""A fake Supabase + notes agent API for testing el_setero_manolo_app.crm.note_agent_cli without network."""

import json

import httpx


class FakeNoteAgentApi:
    """Answers the login and notes agent requests of the CLI and records what it receives."""

    def __init__(self, notes: list[dict] | None = None, token: str = "test-token", tool_status: int = 200):
        self.notes = notes or []
        self.token = token
        self.tool_status = tool_status
        self.requests: list[httpx.Request] = []
        self.logins = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        """Return the canned response for one request."""
        self.requests.append(request)
        path = request.url.path
        if path.endswith("/auth/v1/token"):
            self.logins += 1
            return httpx.Response(200, json={"access_token": self.token})
        if request.headers.get("Authorization") != f"Bearer {self.token}":
            return httpx.Response(401)
        if path.endswith("/api/note-agent/claim"):
            return httpx.Response(200, json={"released_stale": 0, "notes": self.notes})
        if path.endswith("/api/note-agent/tools"):
            return httpx.Response(200, json=[{"name": "find_customer"}])
        if "/tools/" in path:
            if self.tool_status != 200:
                return httpx.Response(self.tool_status, json={"detail": "Esta ejecución ya ha terminado"})
            body = json.loads(request.content)
            return httpx.Response(200, json={"echo": body})
        if path.endswith("/finish") or path.endswith("/release"):
            return httpx.Response(200, json={"processing_status": "procesada"})
        return httpx.Response(404)

    def transport(self) -> httpx.MockTransport:
        """Return the transport to plug into httpx.Client."""
        return httpx.MockTransport(self.handler)

    def last_json(self) -> dict:
        """Return the JSON body of the last request."""
        return json.loads(self.requests[-1].content)


def make_claimed_note(index: int = 1) -> dict:
    """Return a claimed note as the API sends it."""
    return {"execution_id": f"00000000-0000-0000-0000-{index:012d}", "transcript": f"nota {index}"}


def plug(monkeypatch, api: FakeNoteAgentApi) -> None:
    """Make every httpx.Client of the notes agent CLI talk to `api` instead of the network."""
    from el_setero_manolo_app.crm import note_agent_cli

    real_client = httpx.Client
    monkeypatch.setattr(note_agent_cli.httpx, "Client", lambda **kw: real_client(transport=api.transport(), **kw))
