"""Minimal WordPress REST client used by the daily article task (ported from the old ArticleGenerator)."""

import logging
import re
from datetime import datetime
from pathlib import PurePath

import httpx

from ..config import Section
from ..utils import ExportError

logger = logging.getLogger(__name__)


def normalize_filename(filename: str) -> str:
    """Return a file name the way WordPress stores it: lower case, hyphens instead of spaces and underscores."""
    path = PurePath(filename)
    name = re.sub(r"[\s_]+", "-", path.stem.lower())
    name = re.sub(r"[^a-z0-9\-.]", "", name)
    return f"{name}{path.suffix.lower()}"


def match_category(category: str | None, categories: dict[str, int]) -> int | None:
    """Return the id of the category named `category` (case-insensitive), or None when it does not exist."""
    if not category:
        return None
    wanted = category.strip().lower()
    return next((cid for name, cid in categories.items() if name.strip().lower() == wanted), None)


class WordPress:
    """Talks to the blog's REST API with an Application Password; every failure is an ExportError."""

    def __init__(self, cfg: Section, client: httpx.Client | None = None):
        """Build the client from `[wordpress]`; `client` lets tests inject a simulated transport."""
        if not (cfg.wordpress.user and cfg.wordpress.password):
            raise ExportError("Faltan WORDPRESS_USER o WORDPRESS_PASSWORD en el entorno")
        self.cfg = cfg.wordpress
        self.base = self.cfg.api_url.rstrip("/") + "/"
        self.client = client or httpx.Client(
            timeout=self.cfg.timeout_seconds, auth=(self.cfg.user, self.cfg.password)
        )

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        """Send one request and return the response, raising ExportError on network failures or 4xx/5xx."""
        try:
            response = self.client.request(method, self.base + path, **kwargs)
        except httpx.HTTPError as exc:
            raise ExportError(f"No se pudo conectar con WordPress: {exc}") from exc
        if response.status_code == 401:
            raise ExportError("WordPress rechazó el usuario o la contraseña de aplicación (HTTP 401)")
        if response.status_code >= 400:
            raise ExportError(f"WordPress respondió HTTP {response.status_code}: {response.text[:300]}")
        return response

    def get_published_posts(self) -> list[dict[str, str]]:
        """Return `{"id", "title", "url"}` of the latest published posts (up to `max_related_posts`).

        The task uses them for internal links and to find the post a short article could be merged into.
        """
        limit = self.cfg.max_related_posts
        per_page = min(limit, self.cfg.posts_per_page)
        posts: list[dict[str, str]] = []
        page = 1
        while len(posts) < limit:
            response = self.client.get(
                self.base + "posts",
                params={"status": "publish", "per_page": per_page, "page": page, "_fields": "id,link,title"},
            )
            if response.status_code == 400:  # past the last page
                break
            if response.status_code >= 400:
                raise ExportError(f"WordPress respondió HTTP {response.status_code} al leer los artículos")
            batch = response.json()
            for post in batch:
                title = (post.get("title") or {}).get("rendered", "")
                if title and post.get("link"):
                    posts.append({"id": post["id"], "title": title, "url": post["link"]})
            if len(batch) < per_page:
                break
            page += 1
        logger.info("%d artículos publicados leídos de WordPress", len(posts))
        return posts[:limit]

    def get_categories(self) -> dict[str, int]:
        """Return `{category name: id}` of the blog."""
        response = self._request("GET", "categories", params={"per_page": 100})
        return {category["name"]: category["id"] for category in response.json()}

    def upload_image(self, data: bytes, mime_type: str, filename: str, alt_text: str | None = None) -> int:
        """Upload a photo to the media library and return its id; an image with the same name is reused."""
        formatted = normalize_filename(filename)
        found = self._request("GET", "media", params={"search": PurePath(formatted).stem})
        for media in found.json():
            if formatted in media.get("source_url", "").lower():
                logger.info("La imagen %s ya estaba en WordPress (id %s)", formatted, media["id"])
                return media["id"]
        response = self._request(
            "POST", "media",
            files={"file": (formatted, data, mime_type)},
            data={"title": PurePath(formatted).stem, **({"alt_text": alt_text} if alt_text else {})},
        )
        logger.info("Imagen %s subida a WordPress (id %s)", formatted, response.json()["id"])
        return response.json()["id"]

    def get_media_url(self, media_id: int) -> str:
        """Return the public URL of an image in the media library."""
        return self._request("GET", f"media/{media_id}", params={"_fields": "source_url"}).json()["source_url"]

    def create_post(
        self, *, title: str, content: str, date: datetime, metadescription: str | None = None,
        category_id: int | None = None, image_id: int | None = None,
    ) -> tuple[int, str]:
        """Create the post with the configured status (pending review by default) and return (id, link)."""
        payload: dict = {
            "title": title,
            "content": content,
            "date": date.strftime("%Y-%m-%dT%H:%M:%S"),
            "status": self.cfg.post_status,
        }
        if image_id:
            payload["featured_media"] = image_id
        if category_id:
            payload["categories"] = [category_id]
        if metadescription:
            payload["meta"] = {self.cfg.metadescription_meta_key: metadescription}
        post = self._request("POST", "posts", json=payload).json()
        logger.info("Artículo creado en WordPress (id %s): %s", post["id"], post.get("link"))
        return post["id"], post["link"]

    def get_post(self, post_id: int) -> dict:
        """Return `{"id", "title", "url", "content", "metadescription"}` of a post, with its raw (editable) HTML."""
        post = self._request("GET", f"posts/{post_id}", params={"context": "edit"}).json()
        return {
            "id": post["id"],
            "title": (post.get("title") or {}).get("raw", ""),
            "url": post.get("link", ""),
            "content": (post.get("content") or {}).get("raw", ""),
            "metadescription": (post.get("meta") or {}).get(self.cfg.metadescription_meta_key) or "",
        }

    def update_post(
        self, post_id: int, *, content: str, title: str | None = None, metadescription: str | None = None,
    ) -> tuple[int, str]:
        """Replace the text of an existing post, keeping its status, date and URL, and return (id, link).

        WordPress keeps the previous text under Revisions, so the change can be undone from the editor.
        """
        payload: dict = {"content": content}
        if title:
            payload["title"] = title
        if metadescription:
            payload["meta"] = {self.cfg.metadescription_meta_key: metadescription}
        post = self._request("POST", f"posts/{post_id}", json=payload).json()
        logger.info("Artículo %s actualizado en WordPress: %s", post["id"], post.get("link"))
        return post["id"], post["link"]
