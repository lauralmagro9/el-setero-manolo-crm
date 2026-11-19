"""Fake Supabase + articles API and a fake WordPress, to test el_setero_manolo_app.blog without network."""

import json

import httpx

from el_setero_manolo_app.blog.wordpress import WordPress
from el_setero_manolo_app.config import settings

REAL_CLIENT = httpx.Client  # captured before any test patches httpx.Client
PHOTO_BYTES = b"\xff\xd8\xff fake jpeg bytes"
WP_BASE = "https://blog.example.com/wp-json/wp/v2/"


class FakeArticleApi:
    """Answers the login and article requests of el_setero_manolo_app.blog.export_articles and records them."""

    def __init__(self, articles: list[dict], token: str = "test-token", login_status: int = 200, mark_status: int = 200):
        self.articles = articles
        self.token = token
        self.login_status = login_status
        self.mark_status = mark_status
        self.requests: list[httpx.Request] = []
        self.marked: dict[str, dict] = {}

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
        if request.method == "GET" and path.endswith("/api/articles"):
            page = int(request.url.params["page"])
            size = int(request.url.params["page_size"])
            items = self.articles[(page - 1) * size: page * size]
            return httpx.Response(200, json={"items": items, "total": len(self.articles), "page": page, "page_size": size})
        if request.method == "GET" and "/api/articles/" in path and not path.endswith("/image"):
            article_id = path.rstrip("/").rsplit("/", 1)[-1]
            found = next((a for a in self.articles if a["id"] == article_id), None)
            return httpx.Response(200, json=found) if found else httpx.Response(404)
        if request.method == "GET" and path.endswith("/image"):
            return httpx.Response(
                200, content=PHOTO_BYTES,
                headers={"content-type": "image/jpeg", "content-disposition": 'inline; filename="Seta Bonita.jpg"'},
            )
        if request.method == "POST" and path.endswith("/mark-published"):
            if self.mark_status != 200:
                return httpx.Response(self.mark_status)
            self.marked[path.split("/")[-2]] = json.loads(request.content)
            return httpx.Response(200, json={})
        return httpx.Response(404)

    def plug(self, monkeypatch) -> None:
        """Make every httpx.Client created from now on talk to this fake instead of the network."""
        monkeypatch.setattr(httpx, "Client", lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(self.handler), **kw))


class FakeWordPress:
    """Answers the WordPress REST requests of el_setero_manolo_app.blog.wordpress and records the posts."""

    def __init__(self, post_status_code: int = 201, existing_media: list[dict] | None = None):
        self.post_status_code = post_status_code
        self.existing_media = existing_media or []
        self.requests: list[httpx.Request] = []
        self.posts: list[dict] = []
        self.updates: dict[int, dict] = {}
        self.uploads: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        """Return the canned response for one request."""
        self.requests.append(request)
        path = request.url.path
        if request.method == "GET" and path.endswith("/categories"):
            return httpx.Response(200, json=[{"id": 5, "name": "Setas"}, {"id": 7, "name": "Recetas"}])
        if request.method == "GET" and path.endswith("/posts"):
            titles = [{"id": 1, "link": "https://blog.example.com/boletus/", "title": {"rendered": "Los boletus"}}]
            return httpx.Response(200, json=titles if request.url.params["page"] == "1" else [])
        if request.method == "GET" and path.endswith("/media"):
            return httpx.Response(200, json=self.existing_media)
        if request.method == "POST" and path.endswith("/media"):
            self.uploads.append(request.content.decode("latin-1"))
            return httpx.Response(201, json={"id": 77})
        if request.method == "POST" and path.endswith("/posts"):
            if self.post_status_code != 201:
                return httpx.Response(self.post_status_code, text="boom")
            self.posts.append(json.loads(request.content))
            return httpx.Response(201, json={"id": 300 + len(self.posts), "link": f"https://blog.example.com/?p={300 + len(self.posts)}"})
        if request.method == "GET" and path.endswith("/media/77"):
            return httpx.Response(200, json={"source_url": "https://blog.example.com/up/seta-bonita.jpg"})
        post_id = path.rstrip("/").rsplit("/", 1)[-1]
        if path.rstrip("/").endswith(f"/posts/{post_id}") and post_id.isdigit():
            if request.method == "GET":
                return httpx.Response(200, json={
                    "id": int(post_id), "link": "https://blog.example.com/boletus/",
                    "title": {"raw": "Los boletus", "rendered": "Los boletus"},
                    "content": {"raw": "<p>Texto publicado</p>", "rendered": "<p>Texto publicado</p>"},
                    "meta": {"_yoast_wpseo_metadesc": "Descripción publicada"},
                })
            if request.method == "POST":
                if self.post_status_code != 201:
                    return httpx.Response(self.post_status_code, text="boom")
                self.updates[int(post_id)] = json.loads(request.content)
                return httpx.Response(200, json={"id": int(post_id), "link": "https://blog.example.com/boletus/"})
        return httpx.Response(404)

    def client(self) -> httpx.Client:
        """Return a real httpx.Client wired to this fake (the WordPress class receives it)."""
        return REAL_CLIENT(transport=httpx.MockTransport(self.handler), auth=("user", "pass"))

    def wordpress(self) -> WordPress:
        """Return the WordPress class under test, talking to this fake."""
        return WordPress(settings, client=self.client())


def make_article(index: int, has_image: bool = False) -> dict:
    """Return a finished article as the API lists it; a higher index is a later article."""
    return {
        "id": f"00000000-0000-0000-0000-{index:012d}",
        "status": "terminado",
        "created_at": f"2026-11-1{index}T09:00:00",
        "finished_at": f"2026-11-1{index}T09:30:00",
        "published_at": None,
        "wp_post_id": None,
        "wp_post_link": None,
        "has_image": has_image,
        "image_filename": "Seta Bonita.jpg" if has_image else None,
        "recordings": [
            {"id": f"10000000-0000-0000-0000-{index:012d}", "position": 1,
             "recorded_at": f"2026-11-1{index}T09:10:00", "transcript": f"primer audio {index}"},
            {"id": f"20000000-0000-0000-0000-{index:012d}", "position": 2,
             "recorded_at": f"2026-11-1{index}T09:20:00", "transcript": f"segundo audio {index}"},
        ],
    }


def write_merge(folder, article: dict, post_id: int = 1, **overrides) -> None:
    """Write the merged text the daily task leaves in merges/<article id>.json for `article`."""
    merges = folder / "merges"
    merges.mkdir(parents=True, exist_ok=True)
    merged = {"post_id": post_id, "title": "", "content": "<p>Texto publicado y lo nuevo</p>",
              "metadescription": "", **overrides}
    (merges / f"{article['id']}.json").write_text(json.dumps(merged), encoding="utf-8")


def written_article(article: dict, **overrides) -> dict:
    """Return what the daily task writes in the .out.json for `article`."""
    return {
        "id": article["id"], "title": "Los boletus de otoño", "content": "<p>Texto</p>",
        "metadescription": "Una descripción", "category": "setas", **overrides,
    }
