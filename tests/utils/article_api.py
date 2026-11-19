"""Helpers to drive the blog article endpoints in tests."""

AUDIO = b"\x1aE\xdf\xa3 fake webm bytes"
PHOTO = b"\xff\xd8\xff fake jpeg bytes"


def new_article(client) -> dict:
    """Create a draft article and return it as the API answers."""
    return client.post("/api/articles").json()


def add_recording(client, article_id: str, content: bytes = AUDIO, content_type: str = "audio/webm;codecs=opus"):
    """POST an audio file as a new recording of the article."""
    return client.post(
        f"/api/articles/{article_id}/recordings", files={"audio": ("nota.webm", content, content_type)}
    )


def put_photo(
    client, article_id: str, content: bytes = PHOTO, content_type: str = "image/jpeg", filename: str = "seta.jpg"
):
    """PUT a photo as the featured image of the article."""
    return client.put(f"/api/articles/{article_id}/image", files={"image": (filename, content, content_type)})
