"""A fake Supabase + voice memos API for testing el_setero_manolo_app.notas.export_memos without network."""

import json

import httpx


class FakeMemoApi:
    """Answers the login and voice memo requests of el_setero_manolo_app.notas.export_memos and records what it receives."""

    def __init__(self, pending: list[dict], token: str = "test-token", login_status: int = 200):
        self.pending = pending
        self.token = token
        self.login_status = login_status
        self.requests: list[httpx.Request] = []
        self.marked_ids: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        """Return the canned response for one request."""
        self.requests.append(request)
        path = request.url.path
        if path.endswith("/auth/v1/token"):
            if self.login_status != 200:
                return httpx.Response(self.login_status, json={"error": "invalid_grant"})
            return httpx.Response(200, json={"access_token": self.token})
        if request.headers.get("Authorization") != f"Bearer {self.token}":
            return httpx.Response(401)
        if request.method == "GET" and path.endswith("/api/voice-memos"):
            page = int(request.url.params["page"])
            size = int(request.url.params["page_size"])
            items = self.pending[(page - 1) * size: page * size]
            return httpx.Response(200, json={
                "items": items, "total": len(self.pending), "page": page, "page_size": size,
            })
        if request.method == "POST" and path.endswith("/api/voice-memos/mark-exported"):
            self.marked_ids = json.loads(request.content)["ids"]
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    def transport(self) -> httpx.MockTransport:
        """Return the transport to plug into httpx.Client."""
        return httpx.MockTransport(self.handler)


def make_memo(index: int, transcript: str = "una idea") -> dict:
    """Return a memo dict as the API lists it; a higher index is a later recording."""
    return {
        "id": f"00000000-0000-0000-0000-{index:012d}",
        "recorded_at": f"2026-11-1{index}T09:00:00",
        "transcript": f"{transcript} {index}",
        "export_status": "pendiente",
        "exported_at": None,
        "created_by": "laura@example.com",
    }


def plug(monkeypatch, api: FakeMemoApi) -> None:
    """Make every httpx.Client of el_setero_manolo_app.notas.export_memos talk to `api` instead of the network."""
    from el_setero_manolo_app.notas import export_memos

    real_client = httpx.Client
    monkeypatch.setattr(export_memos.httpx, "Client", lambda **kw: real_client(transport=api.transport(), **kw))
