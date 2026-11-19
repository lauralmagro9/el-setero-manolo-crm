"""Tests for the voice memos endpoints (Groq is always simulated)."""

import uuid

from sqlalchemy import func, select

from el_setero_manolo_app import models as m
from el_setero_manolo_app.crm.services import transcription
from el_setero_manolo_app.crm.services.errors import TranscriptionError

AUDIO = b"\x1aE\xdf\xa3 fake webm bytes"


def upload(client, content=AUDIO, content_type="audio/webm;codecs=opus"):
    """POST an audio file to the voice memos endpoint."""
    return client.post("/api/voice-memos", files={"audio": ("nota.webm", content, content_type)})


def count(session, model) -> int:
    """Return how many rows of `model` the database holds."""
    return session.scalar(select(func.count()).select_from(model))


class TestUploadVoiceMemo:
    """Tests for POST /api/voice-memos."""

    def test_0_success_creates_pending_memo(self, client, session, fake_transcription):
        """The transcript is stored in a memo pending export, attributed to the user."""
        response = upload(client)
        assert response.status_code == 201
        body = response.json()
        assert body["transcript"] == "Pide tres kilos de boletus para mañana"
        assert body["export_status"] == "pendiente"
        assert body["exported_at"] is None
        assert body["created_by"] == "laura@example.com"
        assert fake_transcription == [(AUDIO, "audio/webm")]
        assert count(session, m.VoiceMemo) == 1

    def test_1_it_is_not_a_crm_interaction(self, client, session, fake_transcription):
        """A memo never creates an interaction nor wakes the order agent."""
        upload(client)
        assert count(session, m.Interaction) == 0
        assert count(session, m.AgentExecution) == 0

    def test_2_groq_failure_returns_502_and_creates_nothing(self, client, session, monkeypatch):
        """If the transcription fails no memo is created, so the client can retry."""
        def boom(data, mime_type):
            raise TranscriptionError("fallo")

        monkeypatch.setattr(transcription, "transcribe_audio", boom)
        assert upload(client).status_code == 502
        assert count(session, m.VoiceMemo) == 0

    def test_3_disallowed_mime_type(self, client, session, fake_transcription):
        """Files that are not audio are rejected with 415 before calling Groq."""
        assert upload(client, content_type="application/pdf").status_code == 415
        assert fake_transcription == []

    def test_4_too_large(self, client, fake_transcription, monkeypatch):
        """Audio over voice_notes.max_size_mb is rejected with 413."""
        from el_setero_manolo_app.config import settings
        monkeypatch.setitem(settings.voice_notes.as_dict(), "max_size_mb", 0.001)
        assert upload(client, content=b"x" * 2000).status_code == 413
        assert fake_transcription == []

    def test_5_empty_file(self, client, fake_transcription):
        """An empty file is rejected with 422."""
        assert upload(client, content=b"").status_code == 422

    def test_6_requires_authentication(self, anonymous_client, fake_transcription):
        """Without a token the endpoint answers 401."""
        assert upload(anonymous_client).status_code == 401


class TestListAndExport:
    """Tests for listing memos and marking them as exported."""

    def test_0_list_filters_by_export_status(self, client, fake_transcription):
        """Only pending memos are returned with ?export_status=pendiente."""
        first = upload(client).json()
        second = upload(client).json()
        client.post("/api/voice-memos/mark-exported", json={"ids": [first["id"]]})
        pending = client.get("/api/voice-memos", params={"export_status": "pendiente"}).json()
        assert [memo["id"] for memo in pending["items"]] == [second["id"]]
        assert client.get("/api/voice-memos").json()["total"] == 2

    def test_1_mark_exported_sets_status_and_date(self, client, fake_transcription):
        """Marked memos become 'exportada' with their export date."""
        memo = upload(client).json()
        response = client.post("/api/voice-memos/mark-exported", json={"ids": [memo["id"]]})
        assert response.status_code == 200
        assert response.json()[0]["export_status"] == "exportada"
        assert response.json()[0]["exported_at"] is not None

    def test_2_mark_exported_is_idempotent(self, client, fake_transcription):
        """Marking twice keeps the first export date."""
        memo = upload(client).json()
        first = client.post("/api/voice-memos/mark-exported", json={"ids": [memo["id"]]}).json()
        again = client.post("/api/voice-memos/mark-exported", json={"ids": [memo["id"]]})
        assert again.status_code == 200
        assert again.json()[0]["exported_at"] == first[0]["exported_at"]

    def test_3_unknown_id_changes_nothing(self, client, fake_transcription):
        """One unknown id gives 404 and none of the memos is marked."""
        memo = upload(client).json()
        response = client.post(
            "/api/voice-memos/mark-exported", json={"ids": [memo["id"], str(uuid.uuid4())]}
        )
        assert response.status_code == 404
        pending = client.get("/api/voice-memos", params={"export_status": "pendiente"}).json()
        assert pending["total"] == 1

    def test_4_empty_id_list_is_rejected(self, client):
        """At least one id is required."""
        assert client.post("/api/voice-memos/mark-exported", json={"ids": []}).status_code == 422


class TestListByDay:
    """Tests for the recorded_from / recorded_before filters (today's and older notes)."""

    def test_0_today_and_older_never_overlap(self, client, fake_transcription):
        """A note recorded now is in "from today" and not in "before today"."""
        from datetime import date

        upload(client)
        today = date.today()
        assert client.get("/api/voice-memos", params={"recorded_from": today}).json()["total"] == 1
        assert client.get("/api/voice-memos", params={"recorded_before": today}).json()["total"] == 0

    def test_1_older_notes_are_found_the_next_day(self, client, fake_transcription):
        """Looking from tomorrow, today's note is an older one."""
        from datetime import date, timedelta

        upload(client)
        tomorrow = date.today() + timedelta(days=1)
        assert client.get("/api/voice-memos", params={"recorded_before": tomorrow}).json()["total"] == 1
        assert client.get("/api/voice-memos", params={"recorded_from": tomorrow}).json()["total"] == 0


class TestDeleteVoiceMemo:
    """Tests for DELETE /api/voice-memos/{id}."""

    def test_0_soft_delete_hides_the_memo(self, client, session, fake_transcription):
        """A deleted memo leaves the listing but stays in the table."""
        memo = upload(client).json()
        assert client.delete(f"/api/voice-memos/{memo['id']}").status_code == 204
        assert client.get("/api/voice-memos").json()["total"] == 0
        assert count(session, m.VoiceMemo) == 0
        rows = session.scalars(
            select(m.VoiceMemo).execution_options(include_deleted=True)
        ).all()
        assert len(rows) == 1 and rows[0].deleted_at is not None

    def test_1_unknown_id_is_404(self, client):
        """Deleting a memo that does not exist answers 404."""
        assert client.delete(f"/api/voice-memos/{uuid.uuid4()}").status_code == 404
