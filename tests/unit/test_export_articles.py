"""Tests for el_setero_manolo_app.blog.export_articles (the API, Supabase and WordPress are simulated)."""

import json
from datetime import date

import pytest

from el_setero_manolo_app.blog import export_articles
from el_setero_manolo_app.config import settings
from el_setero_manolo_app.utils import ExportError

from tests.utils.blog_api import FakeArticleApi, FakeWordPress, make_article, write_merge, written_article


def write_pulled(
    folder, articles: list[dict], written: list[dict], name: str = "2026-11-17",
    held: list[dict] | None = None, standalone: tuple[str, ...] = (),
):
    """Write a pulled file and the .out.json the task would write for it; return the pulled file's path."""
    folder.mkdir(parents=True, exist_ok=True)
    pulled = {
        "categories": ["Setas"],
        "related_posts": [],
        "articles": [
            {"id": a["id"], "recorded_at": a["recordings"][0]["recorded_at"], "has_image": a["has_image"],
             "standalone": a["id"] in standalone,
             "recordings": [{"position": r["position"], "transcript": r["transcript"]} for r in a["recordings"]]}
            for a in articles
        ],
    }
    path = folder / f"{name}.json"
    path.write_text(json.dumps(pulled), encoding="utf-8")
    output = {"articles": written, **({"held": held} if held is not None else {})}
    (folder / f"{name}.out.json").write_text(json.dumps(output), encoding="utf-8")
    return path


def read_held(folder) -> dict:
    """Return the content of held.json ({} when it does not exist)."""
    path = folder / "held.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


class TestPull:
    """Tests for pull."""

    def test_0_writes_finished_articles_oldest_first(self, monkeypatch, article_env):
        """The file holds the transcripts in order, the categories and the posts offered as internal links."""
        FakeArticleApi([make_article(3), make_article(1, has_image=True)]).plug(monkeypatch)
        path = export_articles.pull(settings, today=date(2026, 11, 17), wordpress=FakeWordPress().wordpress())
        assert path == article_env / "2026-11-17.json"
        body = json.loads(path.read_text(encoding="utf-8"))
        assert [a["recordings"][0]["transcript"] for a in body["articles"]] == ["primer audio 1", "primer audio 3"]
        assert body["articles"][0]["has_image"] is True
        assert body["articles"][0]["recorded_at"] == "2026-11-11T09:10:00"
        assert body["categories"] == ["Recetas", "Setas"]
        assert body["related_posts"] == [{"id": 1, "title": "Los boletus", "url": "https://blog.example.com/boletus/"}]
        assert body["min_words"] == settings.article_export.min_words
        assert body["articles"][0]["word_count"] == 6
        assert body["articles"][0]["standalone"] is False

    def test_1_nothing_finished_writes_no_file(self, monkeypatch, article_env):
        """With no finished articles pull returns None, creates nothing and never calls WordPress."""
        FakeArticleApi([]).plug(monkeypatch)
        wp = FakeWordPress()
        assert export_articles.pull(settings, wordpress=wp.wordpress()) is None
        assert not article_env.exists()
        assert wp.requests == []

    def test_2_reads_every_page(self, monkeypatch, article_env):
        """More articles than one page holds are all downloaded."""
        monkeypatch.setitem(settings.api.as_dict(), "max_page_size", 2)
        FakeArticleApi([make_article(i) for i in range(1, 6)]).plug(monkeypatch)
        path = export_articles.pull(settings, wordpress=FakeWordPress().wordpress())
        assert len(json.loads(path.read_text(encoding="utf-8"))["articles"]) == 5

    def test_3_failed_login_raises(self, monkeypatch, article_env):
        """A rejected login stops the export with a clear error."""
        FakeArticleApi([make_article(1)], login_status=400).plug(monkeypatch)
        with pytest.raises(ExportError):
            export_articles.pull(settings, wordpress=FakeWordPress().wordpress())

    def test_4_missing_wordpress_credentials_raises(self, monkeypatch, article_env):
        """Without WordPress credentials nothing is written."""
        FakeArticleApi([make_article(1)]).plug(monkeypatch)
        monkeypatch.setitem(settings.wordpress.as_dict(), "password", "")
        with pytest.raises(ExportError):
            export_articles.pull(settings)
        assert not article_env.exists()

    def test_5_skips_articles_waiting_for_a_merge(self, monkeypatch, article_env):
        """An article held for a merge the owner has not decided on is not handed to the task again."""
        waiting, other = make_article(1), make_article(2)
        export_articles.save_held(article_env, {waiting["id"]: {"post_id": 1, "reason": "", "proposed_on": "x"}})
        FakeArticleApi([waiting, other]).plug(monkeypatch)
        path = export_articles.pull(settings, wordpress=FakeWordPress().wordpress())
        assert [a["id"] for a in json.loads(path.read_text(encoding="utf-8"))["articles"]] == [other["id"]]

    def test_6_only_waiting_articles_writes_no_file(self, monkeypatch, article_env):
        """When every finished article waits for a merge decision there is nothing to pull."""
        waiting = make_article(1)
        export_articles.save_held(article_env, {waiting["id"]: {"post_id": 1, "reason": "", "proposed_on": "x"}})
        FakeArticleApi([waiting]).plug(monkeypatch)
        assert export_articles.pull(settings, wordpress=FakeWordPress().wordpress()) is None

    def test_7_released_article_is_flagged_standalone(self, monkeypatch, article_env):
        """An article whose merge was rejected comes back flagged to be published on its own."""
        article = make_article(1)
        export_articles.save_held(article_env, {article["id"]: {"post_id": 1, "decision": "standalone"}})
        FakeArticleApi([article]).plug(monkeypatch)
        path = export_articles.pull(settings, wordpress=FakeWordPress().wordpress())
        assert json.loads(path.read_text(encoding="utf-8"))["articles"][0]["standalone"] is True


class TestPublish:
    """Tests for publish."""

    def test_0_creates_the_post_and_reports_it(self, monkeypatch, article_env):
        """The post is created pending, with category and metadescription, and the API is told its id and link."""
        article = make_article(1)
        api, wp = FakeArticleApi([article]), FakeWordPress()
        path = write_pulled(article_env, [article], [written_article(article)])
        api.plug(monkeypatch)
        assert export_articles.publish(path, settings, wordpress=wp.wordpress()) == (1, [])
        post = wp.posts[0]
        assert post["status"] == "pending" and post["categories"] == [5]
        assert post["title"] == "Los boletus de otoño"
        assert post["meta"] == {"_yoast_wpseo_metadesc": "Una descripción"}
        assert post["date"] == "2026-11-11T09:10:00"
        assert "featured_media" not in post
        assert api.marked[article["id"]] == {"wp_post_id": 301, "wp_post_link": "https://blog.example.com/?p=301"}

    def test_1_uploads_the_photo_as_featured_image(self, monkeypatch, article_env):
        """The photo is downloaded from the API, uploaded to WordPress and set as the post's featured image."""
        article = make_article(1, has_image=True)
        api, wp = FakeArticleApi([article]), FakeWordPress()
        path = write_pulled(article_env, [article], [written_article(article)])
        api.plug(monkeypatch)
        export_articles.publish(path, settings, wordpress=wp.wordpress())
        assert wp.uploads and "seta-bonita.jpg" in wp.uploads[0]
        assert wp.posts[0]["featured_media"] == 77

    def test_2_unknown_category_posts_without_category(self, monkeypatch, article_env):
        """A category that does not exist in WordPress is left out instead of failing the article."""
        article = make_article(1)
        api, wp = FakeArticleApi([article]), FakeWordPress()
        path = write_pulled(article_env, [article], [written_article(article, category="Inventada")])
        api.plug(monkeypatch)
        assert export_articles.publish(path, settings, wordpress=wp.wordpress()) == (1, [])
        assert "categories" not in wp.posts[0]

    def test_3_success_moves_the_files_to_done(self, monkeypatch, article_env):
        """When everything is published the pulled and written files go to done/."""
        article = make_article(1)
        path = write_pulled(article_env, [article], [written_article(article)])
        FakeArticleApi([article]).plug(monkeypatch)
        export_articles.publish(path, settings, wordpress=FakeWordPress().wordpress())
        assert not path.exists()
        assert (article_env / "done" / "2026-11-17.json").exists()
        assert (article_env / "done" / "2026-11-17.out.json").exists()

    def test_4_missing_output_file_raises(self, monkeypatch, article_env):
        """Publishing before the task wrote the articles is an error and creates nothing."""
        article = make_article(1)
        path = write_pulled(article_env, [article], [])
        (article_env / "2026-11-17.out.json").unlink()
        wp = FakeWordPress()
        FakeArticleApi([article]).plug(monkeypatch)
        with pytest.raises(ExportError):
            export_articles.publish(path, settings, wordpress=wp.wordpress())
        assert wp.posts == []

    def test_5_article_not_written_is_left_for_tomorrow(self, monkeypatch, article_env):
        """An article missing from the .out.json fails alone; the others are published and the files stay."""
        first, second = make_article(1), make_article(2)
        path = write_pulled(article_env, [first, second], [written_article(second)])
        api, wp = FakeArticleApi([first, second]), FakeWordPress()
        api.plug(monkeypatch)
        assert export_articles.publish(path, settings, wordpress=wp.wordpress()) == (1, [first["id"]])
        assert list(api.marked) == [second["id"]]
        assert path.exists()

    def test_6_empty_title_fails_the_article(self, monkeypatch, article_env):
        """An article without title is not sent to WordPress."""
        article = make_article(1)
        path = write_pulled(article_env, [article], [written_article(article, title=" ")])
        api, wp = FakeArticleApi([article]), FakeWordPress()
        api.plug(monkeypatch)
        assert export_articles.publish(path, settings, wordpress=wp.wordpress()) == (0, [article["id"]])
        assert wp.posts == [] and api.marked == {}

    def test_7_wordpress_failure_keeps_the_article_pending(self, monkeypatch, article_env):
        """If WordPress refuses the post the article is not marked as published and nothing is moved."""
        article = make_article(1)
        path = write_pulled(article_env, [article], [written_article(article)])
        api = FakeArticleApi([article])
        api.plug(monkeypatch)
        assert export_articles.publish(path, settings, wordpress=FakeWordPress(post_status_code=500).wordpress()) == (
            0, [article["id"]])
        assert api.marked == {} and path.exists()

    def test_8_retry_after_report_failure_does_not_duplicate_the_post(self, monkeypatch, article_env):
        """If the post was created but the API could not be told, the next run only reports it again."""
        article = make_article(1)
        path = write_pulled(article_env, [article], [written_article(article)])
        wp = FakeWordPress()
        FakeArticleApi([article], mark_status=500).plug(monkeypatch)
        assert export_articles.publish(path, settings, wordpress=wp.wordpress())[1] == [article["id"]]
        assert (article_env / "posted.json").exists()
        api = FakeArticleApi([article])
        api.plug(monkeypatch)
        assert export_articles.publish(path, settings, wordpress=wp.wordpress()) == (1, [])
        assert len(wp.posts) == 1
        assert api.marked[article["id"]]["wp_post_id"] == 301
        assert not (article_env / "posted.json").exists()

    def test_9_held_article_is_recorded_and_not_published(self, monkeypatch, article_env):
        """A short article the task held is saved in held.json, not posted, and does not count as a failure."""
        short, full = make_article(1), make_article(2)
        path = write_pulled(article_env, [short, full], [written_article(full)],
                            held=[{"id": short["id"], "post_id": 1, "reason": "Mismo boletus"}])
        api, wp = FakeArticleApi([short, full]), FakeWordPress()
        api.plug(monkeypatch)
        assert export_articles.publish(path, settings, wordpress=wp.wordpress()) == (1, [])
        assert len(wp.posts) == 1 and list(api.marked) == [full["id"]]
        assert read_held(article_env) == {short["id"]: {"post_id": 1, "reason": "Mismo boletus", "proposed_on": "2026-11-17"}}
        assert (article_env / "done" / "2026-11-17.json").exists()

    def test_10_released_article_is_published_and_forgotten(self, monkeypatch, article_env):
        """An article sent back by release cannot be held again: it is published and leaves held.json."""
        article = make_article(1)
        export_articles.save_held(article_env, {article["id"]: {"post_id": 1, "decision": "standalone"}})
        path = write_pulled(article_env, [article], [written_article(article)], standalone=(article["id"],),
                            held=[{"id": article["id"], "post_id": 1}])
        api, wp = FakeArticleApi([article]), FakeWordPress()
        api.plug(monkeypatch)
        assert export_articles.publish(path, settings, wordpress=wp.wordpress()) == (1, [])
        assert len(wp.posts) == 1 and read_held(article_env) == {}


class TestFetchPost:
    """Tests for fetch_post."""

    def test_0_writes_the_post_text(self, article_env):
        """The full text of the post is written to posts/<id>.json for the task to read."""
        path = export_articles.fetch_post(1, settings, wordpress=FakeWordPress().wordpress())
        assert path == article_env / "posts" / "1.json"
        assert json.loads(path.read_text(encoding="utf-8"))["content"] == "<p>Texto publicado</p>"


class TestMerge:
    """Tests for merge."""

    def test_0_updates_the_post_and_marks_the_article(self, monkeypatch, article_env):
        """The published post gets the merged text and the article is marked published in that post."""
        article = make_article(1)
        export_articles.save_held(article_env, {article["id"]: {"post_id": 1, "reason": "", "proposed_on": "x"}})
        write_merge(article_env, article)
        api, wp = FakeArticleApi([article]), FakeWordPress()
        api.plug(monkeypatch)
        assert export_articles.merge(article["id"], settings, wordpress=wp.wordpress()) == "https://blog.example.com/boletus/"
        assert wp.updates[1] == {"content": "<p>Texto publicado y lo nuevo</p>"}
        assert wp.posts == []
        assert api.marked[article["id"]] == {
            "wp_post_id": 1, "wp_post_link": "https://blog.example.com/boletus/", "merged": True,
        }
        assert read_held(article_env) == {}
        assert (article_env / "merges" / "done" / f"{article['id']}.json").exists()

    def test_1_missing_merged_text_raises(self, monkeypatch, article_env):
        """Without merges/<id>.json nothing is sent to WordPress."""
        article = make_article(1)
        wp = FakeWordPress()
        with pytest.raises(ExportError):
            export_articles.merge(article["id"], settings, wordpress=wp.wordpress())
        assert wp.updates == {}

    def test_2_empty_content_raises(self, monkeypatch, article_env):
        """A merged text without content is refused before touching the published post."""
        article = make_article(1)
        write_merge(article_env, article, content=" ")
        wp = FakeWordPress()
        with pytest.raises(ExportError):
            export_articles.merge(article["id"], settings, wordpress=wp.wordpress())
        assert wp.updates == {}

    def test_3_report_failure_keeps_it_held(self, monkeypatch, article_env):
        """If the API cannot be told, the article stays held and the merged text stays for a retry."""
        article = make_article(1)
        export_articles.save_held(article_env, {article["id"]: {"post_id": 1, "reason": "", "proposed_on": "x"}})
        write_merge(article_env, article)
        FakeArticleApi([article], mark_status=500).plug(monkeypatch)
        with pytest.raises(ExportError):
            export_articles.merge(article["id"], settings, wordpress=FakeWordPress().wordpress())
        assert article["id"] in read_held(article_env)
        assert (article_env / "merges" / f"{article['id']}.json").exists()

    def test_4_photo_goes_where_the_task_marked(self, monkeypatch, article_env):
        """The new article's photo is uploaded and its image block replaces the mark left by the task."""
        article = make_article(1, has_image=True)
        write_merge(article_env, article, content="<p>Antes</p>\n<!-- foto-nueva -->\n<p>Después</p>",
                    photo_alt="Boletus en el pinar")
        api, wp = FakeArticleApi([article]), FakeWordPress()
        api.plug(monkeypatch)
        export_articles.merge(article["id"], settings, wordpress=wp.wordpress())
        content = wp.updates[1]["content"]
        assert "seta-bonita.jpg" in wp.uploads[0]
        assert "<!-- foto-nueva -->" not in content
        assert content.index("<p>Antes</p>") < content.index("wp-image-77") < content.index("<p>Después</p>")
        assert 'src="https://blog.example.com/up/seta-bonita.jpg" alt="Boletus en el pinar"' in content
        assert "featured_media" not in wp.updates[1]

    def test_5_photo_without_mark_goes_at_the_end(self, monkeypatch, article_env):
        """If the task did not mark where the photo goes, it is added after the text."""
        article = make_article(1, has_image=True)
        write_merge(article_env, article)
        api, wp = FakeArticleApi([article]), FakeWordPress()
        api.plug(monkeypatch)
        export_articles.merge(article["id"], settings, wordpress=wp.wordpress())
        content = wp.updates[1]["content"]
        assert content.startswith("<p>Texto publicado y lo nuevo</p>")
        assert content.rstrip().endswith("<!-- /wp:image -->")

    def test_6_no_photo_removes_the_mark(self, monkeypatch, article_env):
        """An article without photo uploads nothing and leaves no mark in the post."""
        article = make_article(1)
        write_merge(article_env, article, content="<p>A</p><!-- foto-nueva --><p>B</p>")
        api, wp = FakeArticleApi([article]), FakeWordPress()
        api.plug(monkeypatch)
        export_articles.merge(article["id"], settings, wordpress=wp.wordpress())
        assert wp.updates[1]["content"] == "<p>A</p><p>B</p>"
        assert wp.uploads == []

    def test_7_photo_alt_is_escaped(self, monkeypatch, article_env):
        """Quotes in the photo description cannot break the image tag."""
        article = make_article(1, has_image=True)
        write_merge(article_env, article, content="<!-- foto-nueva -->", photo_alt='Seta "rara"')
        api, wp = FakeArticleApi([article]), FakeWordPress()
        api.plug(monkeypatch)
        export_articles.merge(article["id"], settings, wordpress=wp.wordpress())
        assert 'alt="Seta &quot;rara&quot;"' in wp.updates[1]["content"]


class TestRelease:
    """Tests for release."""

    def test_0_marks_the_article_standalone(self, article_env):
        """A rejected merge is recorded so the next pull hands the article over again."""
        export_articles.save_held(article_env, {"a1": {"post_id": 1, "reason": "", "proposed_on": "x"}})
        export_articles.release("a1", settings)
        assert read_held(article_env)["a1"]["decision"] == "standalone"

    def test_1_unknown_article_raises(self, article_env):
        """Releasing an article that is not held is an error."""
        with pytest.raises(ExportError):
            export_articles.release("a1", settings)
