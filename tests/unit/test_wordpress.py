"""Tests for el_setero_manolo_app.blog.wordpress (WordPress is simulated)."""

from datetime import datetime

import pytest

from el_setero_manolo_app.blog.wordpress import WordPress, match_category, normalize_filename
from el_setero_manolo_app.config import settings
from el_setero_manolo_app.utils import ExportError

from tests.utils.blog_api import FakeWordPress


class TestNormalizeFilename:
    """Tests for normalize_filename."""

    def test_0_lowercases_and_replaces_separators(self):
        """Spaces and underscores become hyphens and the extension is lower-cased."""
        assert normalize_filename("Seta Bonita_1.JPG") == "seta-bonita-1.jpg"

    def test_1_drops_other_characters(self):
        """Characters WordPress would not keep are removed."""
        assert normalize_filename("¡Níscalo!.png") == "nscalo.png"


class TestMatchCategory:
    """Tests for match_category."""

    def test_0_ignores_case_and_spaces(self):
        """The category is found whatever its capitalisation."""
        assert match_category(" setas ", {"Setas": 5}) == 5

    def test_1_unknown_or_empty_is_none(self):
        """A missing category gives None."""
        assert match_category("Otra", {"Setas": 5}) is None
        assert match_category("", {"Setas": 5}) is None
        assert match_category(None, {"Setas": 5}) is None


class TestWordPress:
    """Tests for the WordPress client."""

    def test_0_missing_credentials_raise(self, article_env, monkeypatch):
        """Without user and password the client refuses to start."""
        monkeypatch.setitem(settings.wordpress.as_dict(), "user", "")
        with pytest.raises(ExportError):
            WordPress(settings)

    def test_1_categories_and_posts(self, article_env):
        """Categories map name to id and posts give title and url."""
        wp = FakeWordPress().wordpress()
        assert wp.get_categories() == {"Setas": 5, "Recetas": 7}
        assert wp.get_published_posts() == [{"id": 1, "title": "Los boletus", "url": "https://blog.example.com/boletus/"}]

    def test_2_existing_image_is_reused(self, article_env):
        """An image with the same file name already in the library is not uploaded again."""
        fake = FakeWordPress(existing_media=[{"id": 42, "source_url": "https://blog.example.com/up/seta-bonita.jpg"}])
        assert fake.wordpress().upload_image(b"x", "image/jpeg", "Seta Bonita.jpg") == 42
        assert fake.uploads == []

    def test_3_new_image_is_uploaded(self, article_env):
        """A new image is uploaded with its normalised file name and its id returned."""
        fake = FakeWordPress()
        assert fake.wordpress().upload_image(b"x", "image/jpeg", "Seta Bonita.jpg", alt_text="Seta") == 77
        assert "seta-bonita.jpg" in fake.uploads[0]

    def test_4_create_post_uses_configured_status(self, article_env, monkeypatch):
        """The post is created with [wordpress] post_status and returns its id and link."""
        monkeypatch.setitem(settings.wordpress.as_dict(), "post_status", "draft")
        fake = FakeWordPress()
        post_id, link = fake.wordpress().create_post(title="T", content="<p>c</p>", date=datetime(2026, 11, 17, 9, 0))
        assert (post_id, link) == (301, "https://blog.example.com/?p=301")
        assert fake.posts[0]["status"] == "draft"

    def test_5_http_error_is_an_export_error(self, article_env):
        """A WordPress failure surfaces as ExportError."""
        wp = FakeWordPress(post_status_code=500).wordpress()
        with pytest.raises(ExportError):
            wp.create_post(title="T", content="c", date=datetime(2026, 11, 17))

    def test_6_get_post_returns_the_raw_text(self, article_env):
        """A post is read with its editable HTML, title, link and meta description."""
        post = FakeWordPress().wordpress().get_post(1)
        assert post == {"id": 1, "title": "Los boletus", "url": "https://blog.example.com/boletus/",
                        "content": "<p>Texto publicado</p>", "metadescription": "Descripción publicada"}

    def test_7_update_post_sends_only_what_changes(self, article_env):
        """Updating a post sends the new text and leaves out the title and description when not given."""
        fake = FakeWordPress()
        assert fake.wordpress().update_post(1, content="<p>Nuevo</p>") == (1, "https://blog.example.com/boletus/")
        assert fake.updates[1] == {"content": "<p>Nuevo</p>"}

    def test_8_update_post_sets_title_and_description(self, article_env):
        """A new title and meta description are sent with the text, never the status."""
        fake = FakeWordPress()
        fake.wordpress().update_post(1, content="<p>N</p>", title="Otro", metadescription="Desc")
        assert fake.updates[1] == {"content": "<p>N</p>", "title": "Otro", "meta": {"_yoast_wpseo_metadesc": "Desc"}}
        assert "status" not in fake.updates[1]

    def test_9_get_media_url(self, article_env):
        """The public URL of an uploaded image is read from the media library."""
        assert FakeWordPress().wordpress().get_media_url(77) == "https://blog.example.com/up/seta-bonita.jpg"
