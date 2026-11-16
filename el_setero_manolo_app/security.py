"""Lock the `public` and workspace schemas so only the backend can touch the data.

Supabase exposes `public` through its REST API and grants `anon` / `authenticated` full access
by default. The frontend only uses Supabase for login, so every table is closed to those roles:

* Row Level Security is enabled on every table (no policies = nobody but the owner and roles
  with BYPASSRLS, such as the `postgres` user the backend connects with).
* Privileges are revoked from the API roles. This is also what protects the SQL views, which run
  with their owner's rights and therefore ignore RLS.

Call `secure_public_schema` at the end of every migration that creates tables or views, and
`secure_workspace_schema` at the end of those that touch the workspace schema (voice memos...).
"""

from sqlalchemy import Connection, text

from .config import settings


def _quote(conn: Connection, name: str) -> str:
    """Return `name` quoted as a SQL identifier."""
    return conn.dialect.identifier_preparer.quote(name)


def _existing_api_roles(conn: Connection) -> list[str]:
    """Return the configured API roles that exist in this database (none on plain Postgres)."""
    wanted = list(settings.security.api_roles)
    found = set(conn.execute(
        text("SELECT rolname FROM pg_roles WHERE rolname = ANY(:names)"), {"names": wanted}
    ).scalars())
    return [name for name in wanted if name in found]


def _schema_tables(conn: Connection, schema: str) -> list[str]:
    """Return the names of every table in `schema`."""
    return list(conn.execute(
        text("SELECT tablename FROM pg_tables WHERE schemaname = :schema"), {"schema": schema}
    ).scalars())


def secure_schema(conn: Connection, schema: str) -> None:
    """Enable RLS on every table of `schema` and revoke the API roles' access (idempotent)."""
    quoted_schema = _quote(conn, schema)
    for table in _schema_tables(conn, schema):
        conn.execute(text(f"ALTER TABLE {quoted_schema}.{_quote(conn, table)} ENABLE ROW LEVEL SECURITY"))
    roles = ", ".join(_quote(conn, r) for r in _existing_api_roles(conn))
    if not roles:
        return
    conn.execute(text(f"REVOKE ALL ON SCHEMA {quoted_schema} FROM {roles}"))
    for kind in ("TABLES", "SEQUENCES"):
        conn.execute(text(f"REVOKE ALL ON ALL {kind} IN SCHEMA {quoted_schema} FROM {roles}"))
        # Objects created later by this role must not be granted either
        conn.execute(text(f"ALTER DEFAULT PRIVILEGES IN SCHEMA {quoted_schema} REVOKE ALL ON {kind} FROM {roles}"))


def unsecure_schema(conn: Connection, schema: str) -> None:
    """Undo `secure_schema`: disable RLS and give Supabase's default grants back."""
    quoted_schema = _quote(conn, schema)
    for table in _schema_tables(conn, schema):
        conn.execute(text(f"ALTER TABLE {quoted_schema}.{_quote(conn, table)} DISABLE ROW LEVEL SECURITY"))
    roles = ", ".join(_quote(conn, r) for r in _existing_api_roles(conn))
    if not roles:
        return
    for kind in ("TABLES", "SEQUENCES"):
        conn.execute(text(f"GRANT ALL ON ALL {kind} IN SCHEMA {quoted_schema} TO {roles}"))
        conn.execute(text(f"ALTER DEFAULT PRIVILEGES IN SCHEMA {quoted_schema} GRANT ALL ON {kind} TO {roles}"))


def secure_public_schema(conn: Connection) -> None:
    """Enable RLS on every public table and revoke the API roles' access (idempotent)."""
    secure_schema(conn, "public")


def unsecure_public_schema(conn: Connection) -> None:
    """Undo `secure_public_schema`: disable RLS and give Supabase's default grants back."""
    unsecure_schema(conn, "public")


def secure_workspace_schema(conn: Connection) -> None:
    """Close the workspace schema the same way, if it exists (idempotent)."""
    schema = settings.workspace.schema
    exists = conn.execute(text("SELECT 1 FROM pg_namespace WHERE nspname = :schema"), {"schema": schema}).scalar()
    if exists:
        secure_schema(conn, schema)
