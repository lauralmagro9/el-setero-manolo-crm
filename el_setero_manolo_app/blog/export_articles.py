"""Hand the finished blog articles to the daily task and publish what it writes, without giving it credentials.

    python -m el_setero_manolo_app.blog.export_articles pull                          # write articles-inbox/YYYY-MM-DD.json
    python -m el_setero_manolo_app.blog.export_articles publish articles-inbox/YYYY-MM-DD.json
    python -m el_setero_manolo_app.blog.export_articles --env-file el_setero_manolo_app/blog/.env.articles pull
    python -m el_setero_manolo_app.blog.export_articles fetch-post 123                # write articles-inbox/posts/123.json
    python -m el_setero_manolo_app.blog.export_articles merge <article id>            # apply an approved merge
    python -m el_setero_manolo_app.blog.export_articles release <article id>          # merge rejected: publish it alone

`pull` logs in to Supabase as the configured user, reads the finished articles through the API and writes
their transcripts, the blog's categories and its published posts (for internal links) to a JSON file.
The task (Claude) reads it together with ARTICLE_STYLE.md and writes `YYYY-MM-DD.out.json` next to it.
`publish` sends each written article to WordPress (pending review, with its photo) and reports it back to
the API. An article that fails stays finished and is picked up again the next day.

A short article can instead be held to be merged into a published post: the task lists it under `held` in the
`.out.json` and writes the merged text to `merges/<article id>.json`. `publish` records it in `held.json` and leaves
it alone (later pulls skip it) until the owner decides: `merge` rewrites the published post with the merged text and
marks the article published in that post; `release` hands it to the next pull to be published on its own.
"""

import argparse
import html
import json
import logging
from datetime import date, datetime
from pathlib import Path

import httpx

from ..config import PROJECT_ROOT, Section, load_settings, settings as default_settings
from ..logging_config import setup_logging
from ..utils import ExportError, fetch_all_pages, request_with_retry, supabase_login
from .wordpress import WordPress, match_category

logger = logging.getLogger(__name__)

DONE_FOLDER = "done"
OUTPUT_SUFFIX = ".out.json"
# WordPress posts already created whose article could not be reported back yet (kept across runs so a retry
# never creates the post twice)
POSTED_FILE = "posted.json"
REQUIRED_OUTPUT_FIELDS = ("title", "content")
# Articles waiting for the owner to approve their merge into a published post, by id (kept across runs)
HELD_FILE = "held.json"
# Merged texts written by the task (`<article id>.json`); applied ones move to its done/
MERGES_FOLDER = "merges"
# Full text of published posts fetched for the task to read (`<post id>.json`)
POSTS_FOLDER = "posts"
# Decision recorded by `release`: the article is published on its own instead of merged
STANDALONE = "standalone"
# Mark the task leaves in a merged text where the new article's photo goes (`merge` swaps it for an image block)
PHOTO_PLACEHOLDER = "<!-- foto-nueva -->"


def inbox_folder(cfg: Section) -> Path:
    """Return the folder where the article files live (`[article_export] output_dir`)."""
    return PROJECT_ROOT / cfg.article_export.output_dir


def load_held(folder: Path) -> dict[str, dict]:
    """Return the held articles (`{article id: {post_id, reason, proposed_on[, decision]}}`)."""
    path = folder / HELD_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def save_held(folder: Path, held: dict[str, dict]) -> None:
    """Write the held articles (the file is removed when there is none)."""
    path = folder / HELD_FILE
    if held:
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(held, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        path.unlink(missing_ok=True)


def is_waiting(held: dict[str, dict], article_id: str) -> bool:
    """Tell whether an article is held for a merge the owner has not decided on yet."""
    return article_id in held and held[article_id].get("decision") != STANDALONE


def word_count(article: dict) -> int:
    """Return how many words the article's transcripts add up to."""
    return sum(len((r.get("transcript") or "").split()) for r in article["recordings"])


def output_path(input_path: Path) -> Path:
    """Return where the task writes its articles for the pulled file `input_path` (2026-11-17.json -> 2026-11-17.out.json)."""
    return input_path.with_name(input_path.stem + OUTPUT_SUFFIX)


def fetch_finished(cfg: Section, client: httpx.Client, token: str) -> list[dict]:
    """Return every finished article that is not published yet, oldest first."""
    articles = fetch_all_pages(
        cfg, client, f"{cfg.article_export.api_url.rstrip('/')}/api/articles", token,
        {"article_status": "terminado"}, cfg.api.max_page_size, "artículos",
    )
    return sorted(articles, key=lambda article: article["created_at"])


def pull(cfg: Section = default_settings, today: date | None = None, wordpress: WordPress | None = None) -> Path | None:
    """Write the finished articles to `<output_dir>/<date>.json` and return its path (None if there are none).

    Articles held for a merge the owner has not decided on are left out; the ones `release` sent back are flagged
    `standalone` so the task publishes them on their own.
    """
    held = load_held(inbox_folder(cfg))
    with httpx.Client(timeout=cfg.article_export.timeout_seconds) as client:
        token = supabase_login(cfg, client)
        articles = [a for a in fetch_finished(cfg, client, token) if not is_waiting(held, a["id"])]
    if not articles:
        logger.info("No hay artículos terminados (o todos esperan una decisión de fusión)")
        return None
    wordpress = wordpress or WordPress(cfg)
    payload = {
        "categories": sorted(wordpress.get_categories()),
        "related_posts": wordpress.get_published_posts(),
        "min_words": cfg.article_export.min_words,
        "articles": [
            {
                "id": article["id"],
                "recorded_at": article["recordings"][0]["recorded_at"],
                "has_image": article["has_image"],
                "word_count": word_count(article),
                "standalone": article["id"] in held,
                "recordings": [
                    {"position": r["position"], "transcript": r["transcript"]} for r in article["recordings"]
                ],
            }
            for article in articles
        ],
    }
    folder = inbox_folder(cfg)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{(today or date.today()).isoformat()}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("%d artículos escritos en %s", len(articles), path)
    return path


def load_written_articles(input_path: Path) -> tuple[dict[str, dict], dict[str, dict]]:
    """Return (articles written, articles held for a merge), by id; raise ExportError if the file is missing or malformed.

    `held` is optional in the file: `[{"id", "post_id", "reason"}]`, one per short article proposed for a merge.
    """
    path = output_path(input_path)
    if not path.is_file():
        raise ExportError(f"No existe {path.name}: la tarea debe escribir los artículos antes de publicar")
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
        written = {item["id"]: item for item in body["articles"]}
        held = {
            item["id"]: {"post_id": int(item["post_id"]), "reason": item.get("reason", "")}
            for item in body.get("held", [])
        }
        return written, held
    except (ValueError, KeyError, TypeError) as exc:
        raise ExportError(f"{path.name} no tiene el formato esperado: {exc!r}") from exc


def _load_posted(folder: Path) -> dict[str, dict]:
    """Return the WordPress posts created but not yet reported to the API (`{article id: {wp_post_id, wp_post_link}}`)."""
    path = folder / POSTED_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _save_posted(folder: Path, posted: dict[str, dict]) -> None:
    """Write the posts created but not yet reported (the file is removed when there is none)."""
    path = folder / POSTED_FILE
    if posted:
        path.write_text(json.dumps(posted, indent=2), encoding="utf-8")
    else:
        path.unlink(missing_ok=True)


def upload_photo(
    cfg: Section, client: httpx.Client, token: str, wordpress: WordPress, article_id: str, alt_text: str,
) -> int:
    """Download the article's photo from the API, upload it to WordPress and return its media id."""
    url = f"{cfg.article_export.api_url.rstrip('/')}/api/articles/{article_id}/image"
    image = request_with_retry(cfg, client, "GET", url, headers={"Authorization": f"Bearer {token}"})
    if image.status_code != 200:
        raise ExportError(f"La API no devolvió la foto del artículo (HTTP {image.status_code})")
    filename = image.headers.get("content-disposition", "").split('filename="')[-1].rstrip('"') or "foto.jpg"
    mime_type = image.headers.get("content-type", "image/jpeg")
    return wordpress.upload_image(image.content, mime_type, filename, alt_text=alt_text)


def image_block(media_id: int, url: str, alt_text: str) -> str:
    """Return the HTML of a WordPress image block showing the media `media_id`."""
    return (
        f'<!-- wp:image {{"id":{media_id},"sizeSlug":"large"}} -->\n'
        f'<figure class="wp-block-image size-large"><img src="{html.escape(url)}" alt="{html.escape(alt_text)}" '
        f'class="wp-image-{media_id}"/></figure>\n'
        "<!-- /wp:image -->"
    )


def place_photo(content: str, block: str) -> str:
    """Put the image block where the task marked it with PHOTO_PLACEHOLDER, or at the end when there is no mark."""
    if PHOTO_PLACEHOLDER in content:
        return content.replace(PHOTO_PLACEHOLDER, block, 1).replace(PHOTO_PLACEHOLDER, "")
    logger.warning("El texto fusionado no marca dónde va la foto: se añade al final")
    return f"{content.rstrip()}\n\n{block}"


def publish_article(
    cfg: Section, client: httpx.Client, token: str, wordpress: WordPress, categories: dict[str, int],
    article: dict, written: dict, posted: dict[str, dict],
) -> None:
    """Create the WordPress post of one article (unless it already exists) and report it to the API."""
    for field in REQUIRED_OUTPUT_FIELDS:
        if not (written.get(field) or "").strip():
            raise ExportError(f"El artículo {article['id']} no tiene '{field}'")
    base = cfg.article_export.api_url.rstrip("/")
    headers = {"Authorization": f"Bearer {token}"}
    if article["id"] not in posted:
        image_id = None
        if article["has_image"]:
            image_id = upload_photo(cfg, client, token, wordpress, article["id"], written["title"])
        post_id, post_link = wordpress.create_post(
            title=written["title"], content=written["content"],
            date=datetime.fromisoformat(article["recorded_at"]),
            metadescription=written.get("metadescription"),
            category_id=match_category(written.get("category"), categories), image_id=image_id,
        )
        posted[article["id"]] = {"wp_post_id": post_id, "wp_post_link": post_link}
    reported = request_with_retry(
        cfg, client, "POST", f"{base}/api/articles/{article['id']}/mark-published",
        headers=headers, json=posted[article["id"]],
    )
    if reported.status_code != 200:
        raise ExportError(f"La API rechazó marcar el artículo como publicado (HTTP {reported.status_code})")


def publish(path: Path, cfg: Section = default_settings, wordpress: WordPress | None = None) -> tuple[int, list[str]]:
    """Send the articles of a pulled file to WordPress and return (published count, ids that failed).

    Articles the task held for a merge are recorded in `held.json` and skipped (that is not a failure); an article
    `release` sent back is never held again. When nothing failed the files are moved to `done/`; otherwise they stay
    where they are.
    """
    pulled = json.loads(path.read_text(encoding="utf-8"))
    written, to_hold = load_written_articles(path)
    folder = path.parent
    posted = _load_posted(folder)
    held = load_held(folder)
    for article in pulled["articles"]:
        if article["id"] in to_hold and not article.get("standalone"):
            held[article["id"]] = {**to_hold[article["id"]], "proposed_on": path.stem}
    save_held(folder, held)
    failed: list[str] = []
    published = 0
    with httpx.Client(timeout=cfg.article_export.timeout_seconds) as client:
        token = supabase_login(cfg, client)
        wordpress = wordpress or WordPress(cfg)
        categories = wordpress.get_categories()
        for article in pulled["articles"]:
            if is_waiting(held, article["id"]):
                logger.info("El artículo %s queda en espera de fusión con el post %s",
                            article["id"], held[article["id"]]["post_id"])
                continue
            try:
                if article["id"] not in written:
                    raise ExportError(f"La tarea no escribió el artículo {article['id']}")
                publish_article(cfg, client, token, wordpress, categories, article, written[article["id"]], posted)
                posted.pop(article["id"], None)
                if held.pop(article["id"], None):
                    save_held(folder, held)
                published += 1
            except (ExportError, httpx.HTTPError) as exc:
                logger.error("El artículo %s no se pudo publicar: %s", article["id"], exc)
                failed.append(article["id"])
            finally:
                _save_posted(folder, posted)
    if not failed:
        done = folder / DONE_FOLDER
        done.mkdir(exist_ok=True)
        for file in (path, output_path(path)):
            file.replace(done / file.name)
    logger.info("%d artículos publicados, %d con error", published, len(failed))
    return published, failed


def fetch_post(post_id: int, cfg: Section = default_settings, wordpress: WordPress | None = None) -> Path:
    """Write the full text of a published post to `<output_dir>/posts/<id>.json` (for the task to read); return it."""
    post = (wordpress or WordPress(cfg)).get_post(post_id)
    folder = inbox_folder(cfg) / POSTS_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{post_id}.json"
    path.write_text(json.dumps(post, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_merge(folder: Path, article_id: str) -> dict:
    """Return the merged text the task wrote for an article; raise ExportError if it is missing or incomplete."""
    path = folder / MERGES_FOLDER / f"{article_id}.json"
    if not path.is_file():
        raise ExportError(f"No existe {MERGES_FOLDER}/{path.name}: la tarea debe escribir el texto fusionado")
    try:
        merged = json.loads(path.read_text(encoding="utf-8"))
        merged["post_id"] = int(merged["post_id"])
    except (ValueError, KeyError, TypeError) as exc:
        raise ExportError(f"{path.name} no tiene el formato esperado: {exc!r}") from exc
    if not (merged.get("content") or "").strip():
        raise ExportError(f"{path.name} no tiene 'content'")
    return merged


def merge(article_id: str, cfg: Section = default_settings, wordpress: WordPress | None = None) -> str:
    """Apply an approved merge: rewrite the published post with the merged text and mark the article published in it.

    When the article has a photo it is uploaded and placed where the task wrote PHOTO_PLACEHOLDER (at the end if it
    did not). Returns the post's link. Running it again after a failure is safe: the photo is reused, and the update
    and the report are idempotent.
    """
    folder = inbox_folder(cfg)
    merged = load_merge(folder, article_id)
    wordpress = wordpress or WordPress(cfg)
    base = f"{cfg.article_export.api_url.rstrip('/')}/api/articles/{article_id}"
    with httpx.Client(timeout=cfg.article_export.timeout_seconds) as client:
        token = supabase_login(cfg, client)
        headers = {"Authorization": f"Bearer {token}"}
        found = request_with_retry(cfg, client, "GET", base, headers=headers)
        if found.status_code != 200:
            raise ExportError(f"La API no devolvió el artículo {article_id} (HTTP {found.status_code})")
        content = merged["content"]
        if found.json().get("has_image"):
            alt_text = merged.get("photo_alt") or merged.get("title") or ""
            media_id = upload_photo(cfg, client, token, wordpress, article_id, alt_text)
            content = place_photo(content, image_block(media_id, wordpress.get_media_url(media_id), alt_text))
        else:
            content = content.replace(PHOTO_PLACEHOLDER, "")
        post_id, post_link = wordpress.update_post(
            merged["post_id"], content=content, title=merged.get("title") or None,
            metadescription=merged.get("metadescription") or None,
        )
        reported = request_with_retry(
            cfg, client, "POST", f"{base}/mark-published",
            headers=headers, json={"wp_post_id": post_id, "wp_post_link": post_link, "merged": True},
        )
    if reported.status_code != 200:
        raise ExportError(f"La API rechazó marcar el artículo como publicado (HTTP {reported.status_code})")
    held = load_held(folder)
    held.pop(article_id, None)
    save_held(folder, held)
    done = folder / MERGES_FOLDER / DONE_FOLDER
    done.mkdir(parents=True, exist_ok=True)
    (folder / MERGES_FOLDER / f"{article_id}.json").replace(done / f"{article_id}.json")
    logger.info("Artículo %s fusionado en el post %s", article_id, post_id)
    return post_link


def release(article_id: str, cfg: Section = default_settings) -> None:
    """Record that a held article's merge was rejected, so the next pull hands it over to be published alone."""
    folder = inbox_folder(cfg)
    held = load_held(folder)
    if article_id not in held:
        raise ExportError(f"El artículo {article_id} no está en espera de fusión")
    held[article_id]["decision"] = STANDALONE
    save_held(folder, held)
    logger.info("El artículo %s se publicará solo en la próxima ejecución", article_id)


def main(argv: list[str] | None = None) -> None:
    """Parse the command line and run `pull` or `publish`."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env-file", type=Path, help="extra .env with the credentials/URLs to use")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("pull", help="download the finished articles to a JSON file")
    publish_parser = sub.add_parser("publish", help="send the articles written by the task to WordPress")
    publish_parser.add_argument("file", type=Path, help="the file `pull` wrote (its .out.json must exist next to it)")
    fetch_parser = sub.add_parser("fetch-post", help="write the full text of a published post to posts/<id>.json")
    fetch_parser.add_argument("post_id", type=int)
    merge_parser = sub.add_parser("merge", help="apply an approved merge (merges/<article id>.json)")
    merge_parser.add_argument("article_id")
    release_parser = sub.add_parser("release", help="merge rejected: publish the held article on its own")
    release_parser.add_argument("article_id")
    args = parser.parse_args(argv)
    setup_logging()
    cfg = load_settings(env_file=args.env_file) if args.env_file else default_settings
    try:
        if args.command == "pull":
            path = pull(cfg)
            print(path if path else "")
        elif args.command == "publish":
            _, failed = publish(args.file, cfg)
            if failed:
                raise SystemExit(f"Error: {len(failed)} artículos no se pudieron publicar (se reintentarán mañana)")
        elif args.command == "fetch-post":
            print(fetch_post(args.post_id, cfg))
        elif args.command == "merge":
            print(merge(args.article_id, cfg))
        else:
            release(args.article_id, cfg)
    except (ExportError, httpx.HTTPError) as exc:
        raise SystemExit(f"Error: {exc}") from exc


if __name__ == "__main__":
    main()
