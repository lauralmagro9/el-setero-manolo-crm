"""Tests for the blog article endpoints (Groq is always simulated)."""

import uuid

from sqlalchemy import select

from el_setero_manolo_app import models as m
from el_setero_manolo_app.config import settings
from el_setero_manolo_app.crm.services import transcription
from el_setero_manolo_app.crm.services.errors import TranscriptionError

from tests.utils.article_api import AUDIO, PHOTO, add_recording, new_article, put_photo


class TestCreateAndRecord:
    """Tests for creating an article and adding recordings."""

    def test_0_new_article_is_an_empty_draft(self, client):
        """A new article is a draft without recordings or photo, attributed to the user."""
        response = client.post("/api/articles")
        assert response.status_code == 201
        body = response.json()
        assert body["status"] == "borrador"
        assert body["recordings"] == []
        assert body["has_image"] is False

    def test_1_recordings_are_numbered_in_order(self, client, fake_transcription):
        """Each recording is appended after the previous one with its transcript."""
        article = new_article(client)
        add_recording(client, article["id"])
        body = add_recording(client, article["id"]).json()
        assert [r["position"] for r in body["recordings"]] == [1, 2]
        assert body["recordings"][0]["transcript"] == "Pide tres kilos de boletus para mañana"
        assert fake_transcription == [(AUDIO, "audio/webm"), (AUDIO, "audio/webm")]

    def test_2_groq_failure_adds_nothing(self, client, monkeypatch):
        """If the transcription fails the answer is 502 and no recording is created."""
        def boom(data, mime_type):
            raise TranscriptionError("fallo")

        monkeypatch.setattr(transcription, "transcribe_audio", boom)
        article = new_article(client)
        assert add_recording(client, article["id"]).status_code == 502
        assert client.get(f"/api/articles/{article['id']}").json()["recordings"] == []

    def test_3_unknown_article_is_404_without_calling_groq(self, client, fake_transcription):
        """Recording on a missing article answers 404 and never reaches the speech-to-text service."""
        assert add_recording(client, str(uuid.uuid4())).status_code == 404
        assert fake_transcription == []

    def test_4_delete_recording(self, client, fake_transcription):
        """A deleted recording disappears from the article."""
        article = new_article(client)
        recording = add_recording(client, article["id"]).json()["recordings"][0]
        response = client.delete(f"/api/articles/{article['id']}/recordings/{recording['id']}")
        assert response.status_code == 200
        assert response.json()["recordings"] == []

    def test_5_requires_authentication(self, anonymous_client):
        """Without a token the endpoints answer 401."""
        assert anonymous_client.post("/api/articles").status_code == 401


class TestPhoto:
    """Tests for the featured photo."""

    def test_0_photo_can_be_attached_before_any_recording(self, client):
        """A draft with only a photo is valid, and the photo can be downloaded again."""
        article = new_article(client)
        response = put_photo(client, article["id"])
        assert response.status_code == 200
        assert response.json()["has_image"] is True
        assert response.json()["recordings"] == []
        download = client.get(f"/api/articles/{article['id']}/image")
        assert download.content == PHOTO
        assert download.headers["content-type"] == "image/jpeg"

    def test_1_photo_is_replaced_and_removed(self, client):
        """A new upload replaces the photo and DELETE removes it."""
        article = new_article(client)
        put_photo(client, article["id"])
        put_photo(client, article["id"], content=b"other", filename="otra.jpg")
        assert client.get(f"/api/articles/{article['id']}/image").content == b"other"
        assert client.delete(f"/api/articles/{article['id']}/image").json()["has_image"] is False
        assert client.get(f"/api/articles/{article['id']}/image").status_code == 404

    def test_2_disallowed_type(self, client):
        """Files that are not images are rejected with 415."""
        article = new_article(client)
        assert put_photo(client, article["id"], content_type="application/pdf").status_code == 415

    def test_3_too_large(self, client, monkeypatch):
        """A photo over articles.image_max_size_mb is rejected with 413."""
        monkeypatch.setitem(settings.articles.as_dict(), "image_max_size_mb", 0.001)
        article = new_article(client)
        assert put_photo(client, article["id"], content=b"x" * 2000).status_code == 413

    def test_4_empty_file(self, client):
        """An empty photo is rejected with 422."""
        article = new_article(client)
        assert put_photo(client, article["id"], content=b"").status_code == 422

    def test_5_listing_never_carries_the_photo_bytes(self, client):
        """The article JSON only says whether there is a photo."""
        article = new_article(client)
        put_photo(client, article["id"])
        item = client.get("/api/articles").json()["items"][0]
        assert item["has_image"] is True
        assert "image_data" not in item


class TestLifecycle:
    """Tests for finishing, reopening and publishing."""

    def test_0_cannot_finish_without_recordings(self, client):
        """An article with only a photo cannot be finished: 409."""
        article = new_article(client)
        put_photo(client, article["id"])
        assert client.post(f"/api/articles/{article['id']}/finish").status_code == 409

    def test_1_finished_article_is_listed_for_the_daily_task(self, client, fake_transcription):
        """Only finished articles come back with ?article_status=terminado."""
        draft = new_article(client)
        done = new_article(client)
        add_recording(client, done["id"])
        finished = client.post(f"/api/articles/{done['id']}/finish").json()
        assert finished["status"] == "terminado" and finished["finished_at"] is not None
        pending = client.get("/api/articles", params={"article_status": "terminado"}).json()
        assert [a["id"] for a in pending["items"]] == [done["id"]]
        assert client.get("/api/articles").json()["total"] == 2
        assert draft["id"] not in [a["id"] for a in pending["items"]]

    def test_2_finished_article_is_read_only(self, client, fake_transcription):
        """Recordings and photo cannot change once the article is finished."""
        article = new_article(client)
        add_recording(client, article["id"])
        client.post(f"/api/articles/{article['id']}/finish")
        assert add_recording(client, article["id"]).status_code == 409
        assert put_photo(client, article["id"]).status_code == 409

    def test_3_reopen_returns_to_draft(self, client, fake_transcription):
        """A finished article can go back to draft to add more recordings."""
        article = new_article(client)
        add_recording(client, article["id"])
        client.post(f"/api/articles/{article['id']}/finish")
        reopened = client.post(f"/api/articles/{article['id']}/reopen").json()
        assert reopened["status"] == "borrador" and reopened["finished_at"] is None
        assert add_recording(client, article["id"]).status_code == 201

    def test_4_mark_published_stores_the_post_and_drops_the_photo(self, client, session, fake_transcription):
        """Publishing keeps the WordPress id and link and frees the photo bytes."""
        article = new_article(client)
        add_recording(client, article["id"])
        put_photo(client, article["id"])
        client.post(f"/api/articles/{article['id']}/finish")
        response = client.post(
            f"/api/articles/{article['id']}/mark-published",
            json={"wp_post_id": 321, "wp_post_link": "https://elseteromanolo.com/?p=321"},
        )
        body = response.json()
        assert body["status"] == "publicado" and body["wp_post_id"] == 321
        assert body["published_at"] is not None and body["has_image"] is False
        row = session.scalar(select(m.Article).where(m.Article.id == uuid.UUID(article["id"])))
        assert row.image_data is None

    def test_5_mark_published_is_idempotent(self, client, fake_transcription):
        """Reporting the same article again keeps the first WordPress post."""
        article = new_article(client)
        add_recording(client, article["id"])
        client.post(f"/api/articles/{article['id']}/finish")
        payload = {"wp_post_id": 1, "wp_post_link": "https://elseteromanolo.com/?p=1"}
        client.post(f"/api/articles/{article['id']}/mark-published", json=payload)
        again = client.post(
            f"/api/articles/{article['id']}/mark-published", json={**payload, "wp_post_id": 2}
        )
        assert again.status_code == 200 and again.json()["wp_post_id"] == 1

    def test_6_merged_flag_is_stored(self, client, fake_transcription):
        """An article published by merging it into an existing post is flagged as merged."""
        article = new_article(client)
        add_recording(client, article["id"])
        client.post(f"/api/articles/{article['id']}/finish")
        response = client.post(
            f"/api/articles/{article['id']}/mark-published",
            json={"wp_post_id": 7, "wp_post_link": "https://elseteromanolo.com/?p=7", "merged": True},
        )
        assert response.json()["merged"] is True
        assert client.get(f"/api/articles/{article['id']}").json()["merged"] is True

    def test_7_draft_cannot_be_marked_published(self, client):
        """Only finished articles can be published: a draft gives 409."""
        article = new_article(client)
        response = client.post(
            f"/api/articles/{article['id']}/mark-published",
            json={"wp_post_id": 1, "wp_post_link": "https://elseteromanolo.com/?p=1"},
        )
        assert response.status_code == 409


class TestListFilters:
    """Tests for the filters of GET /api/articles (drafts and published tabs)."""

    @staticmethod
    def _publish(client, post_id: int = 1) -> dict:
        """Create an article with one recording and send it all the way to published."""
        article = new_article(client)
        add_recording(client, article["id"])
        client.post(f"/api/articles/{article['id']}/finish")
        return client.post(
            f"/api/articles/{article['id']}/mark-published",
            json={"wp_post_id": post_id, "wp_post_link": f"https://elseteromanolo.com/?p={post_id}"},
        ).json()

    def test_0_several_statuses_can_be_requested(self, client, fake_transcription):
        """Repeating article_status returns drafts and finished articles but not the published ones."""
        draft = new_article(client)
        finished = new_article(client)
        add_recording(client, finished["id"])
        client.post(f"/api/articles/{finished['id']}/finish")
        published = self._publish(client)
        response = client.get("/api/articles", params=[("article_status", "borrador"), ("article_status", "terminado")])
        ids = {a["id"] for a in response.json()["items"]}
        assert ids == {draft["id"], finished["id"]} and published["id"] not in ids

    def test_1_published_date_range(self, client, fake_transcription):
        """published_from and published_to include the days they name."""
        from datetime import date, timedelta

        self._publish(client)
        today, tomorrow, yesterday = date.today(), date.today() + timedelta(days=1), date.today() - timedelta(days=1)
        params = {"article_status": "publicado"}
        assert client.get("/api/articles", params={**params, "published_from": today}).json()["total"] == 1
        assert client.get("/api/articles", params={**params, "published_to": today}).json()["total"] == 1
        assert client.get("/api/articles", params={**params, "published_from": tomorrow}).json()["total"] == 0
        assert client.get("/api/articles", params={**params, "published_to": yesterday}).json()["total"] == 0

    def test_2_search_looks_into_the_recordings(self, client, fake_transcription):
        """Only articles with a recording containing the text are returned, ignoring case."""
        self._publish(client)
        assert client.get("/api/articles", params={"search": "BOLETUS"}).json()["total"] == 1
        assert client.get("/api/articles", params={"search": "trufa"}).json()["total"] == 0


class TestDeleteArticle:
    """Tests for DELETE /api/articles/{id}."""

    def test_0_soft_delete_hides_article_and_recordings(self, client, session, fake_transcription):
        """A deleted article leaves the listing; its recordings are deleted with it."""
        article = new_article(client)
        add_recording(client, article["id"])
        assert client.delete(f"/api/articles/{article['id']}").status_code == 204
        assert client.get("/api/articles").json()["total"] == 0
        assert client.get(f"/api/articles/{article['id']}").status_code == 404
        rows = session.scalars(
            select(m.ArticleRecording).execution_options(include_deleted=True)
        ).all()
        assert len(rows) == 1 and rows[0].deleted_at is not None

    def test_1_unknown_id_is_404(self, client):
        """Deleting an article that does not exist answers 404."""
        assert client.delete(f"/api/articles/{uuid.uuid4()}").status_code == 404
