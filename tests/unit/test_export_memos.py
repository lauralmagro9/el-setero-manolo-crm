"""Tests for el_setero_manolo_app.notas.export_memos (the API and Supabase are simulated)."""

import json
from datetime import date

import httpx
import pytest

from el_setero_manolo_app.notas import export_memos
from el_setero_manolo_app.config import settings

from tests.utils.memo_api import FakeMemoApi, make_memo, plug


class TestPull:
    """Tests for pull."""

    def test_0_writes_pending_memos_sorted(self, monkeypatch, memo_env):
        """The file holds id, date and transcript of every pending memo, oldest first."""
        api = FakeMemoApi([make_memo(3), make_memo(1)])
        plug(monkeypatch, api)
        path = export_memos.pull(settings, today=date(2026, 11, 16))
        assert path == memo_env / "2026-11-16.json"
        memos = json.loads(path.read_text(encoding="utf-8"))["memos"]
        assert [memo["transcript"] for memo in memos] == ["una idea 1", "una idea 3"]
        assert set(memos[0]) == {"id", "recorded_at", "transcript"}

    def test_1_nothing_pending_writes_no_file(self, monkeypatch, memo_env):
        """With no pending memos pull returns None and creates nothing."""
        plug(monkeypatch, FakeMemoApi([]))
        assert export_memos.pull(settings) is None
        assert not memo_env.exists()

    def test_2_reads_every_page(self, monkeypatch, memo_env):
        """More memos than one page holds are all downloaded."""
        monkeypatch.setitem(settings.api.as_dict(), "max_page_size", 2)
        api = FakeMemoApi([make_memo(i) for i in range(1, 6)])
        plug(monkeypatch, api)
        path = export_memos.pull(settings, today=date(2026, 11, 16))
        assert len(json.loads(path.read_text(encoding="utf-8"))["memos"]) == 5

    def test_3_failed_login_raises(self, monkeypatch, memo_env):
        """A rejected login stops the export with a clear error."""
        plug(monkeypatch, FakeMemoApi([make_memo(1)], login_status=400))
        with pytest.raises(export_memos.ExportError):
            export_memos.pull(settings)

    def test_4_missing_credentials_raises(self, monkeypatch, memo_env):
        """Without credentials in the environment no request is sent."""
        monkeypatch.setitem(settings.supabase.as_dict(), "password", "")
        api = FakeMemoApi([make_memo(1)])
        plug(monkeypatch, api)
        with pytest.raises(export_memos.ExportError):
            export_memos.pull(settings)
        assert api.requests == []


class TestAck:
    """Tests for ack."""

    def test_0_marks_ids_and_moves_the_file(self, monkeypatch, memo_env):
        """The ids of the file are sent to the API and the file goes to done/."""
        api = FakeMemoApi([make_memo(1), make_memo(2)])
        plug(monkeypatch, api)
        path = export_memos.pull(settings, today=date(2026, 11, 16))
        assert export_memos.ack(path, settings) == 2
        assert api.marked_ids == [make_memo(1)["id"], make_memo(2)["id"]]
        assert not path.exists()
        assert (memo_env / "done" / "2026-11-16.json").exists()

    def test_1_api_failure_keeps_the_file(self, monkeypatch, memo_env):
        """If the API refuses, the file stays so the ack can be retried."""
        api = FakeMemoApi([make_memo(1)])
        plug(monkeypatch, api)
        path = export_memos.pull(settings, today=date(2026, 11, 16))
        monkeypatch.setattr(api, "handler", lambda request: httpx.Response(500))
        with pytest.raises(export_memos.ExportError):
            export_memos.ack(path, settings)
        assert path.exists()
