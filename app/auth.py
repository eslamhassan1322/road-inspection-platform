"""Users, roles and page permissions: the five roles the specification names.

Why this exists: the specification asks for multi-user support with role-based access,
and until now the only access control in the project was the API's two scopes. This module
adds the user store, the password hashing, the five roles and the permission check that
decides which pages a role may open.

The five roles are the ones in the 12 December 01:16 specification (section 5B), not the
earlier master document's list. Its wording is the requirement:

* **Administrator** - manages users and system settings. Full access.
* **Inspector** - creates and conducts inspections.
* **Engineer** - reviews detections and severity.
* **Supervisor** - approves reports and maintenance priorities.
* **Viewer** - reads authorized reports and dashboards.

Three design decisions worth stating, because each one is a choice with a cost:

**The public demonstration must not stop loading.** A login wall in front of the deployed
Streamlit app would break the thing the project is demonstrated with. So when the user
store is empty the application runs in **open demo mode**: one clearly labelled demo
identity in the sidebar, the pages a Viewer-and-Inspector needs, and the administrative
pages refused. That is a visible mode, not a hidden bypass - ``mode()`` returns it, the
sidebar prints it, and the About page explains it. Setting ``RIP_DEMO_READ_ONLY=1`` turns
the same mode read-only for a deployment that should never accept a write.

**Passwords are hashed with PBKDF2-HMAC-SHA256 from the standard library**, 240,000
iterations, a per-user 16-byte salt, compared in constant time. No new dependency: this
project already says it will not add one for something the standard library does. A
stored hash is ``pbkdf2_sha256$iterations$salt_hex$hash_hex`` so the parameters travel with
the hash and can be raised later without a migration.

**Every page has a permission, and a page with no permission is refused.** The mapping in
``PAGE_PERMISSIONS`` is exhaustive and a test asserts that every page the application can
show appears in it. The failure mode this guards against is the one that matters: a new
page added later that quietly has no gate.

What this does **not** do, and the docs say so: there is no password reset flow, no email
verification, no lockout after failed attempts, no session expiry beyond the browser tab,
and no per-record ownership - a Viewer sees every record, which is what "authorized
reports and dashboards" means in a single-organisation deployment.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timezone

from app import database

# -- the five roles ---------------------------------------------------------

ADMIN = "Administrator"
INSPECTOR = "Inspector"
ENGINEER = "Engineer"
SUPERVISOR = "Supervisor"
VIEWER = "Viewer"

ROLES = (ADMIN, INSPECTOR, ENGINEER, SUPERVISOR, VIEWER)

# Permissions are named for what a person does, not for the widget they click.
PERMISSIONS = (
    "inspect.create",      # run an inspection and store it
    "review.detections",   # confirm, reject, correct a detection; confirm a repair
    "reports.approve",     # approve a record; move a maintenance priority
    "users.manage",        # create, change and remove users
    "settings.manage",     # backups, restore, retention, model thresholds
    "view.dashboards",     # dashboards, analytics, map, condition, trends
    "view.reports",        # the report exports and the history
    "view.records",        # the registers: defects, roads, alerts
)

ROLE_PERMISSIONS: dict[str, tuple[str, ...]] = {
    # Full access, including the two things only an administrator may do.
    ADMIN: PERMISSIONS,
    INSPECTOR: ("inspect.create", "view.dashboards", "view.reports", "view.records"),
    ENGINEER: ("review.detections", "view.dashboards", "view.reports", "view.records"),
    SUPERVISOR: ("reports.approve", "view.dashboards", "view.reports", "view.records"),
    VIEWER: ("view.dashboards", "view.reports"),
}

# Which permission each page needs. Exhaustive on purpose: a page that is not here is
# refused rather than shown, and a test asserts every page the application can route to
# has an entry.
PAGE_PERMISSIONS: dict[str, str] = {
    "Dashboard": "view.dashboards",
    "Analytics": "view.dashboards",
    "Map and location": "view.dashboards",
    "Road condition index": "view.dashboards",
    "Road trends": "view.dashboards",
    "New inspection": "inspect.create",
    "Camera snapshot": "inspect.create",
    "Video (optional)": "inspect.create",
    "Live camera (optional)": "inspect.create",
    "Survey mode": "inspect.create",
    "Labelling (Egyptian set)": "inspect.create",
    "Review": "review.detections",
    "Defect register": "review.detections",
    "Risk alerts": "reports.approve",
    "Risk ranking": "reports.approve",
    "History": "view.reports",
    "Reports": "view.reports",
    "Roads and segments": "view.records",
    "Threshold trade-off": "settings.manage",
    "Model card": "view.reports",
    "Backup and sync": "settings.manage",
    "About": "view.dashboards",
}

# Pages that write to the database or the disk. Open demo mode refuses these even though
# it allows an inspection: a demonstration store should not be repairable or restorable by
# whoever opens the link.
DEMO_BLOCKED_PERMISSIONS = ("users.manage", "settings.manage")

DEMO_NAME = "demo (no accounts configured)"

# PBKDF2 parameters. 240,000 iterations of SHA-256 is the OWASP figure for this family at
# the time of writing; it is stored inside each hash so raising it later is a one-line
# change that old passwords still verify against.
PBKDF2_ITERATIONS = 240_000
PBKDF2_ALGORITHM = "sha256"


class AuthError(Exception):
    """A refusal with a sentence a person can read."""


# -- storage ----------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    display_name  TEXT NOT NULL,
    role          TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    created_by    TEXT,
    disabled      INTEGER NOT NULL DEFAULT 0
);

-- Who did what through the interface. Append-only by trigger, like the review trail: an
-- access log that can be edited is not an access log.
CREATE TABLE IF NOT EXISTS auth_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    actor      TEXT NOT NULL,
    role       TEXT,
    action     TEXT NOT NULL,
    detail     TEXT
);

CREATE TRIGGER IF NOT EXISTS auth_events_no_update
BEFORE UPDATE ON auth_events
BEGIN
    SELECT RAISE(ABORT, 'auth_events is append-only: an access record is never rewritten');
END;

CREATE TRIGGER IF NOT EXISTS auth_events_no_delete
BEFORE DELETE ON auth_events
BEGIN
    SELECT RAISE(ABORT, 'auth_events is append-only: an access record is never deleted');
END;
"""


def init_auth(db_path=None) -> None:
    """Create the user and access-log tables. Safe to call on every run."""
    with database.connect(db_path) as connection:
        connection.executescript(SCHEMA)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# -- passwords --------------------------------------------------------------

def hash_password(password: str, *, iterations: int = PBKDF2_ITERATIONS, salt: bytes | None = None) -> str:
    """Hash a password into a self-describing string.

    ``pbkdf2_sha256$iterations$salt_hex$hash_hex`` - the parameters travel with the hash,
    so a stored password can be re-hashed at a higher cost later without a schema change.
    """
    if not password or len(password) < 8:
        raise AuthError("A password needs at least 8 characters.")
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac(PBKDF2_ALGORITHM, password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_{PBKDF2_ALGORITHM}${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Constant-time check of a password against a stored hash. Never raises on garbage."""
    try:
        algorithm, iterations, salt_hex, hash_hex = stored.split("$")
        if not algorithm.startswith("pbkdf2_"):
            return False
        digest = hashlib.pbkdf2_hmac(
            algorithm.split("_", 1)[1], password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations)
        )
    except (ValueError, AttributeError):
        return False
    return hmac.compare_digest(digest.hex(), hash_hex)


# -- users ------------------------------------------------------------------

def create_user(
    username: str,
    display_name: str,
    role: str,
    password: str,
    *,
    created_by: str | None = None,
    db_path=None,
) -> dict:
    """Add a user. The role must be one of the five, and the username is unique."""
    init_auth(db_path)
    username = (username or "").strip()
    if not username:
        raise AuthError("A username is required.")
    if role not in ROLES:
        raise AuthError(f"'{role}' is not one of the five roles: {', '.join(ROLES)}.")
    password_hash = hash_password(password)
    with database.connect(db_path) as connection:
        existing = connection.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
        if existing:
            raise AuthError(f"The username '{username}' is already taken.")
        connection.execute(
            "INSERT INTO users (username, display_name, role, password_hash, created_at, created_by) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (username, (display_name or username).strip(), role, password_hash, _now(), created_by),
        )
    record_event(username, role, "user_created", f"role {role}, created by {created_by or 'nobody'}", db_path=db_path)
    return get_user(username, db_path=db_path)


def get_user(username: str, db_path=None) -> dict | None:
    with database.connect(db_path) as connection:
        row = connection.execute(
            "SELECT id, username, display_name, role, created_at, created_by, disabled FROM users WHERE username = ?",
            ((username or "").strip(),),
        ).fetchone()
    return dict(row) if row else None


def list_users(db_path=None) -> list[dict]:
    with database.connect(db_path) as connection:
        rows = connection.execute(
            "SELECT id, username, display_name, role, created_at, created_by, disabled FROM users ORDER BY username"
        ).fetchall()
    return [dict(row) for row in rows]


def count_users(db_path=None) -> int:
    with database.connect(db_path) as connection:
        return int(connection.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"])


def set_role(username: str, role: str, *, actor: str | None = None, db_path=None) -> dict:
    if role not in ROLES:
        raise AuthError(f"'{role}' is not one of the five roles: {', '.join(ROLES)}.")
    with database.connect(db_path) as connection:
        cursor = connection.execute("UPDATE users SET role = ? WHERE username = ?", (role, username))
        if cursor.rowcount == 0:
            raise AuthError(f"There is no user called '{username}'.")
    record_event(username, role, "role_changed", f"set to {role} by {actor or 'nobody'}", db_path=db_path)
    return get_user(username, db_path=db_path)


def set_disabled(username: str, disabled: bool, *, actor: str | None = None, db_path=None) -> dict:
    with database.connect(db_path) as connection:
        cursor = connection.execute("UPDATE users SET disabled = ? WHERE username = ?", (1 if disabled else 0, username))
        if cursor.rowcount == 0:
            raise AuthError(f"There is no user called '{username}'.")
    record_event(username, None, "user_disabled" if disabled else "user_enabled", f"by {actor or 'nobody'}", db_path=db_path)
    return get_user(username, db_path=db_path)


def delete_user(username: str, *, actor: str | None = None, db_path=None) -> bool:
    with database.connect(db_path) as connection:
        cursor = connection.execute("DELETE FROM users WHERE username = ?", (username,))
    if cursor.rowcount:
        record_event(username, None, "user_deleted", f"by {actor or 'nobody'}", db_path=db_path)
    return bool(cursor.rowcount)


def authenticate(username: str, password: str, db_path=None) -> dict:
    """Check a username and password, or raise with a reason that does not leak which part failed."""
    init_auth(db_path)
    with database.connect(db_path) as connection:
        row = connection.execute(
            "SELECT id, username, display_name, role, password_hash, disabled FROM users WHERE username = ?",
            ((username or "").strip(),),
        ).fetchone()
    # One message for both cases on purpose: saying "no such user" tells an attacker which
    # usernames exist.
    failure = AuthError("That username and password do not match an account.")
    if row is None:
        # Still spend the hashing time, so a missing user is not faster than a wrong password.
        verify_password(password or "", hash_password("placeholder-password", iterations=PBKDF2_ITERATIONS))
        record_event(username or "(blank)", None, "login_failed", "no such user", db_path=db_path)
        raise failure
    if not verify_password(password or "", row["password_hash"]):
        record_event(row["username"], row["role"], "login_failed", "wrong password", db_path=db_path)
        raise failure
    if row["disabled"]:
        record_event(row["username"], row["role"], "login_failed", "account disabled", db_path=db_path)
        raise AuthError("That account is disabled. Ask an administrator to enable it.")
    record_event(row["username"], row["role"], "login", "signed in", db_path=db_path)
    return {key: row[key] for key in ("id", "username", "display_name", "role")}


# -- access log -------------------------------------------------------------

def record_event(actor: str, role: str | None, action: str, detail: str | None = None, db_path=None) -> None:
    """Append one access-log row. Never raises: a log write must not break a login."""
    try:
        init_auth(db_path)
        with database.connect(db_path) as connection:
            connection.execute(
                "INSERT INTO auth_events (created_at, actor, role, action, detail) VALUES (?, ?, ?, ?, ?)",
                (_now(), actor or "(unknown)", role, action, detail),
            )
    except Exception:  # noqa: BLE001 - see docstring
        pass


def events(limit: int = 50, db_path=None) -> list[dict]:
    init_auth(db_path)
    with database.connect(db_path) as connection:
        rows = connection.execute(
            "SELECT created_at, actor, role, action, detail FROM auth_events ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(row) for row in rows]


# -- the current identity ---------------------------------------------------

def mode(db_path=None) -> str:
    """``"accounts"`` when a user store exists, ``"demo"`` when it does not."""
    init_auth(db_path)
    return "accounts" if count_users(db_path) > 0 else "demo"


def demo_read_only() -> bool:
    """Whether a deployment has asked for a read-only demonstration."""
    return os.environ.get("RIP_DEMO_READ_ONLY", "").strip() in {"1", "true", "yes"}


def demo_identity() -> dict:
    """The identity the application acts as while there is no user store.

    Inspector-level, so the demonstration can still run an inspection, and never an
    administrator: the administrative permissions are refused in demo mode by
    ``permissions_for`` rather than by trusting a page to check.
    """
    return {"id": None, "username": "demo", "display_name": DEMO_NAME, "role": INSPECTOR}


def permissions_for(role: str) -> tuple[str, ...]:
    """The permissions a role holds. Unknown roles hold nothing."""
    return ROLE_PERMISSIONS.get(role, ())


def can(role: str, permission: str, *, demo: bool = False) -> bool:
    """Whether a role may do something, with the demo restriction applied on top."""
    if demo and permission in DEMO_BLOCKED_PERMISSIONS:
        return False
    if demo and demo_read_only() and permission == "inspect.create":
        return False
    return permission in permissions_for(role)


def page_permission(page: str) -> str | None:
    """The permission a page needs, or None when the page has no entry."""
    return PAGE_PERMISSIONS.get(page)


def check_page(page: str, identity: dict | None = None, db_path=None) -> tuple[bool, str]:
    """Whether this identity may open this page, and why not when it may not.

    A page with no permission mapping is **refused**, not allowed: the safe default for an
    access control is to deny, and the test that every page is mapped is what keeps that
    from becoming a trap.
    """
    identity = identity or current_identity(db_path)
    demo = identity.get("id") is None
    permission = page_permission(page)
    if permission is None:
        return False, (
            f"The page '{page}' has no permission mapped to it, so it is refused. Add it to "
            "app/auth.py PAGE_PERMISSIONS with the permission it needs."
        )
    if can(identity["role"], permission, demo=demo):
        return True, ""
    if demo and permission in DEMO_BLOCKED_PERMISSIONS:
        return False, (
            f"**{page}** needs the `{permission}` permission, and this is the open demonstration: there are no "
            "accounts yet, so the demo identity is an inspector and administrative pages are refused. Create an "
            "administrator account to use it."
        )
    if demo and demo_read_only() and permission == "inspect.create":
        return False, (
            f"**{page}** is turned off in this demonstration: it is running read-only (`RIP_DEMO_READ_ONLY`). "
            "Every dashboard, report and register is still available."
        )
    return False, (
        f"**{page}** needs the `{permission}` permission. Your role is **{identity['role']}**, which does not hold it."
    )


def allowed_pages(pages: list[str], identity: dict | None = None, db_path=None) -> list[str]:
    """The subset of pages this identity may open, in the order given."""
    identity = identity or current_identity(db_path)
    return [page for page in pages if check_page(page, identity, db_path=db_path)[0]]


# The identity the Streamlit application is acting as for the current run. It lives here
# rather than in the page module so that a page cannot forget to set it, and it is a
# module-level dict for the same reason the interface language is: Streamlit reruns the
# script and this has to survive the rerun.
_CURRENT: dict = {"identity": None}


def current_identity(db_path=None) -> dict:
    """Who the application is acting as right now.

    Set by ``set_current`` after a sign-in, or by the application on every run when there
    is no user store. With no identity set and accounts existing, the answer is the
    nobody identity: no permissions at all.
    """
    if _CURRENT["identity"] is not None:
        return _CURRENT["identity"]
    if mode(db_path) == "demo":
        return demo_identity()
    return {"id": None, "username": "", "display_name": "not signed in", "role": ""}


def set_current(identity: dict | None) -> None:
    _CURRENT["identity"] = identity


def sign_out() -> None:
    _CURRENT["identity"] = None


def _main(argv: list[str] | None = None) -> int:
    """Command line: create an account, change a role, list the accounts.

    This is the bootstrap path. The application refuses to invent an administrator, so the
    first account is made here, deliberately, by somebody with access to the machine:

        python -m app.auth create --username eslam --name "Eslam Hassan" --role Administrator
        python -m app.auth list
        python -m app.auth role --username eslam --role Supervisor
    """
    import argparse
    import getpass
    import sys

    parser = argparse.ArgumentParser(description="Manage the accounts of the inspection platform.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    create = subparsers.add_parser("create", help="add an account")
    create.add_argument("--username", required=True)
    create.add_argument("--name", default=None, help="display name")
    create.add_argument("--role", required=True, choices=list(ROLES))
    create.add_argument("--password", default=None, help="omit to be prompted; a prompt is safer")
    create.add_argument("--db", default=None)

    listing = subparsers.add_parser("list", help="list the accounts")
    listing.add_argument("--db", default=None)

    role = subparsers.add_parser("role", help="change a role")
    role.add_argument("--username", required=True)
    role.add_argument("--role", required=True, choices=list(ROLES))
    role.add_argument("--db", default=None)

    args = parser.parse_args(argv)

    if args.command == "create":
        password = args.password or getpass.getpass("Password: ")
        try:
            user = create_user(args.username, args.name or args.username, args.role, password, created_by="cli", db_path=args.db)
        except AuthError as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 1
        print(f"created {user['username']} ({user['display_name']}) with role {user['role']}")
        return 0

    if args.command == "list":
        init_auth(args.db)
        users = list_users(args.db)
        if not users:
            print("no accounts: the application runs in open demo mode")
            return 0
        for user in users:
            state = "disabled" if user["disabled"] else "active"
            print(f"{user['username']:<20} {user['role']:<15} {state:<9} {user['display_name']}")
        return 0

    if args.command == "role":
        try:
            user = set_role(args.username, args.role, actor="cli", db_path=args.db)
        except AuthError as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 1
        print(f"{user['username']} is now {user['role']}")
        return 0

    return 2


if __name__ == "__main__":
    import sys as _sys

    _sys.exit(_main())
