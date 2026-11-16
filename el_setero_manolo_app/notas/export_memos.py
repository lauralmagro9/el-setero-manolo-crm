"""Hand the pending voice memos to the daily processing task, without giving it database access.

    python -m el_setero_manolo_app.notas.export_memos pull                 # write memos-inbox/YYYY-MM-DD.json
    python -m el_setero_manolo_app.notas.export_memos ack memos-inbox/YYYY-MM-DD.json   # mark them exported, move to done/
    python -m el_setero_manolo_app.notas.export_memos --env-file el_setero_manolo_app/notas/.env.memos pull         # use another set of credentials

`pull` logs in to Supabase as the configured user and reads the memos through the API; the task
(Claude) only ever sees the JSON file. `ack` is run once the memos are published, so a failed run
leaves them pending and they are picked up again the next day.
"""

import argparse
import json
import logging
from datetime import date
from pathlib import Path

import httpx

from ..config import PROJECT_ROOT, Section, load_settings, settings as default_settings
from ..logging_config import setup_logging

logger = logging.getLogger(__name__)

DONE_FOLDER = "done"


class ExportError(Exception):
    """The export could not be completed (bad configuration or the API refused the request)."""


def login(cfg: Section, client: httpx.Client) -> str:
    """Sign in to Supabase with the configured user and return the access token."""
    if not (cfg.supabase.anon_key and cfg.supabase.username and cfg.supabase.password):
        raise ExportError("Faltan SUPABASE_ANON_KEY, SUPABASE_USERNAME o SUPABASE_PASSWORD en el entorno")
    response = client.post(
        f"{cfg.supabase.url.rstrip('/')}/auth/v1/token",
        params={"grant_type": "password"},
        headers={"apikey": cfg.supabase.anon_key},
        json={"email": cfg.supabase.username, "password": cfg.supabase.password},
    )
    if response.status_code != 200:
        raise ExportError(f"No se pudo iniciar sesión en Supabase (HTTP {response.status_code})")
    return response.json()["access_token"]


def fetch_pending(cfg: Section, client: httpx.Client, token: str) -> list[dict]:
    """Return every memo still pending export, oldest first."""
    base = cfg.memo_export.api_url.rstrip("/")
    page_size = cfg.api.max_page_size
    memos: list[dict] = []
    page = 1
    while True:
        response = client.get(
            f"{base}/api/voice-memos",
            params={"export_status": "pendiente", "page": page, "page_size": page_size},
            headers={"Authorization": f"Bearer {token}"},
        )
        if response.status_code != 200:
            raise ExportError(f"La API rechazó la lectura de notas (HTTP {response.status_code})")
        body = response.json()
        memos.extend(body["items"])
        if not body["items"] or len(memos) >= body["total"]:
            break
        page += 1
    return sorted(memos, key=lambda memo: memo["recorded_at"])


def pull(cfg: Section = default_settings, today: date | None = None) -> Path | None:
    """Write the pending memos to `<output_dir>/<date>.json` and return its path (None if there are none)."""
    with httpx.Client(timeout=cfg.memo_export.timeout_seconds) as client:
        token = login(cfg, client)
        memos = fetch_pending(cfg, client, token)
    if not memos:
        logger.info("No hay notas de voz pendientes")
        return None
    folder = PROJECT_ROOT / cfg.memo_export.output_dir
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{(today or date.today()).isoformat()}.json"
    payload = {
        "memos": [
            {"id": memo["id"], "recorded_at": memo["recorded_at"], "transcript": memo["transcript"]}
            for memo in memos
        ]
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("%d notas de voz escritas en %s", len(memos), path)
    return path


def ack(path: Path, cfg: Section = default_settings) -> int:
    """Mark the memos of an exported file as exported in the API and move the file to `done/`."""
    ids = [memo["id"] for memo in json.loads(path.read_text(encoding="utf-8"))["memos"]]
    with httpx.Client(timeout=cfg.memo_export.timeout_seconds) as client:
        token = login(cfg, client)
        response = client.post(
            f"{cfg.memo_export.api_url.rstrip('/')}/api/voice-memos/mark-exported",
            headers={"Authorization": f"Bearer {token}"},
            json={"ids": ids},
        )
    if response.status_code != 200:
        raise ExportError(f"La API rechazó marcar las notas como exportadas (HTTP {response.status_code})")
    done = path.parent / DONE_FOLDER
    done.mkdir(exist_ok=True)
    path.replace(done / path.name)
    logger.info("%d notas marcadas como exportadas; %s movido a %s/", len(ids), path.name, DONE_FOLDER)
    return len(ids)


def main(argv: list[str] | None = None) -> None:
    """Parse the command line and run `pull` or `ack`."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env-file", type=Path, help="extra .env with the credentials/URLs to use")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("pull", help="download the pending memos to a JSON file")
    ack_parser = sub.add_parser("ack", help="mark the memos of a pulled file as exported")
    ack_parser.add_argument("file", type=Path)
    args = parser.parse_args(argv)
    setup_logging()
    cfg = load_settings(env_file=args.env_file) if args.env_file else default_settings
    try:
        if args.command == "pull":
            path = pull(cfg)
            print(path if path else "")
        else:
            ack(args.file, cfg)
    except (ExportError, httpx.HTTPError) as exc:
        raise SystemExit(f"Error: {exc}") from exc


if __name__ == "__main__":
    main()
