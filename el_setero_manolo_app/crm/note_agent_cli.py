"""Drive the notes agent through the API, for the scheduled Claude task (it never touches the database).

    python -m el_setero_manolo_app.crm.note_agent_cli tools                       # list the tools (JSON)
    python -m el_setero_manolo_app.crm.note_agent_cli claim [--limit 5] [--dry-run] # claim notes -> prints the JSON file path
    python -m el_setero_manolo_app.crm.note_agent_cli tool <execution_id> <tool> --input '{"text": "Casa Pepe"}' [--reasoning "..."]
    python -m el_setero_manolo_app.crm.note_agent_cli finish <execution_id> --summary "..."
    python -m el_setero_manolo_app.crm.note_agent_cli release <execution_id> [--reason "..."]
    python -m el_setero_manolo_app.crm.note_agent_cli --env-file el_setero_manolo_app/crm/.env.note_agent claim   # other credentials

Every command logs in to Supabase as the configured user (the token is cached in the output folder
until it is about to expire) and prints the API answer as JSON. `--input-file` reads the tool input
from a file, handy when the JSON is long or hard to quote.
"""

import argparse
import base64
import json
import logging
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from ..config import PROJECT_ROOT, Section, load_settings, settings as default_settings
from ..logging_config import setup_logging
from ..utils import ExportError, request_with_retry, supabase_login

logger = logging.getLogger(__name__)

TOKEN_FILE = ".token.json"
# Errors of the agent (bad input, a tool that failed) come back as 200 with {"error": ...};
# these statuses mean the run itself is wrong (unknown or finished execution, note not in process)
RUN_ERROR_STATUSES = {404, 409, 422}


def _folder(cfg: Section) -> Path:
    """Return the output folder, created if needed."""
    folder = PROJECT_ROOT / cfg.note_agent_client.output_dir
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _token(cfg: Section, client: httpx.Client) -> str:
    """Return a valid access token: the cached one while it lasts, else a fresh login (then cached)."""
    path = _folder(cfg) / TOKEN_FILE
    margin = cfg.note_agent_client.token_margin_seconds
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
        if cached["user"] == cfg.supabase.username and cached["expires_at"] - margin > time.time():
            return cached["token"]
    except (OSError, ValueError, KeyError):
        pass
    token = supabase_login(cfg, client)
    path.write_text(json.dumps({
        "user": cfg.supabase.username, "token": token, "expires_at": time.time() + _lifetime(token),
    }), encoding="utf-8")
    return token


def _lifetime(token: str) -> int:
    """Return how many seconds a Supabase token lasts (its exp claim), or one hour when unreadable."""
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return max(0, int(claims["exp"] - time.time()))
    except (IndexError, ValueError, KeyError):
        return 3600


def _call(cfg: Section, method: str, path: str, **kwargs) -> Any:
    """Send one authenticated request to the notes agent API and return the JSON answer."""
    url = f"{cfg.note_agent_client.api_url.rstrip('/')}/api/note-agent{path}"
    with httpx.Client(timeout=cfg.note_agent_client.timeout_seconds) as client:
        token = _token(cfg, client)
        response = request_with_retry(cfg, client, method, url, headers={"Authorization": f"Bearer {token}"}, **kwargs)
    if response.status_code == 401:
        (_folder(cfg) / TOKEN_FILE).unlink(missing_ok=True)
        raise ExportError("La API rechazó la sesión (HTTP 401): vuelve a ejecutar el comando")
    if response.status_code in RUN_ERROR_STATUSES:
        raise ExportError(f"La API rechazó la petición (HTTP {response.status_code}): {_detail(response)}")
    if response.status_code >= 400:
        raise ExportError(f"Error de la API (HTTP {response.status_code})")
    return response.json() if response.content else {}


def _detail(response: httpx.Response) -> str:
    """Return the error message of an API answer."""
    try:
        return str(response.json().get("detail"))
    except ValueError:
        return response.text[:200]


def tools(cfg: Section = default_settings) -> list[dict]:
    """Return the tools of the agent with their JSON schemas."""
    return _call(cfg, "GET", "/tools")


def claim(cfg: Section = default_settings, limit: int | None = None, dry_run: bool = False) -> Path | None:
    """Claim notes and write them to `<output_dir>/<timestamp>.json`; return its path (None when there are none)."""
    params = {"dry_run": dry_run}
    if limit:
        params["limit"] = limit
    body = _call(cfg, "POST", "/claim", params=params)
    if body.get("released_stale"):
        logger.warning("%d notas que se quedaron a medias se han liberado", body["released_stale"])
    if not body["notes"]:
        logger.info("No hay notas pendientes")
        return None
    path = _folder(cfg) / f"{datetime.now():%Y-%m-%d-%H%M%S}.json"
    path.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("%d notas reservadas en %s", len(body["notes"]), path)
    return path


def tool(cfg: Section, execution_id: str, name: str, tool_input: dict, reasoning: str | None = None) -> dict:
    """Call one tool for a claimed note and return its result."""
    return _call(cfg, "POST", f"/executions/{execution_id}/tools/{name}", json={"input": tool_input, "reasoning": reasoning})


def finish(cfg: Section, execution_id: str, summary: str) -> dict:
    """Close the run of a note with the agent's summary."""
    return _call(cfg, "POST", f"/executions/{execution_id}/finish", json={"summary": summary})


def release(cfg: Section, execution_id: str, reason: str | None = None) -> dict:
    """Give a note back untouched."""
    return _call(cfg, "POST", f"/executions/{execution_id}/release", json={"reason": reason})


def _read_input(args: argparse.Namespace) -> dict:
    """Return the tool input given with --input or --input-file (an empty object when none)."""
    raw = Path(args.input_file).read_text(encoding="utf-8") if args.input_file else (args.input or "{}")
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ExportError(f"--input no es JSON válido: {exc}") from exc
    if not isinstance(data, dict):
        raise ExportError("--input debe ser un objeto JSON")
    return data


def _parser() -> argparse.ArgumentParser:
    """Build the command line parser."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env-file", type=Path, help="extra .env with the credentials/URLs to use")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("tools", help="list the tools of the agent")
    claim_parser = sub.add_parser("claim", help="claim the pending notes")
    claim_parser.add_argument("--limit", type=int)
    claim_parser.add_argument("--dry-run", action="store_true", help="only record what would be done")
    tool_parser = sub.add_parser("tool", help="call one tool for a claimed note")
    tool_parser.add_argument("execution_id")
    tool_parser.add_argument("name")
    tool_parser.add_argument("--input", help="tool input as a JSON object")
    tool_parser.add_argument("--input-file", help="file with the tool input as a JSON object")
    tool_parser.add_argument("--reasoning", help="why the agent calls this tool")
    finish_parser = sub.add_parser("finish", help="close the run of a note")
    finish_parser.add_argument("execution_id")
    finish_parser.add_argument("--summary", required=True)
    release_parser = sub.add_parser("release", help="give a note back untouched")
    release_parser.add_argument("execution_id")
    release_parser.add_argument("--reason")
    return parser


def main(argv: list[str] | None = None) -> None:
    """Parse the command line and run the command; the answer is printed as JSON (claim prints a path)."""
    args = _parser().parse_args(argv)
    setup_logging()
    cfg = load_settings(env_file=args.env_file) if args.env_file else default_settings
    try:
        if args.command == "tools":
            result: Any = tools(cfg)
        elif args.command == "claim":
            path = claim(cfg, args.limit, args.dry_run)
            print(path if path else "")
            return
        elif args.command == "tool":
            result = tool(cfg, args.execution_id, args.name, _read_input(args), args.reasoning)
        elif args.command == "finish":
            result = finish(cfg, args.execution_id, args.summary)
        else:
            result = release(cfg, args.execution_id, args.reason)
    except (ExportError, httpx.HTTPError) as exc:
        raise SystemExit(f"Error: {exc}") from exc
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
