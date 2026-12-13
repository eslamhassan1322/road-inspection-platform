"""Dated copies of the SQLite database, and a restore that proves itself.

Why this module exists: the inspection records are the only irreplaceable thing
in this project. The code, the weights and the datasets can all be rebuilt; a
year of inspections cannot. Two rules follow from that.

1. A copy is taken with SQLite's own online backup API, not with a file copy.
   A file copy of a database that is open can be a half-written file, which is
   exactly the copy that fails when it is needed.
2. A copy is opened and checked before it is trusted, and a restore checks the
   copy first and keeps the file it replaces. Nothing here destroys a database
   without a verified backup of it existing.

The CLI is deliberately small:

    python -m app.backup                 # take a copy now
    python -m app.backup list            # what copies exist
    python -m app.backup verify FILE     # check one
    python -m app.backup restore FILE    # put one back (asks first)
    python -m app.backup prune --keep 30 # drop the oldest beyond a limit
"""

from __future__ import annotations

import argparse
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from app.config import DATA_DIR, DB_PATH

# Copies live next to the database, under data/, which is gitignored: they are
# the user's data, not source code.
DEFAULT_BACKUP_DIR = DATA_DIR / "backups"
PREFIX = "inspections-"
SUFFIX = ".db"
# How many copies are kept before the oldest are dropped. A copy is small (a few
# hundred kilobytes for a year of inspections), so this is generous.
KEEP_BACKUPS = 30

# The tables a usable copy must contain. A file that is missing any of them is
# not this application's database and is refused.
REQUIRED_TABLES = ("inspections", "detections")


class BackupError(RuntimeError):
    """Raised when a copy cannot be made, verified or restored."""


def _resolve_db(db_path: Path | str | None) -> Path:
    return Path(db_path) if db_path else Path(DB_PATH)


def _resolve_dir(backup_dir: Path | str | None) -> Path:
    return Path(backup_dir) if backup_dir else Path(DEFAULT_BACKUP_DIR)


def _timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def backup_database(
    db_path: Path | str | None = None,
    backup_dir: Path | str | None = None,
    label: str | None = None,
) -> dict:
    """Write a consistent copy of the database and return what was written.

    The copy is verified before this returns, so a caller may rely on the file
    being readable. Raises ``BackupError`` when the source does not exist or the
    copy fails its check - a silent failure here would be worse than a loud one.
    """
    source = _resolve_db(db_path)
    if not source.is_file():
        raise BackupError(f"No database at {source}, so there is nothing to copy.")

    directory = _resolve_dir(backup_dir)
    directory.mkdir(parents=True, exist_ok=True)
    stem = f"{PREFIX}{_timestamp()}"
    if label:
        safe = "".join(character if character.isalnum() or character in "-_" else "-" for character in label)
        stem = f"{stem}-{safe.strip('-')}"
    destination = directory / f"{stem}{SUFFIX}"
    # Two copies in the same second must not overwrite each other.
    counter = 1
    while destination.exists():
        destination = directory / f"{stem}-{counter}{SUFFIX}"
        counter += 1

    # The online backup API produces a consistent file even while the database is
    # open. A shutil.copy2 here would be the bug this module exists to avoid.
    with sqlite3.connect(source) as origin, sqlite3.connect(destination) as copy:
        origin.backup(copy)

    verified = verify_backup(destination)
    return {
        "path": str(destination),
        "source": str(source),
        "bytes": destination.stat().st_size,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **verified,
    }


def verify_backup(path: Path | str) -> dict:
    """Open a copy and report what is in it. Raises when it is not usable."""
    candidate = Path(path)
    if not candidate.is_file():
        raise BackupError(f"No file at {candidate}.")
    try:
        with sqlite3.connect(f"file:{candidate}?mode=ro", uri=True) as connection:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
            counts = {}
            for table in REQUIRED_TABLES:
                if table in tables:
                    counts[table] = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    except sqlite3.DatabaseError as error:
        raise BackupError(f"{candidate} is not a readable SQLite database: {error}") from error

    if integrity != "ok":
        raise BackupError(f"{candidate} failed its integrity check: {integrity}")
    missing = [table for table in REQUIRED_TABLES if table not in tables]
    if missing:
        raise BackupError(f"{candidate} is missing the table(s) {', '.join(missing)}; it is not this app's database.")
    return {"integrity": integrity, "counts": counts}


def list_backups(backup_dir: Path | str | None = None) -> list[dict]:
    """Every copy in the backup directory, newest first."""
    directory = _resolve_dir(backup_dir)
    if not directory.is_dir():
        return []
    entries = []
    for path in sorted(directory.glob(f"{PREFIX}*{SUFFIX}")):
        stat = path.stat()
        entries.append(
            {
                "path": str(path),
                "name": path.name,
                "bytes": stat.st_size,
                "modified_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(timespec="seconds"),
            }
        )
    entries.sort(key=lambda entry: entry["modified_at"], reverse=True)
    return entries


def restore_database(
    backup_path: Path | str,
    db_path: Path | str | None = None,
    confirm: bool = False,
) -> dict:
    """Replace the live database with a verified copy.

    ``confirm`` must be True: this is the one function in the project that
    overwrites records, and it should never happen because a script ran. Before
    the live file is replaced, a copy of it is written, so a restore can itself
    be undone.
    """
    if not confirm:
        raise BackupError("Refusing to overwrite the database without confirm=True.")
    source = Path(backup_path)
    # Verify before touching anything: a bad copy must not cost the live file.
    checked = verify_backup(source)

    target = _resolve_db(db_path)
    previous = None
    if target.is_file():
        previous = backup_database(target, label="before-restore")["path"]

    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    restored = verify_backup(target)
    return {
        "database": str(target),
        "restored_from": str(source),
        "previous_copy": previous,
        **restored,
        "source_counts": checked["counts"],
    }


def prune(keep: int = KEEP_BACKUPS, backup_dir: Path | str | None = None) -> list[str]:
    """Delete the oldest copies beyond ``keep``. Returns the paths removed."""
    if keep < 1:
        raise BackupError("keep must be at least 1, so a copy always survives.")
    entries = list_backups(backup_dir)
    removed = []
    for entry in entries[keep:]:
        Path(entry["path"]).unlink()
        removed.append(entry["path"])
    return removed


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.backup", description=__doc__.splitlines()[0])
    parser.add_argument("--db", dest="db_path", default=None, help="database file (default: the app's own)")
    parser.add_argument("--dir", dest="backup_dir", default=None, help="backup folder (default: data/app/backups)")
    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser("backup", help="take a copy now")
    subparsers.add_parser("list", help="list the copies")
    verify_parser = subparsers.add_parser("verify", help="check one copy")
    verify_parser.add_argument("file")
    restore_parser = subparsers.add_parser("restore", help="put a copy back")
    restore_parser.add_argument("file")
    restore_parser.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    prune_parser = subparsers.add_parser("prune", help="drop the oldest copies")
    prune_parser.add_argument("--keep", type=int, default=KEEP_BACKUPS)

    args = parser.parse_args(argv)
    command = args.command or "backup"
    try:
        if command == "backup":
            result = backup_database(args.db_path, args.backup_dir)
            print(f"Copy written and verified: {result['path']}")
            print(f"  {result['bytes']} bytes, rows: {result['counts']}")
        elif command == "list":
            entries = list_backups(args.backup_dir)
            if not entries:
                print("No copies yet.")
            for entry in entries:
                print(f"{entry['modified_at']}  {entry['bytes']:>9} bytes  {entry['path']}")
        elif command == "verify":
            print(verify_backup(args.file))
        elif command == "restore":
            if not args.yes:
                answer = input(f"Replace the live database with {args.file}? Type yes to continue: ").strip().lower()
                if answer != "yes":
                    print("Nothing was changed.")
                    return 1
            result = restore_database(args.file, args.db_path, confirm=True)
            print(f"Restored {result['database']} from {result['restored_from']}")
            print(f"  previous database kept at: {result['previous_copy']}")
            print(f"  rows now: {result['counts']}")
        elif command == "prune":
            removed = prune(args.keep, args.backup_dir)
            print(f"Removed {len(removed)} old copy(ies).")
    except BackupError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
