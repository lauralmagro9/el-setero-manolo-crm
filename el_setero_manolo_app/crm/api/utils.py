"""Helpers shared by the API routers."""

from fastapi import HTTPException, UploadFile, status

from ...config import settings
from ..services import transcription
from ..services.errors import TranscriptionError
from ...utils import normalize_mime_type


def transcribe_upload(audio: UploadFile) -> str:
    """Validate an uploaded audio file and return its transcript.

    The limits come from `[voice_notes]` in settings.toml. The audio is never written to disk.
    Raises HTTPException: 415 (format), 413 (too large), 422 (empty or no speech) and 502 (the
    speech-to-text provider failed, so the client can keep the recording and retry).
    """
    cfg = settings.voice_notes
    mime_type = normalize_mime_type(audio.content_type)
    if mime_type not in cfg.allowed_mime_types:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, f"Formato de audio no admitido: {mime_type or '?'}"
        )
    max_bytes = int(cfg.max_size_mb * 1024 * 1024)
    data = audio.file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"El audio supera {cfg.max_size_mb} MB")
    if not data:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "El audio está vacío")

    try:
        text = transcription.transcribe_audio(data, mime_type)
    except TranscriptionError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    if not text:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "No se detectó voz en el audio")
    return text


def read_image_upload(image: UploadFile) -> tuple[bytes, str, str]:
    """Validate an uploaded photo and return (bytes, MIME type, file name).

    The limits come from `[articles]` in settings.toml. Raises HTTPException: 415 (format),
    413 (too large) and 422 (empty).
    """
    cfg = settings.articles
    mime_type = normalize_mime_type(image.content_type)
    if mime_type not in cfg.image_allowed_mime_types:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, f"Formato de imagen no admitido: {mime_type or '?'}")
    max_bytes = int(cfg.image_max_size_mb * 1024 * 1024)
    data = image.file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"La imagen supera {cfg.image_max_size_mb} MB")
    if not data:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "La imagen está vacía")
    extension = cfg.image_file_extensions.as_dict().get(mime_type, "jpg")
    filename = (image.filename or "").strip() or f"foto.{extension}"
    return data, mime_type, filename[:200]
