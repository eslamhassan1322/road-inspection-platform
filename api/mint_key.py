"""Mint an API key for the Road Inspection Platform API.

    python -m api.mint_key --label inspector
    python -m api.mint_key --label viewer --scopes read

It prints a random key once and the line to paste into ``RIP_API_KEYS``. The key
is not stored anywhere by this command: whoever runs it decides where it lives.
"""

from __future__ import annotations

import argparse
import secrets

from api.settings import READ, WRITE


def mint_key(label: str, scopes: tuple[str, ...] = (READ, WRITE)) -> str:
    """A URL-safe random key. 32 bytes of entropy, about 43 characters."""
    return secrets.token_urlsafe(32)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m api.mint_key", description=__doc__.splitlines()[0])
    parser.add_argument("--label", default="inspector", help="who this key is for; it is written on every record")
    parser.add_argument(
        "--scopes",
        default=f"{READ}+{WRITE}",
        help=f"scopes joined by +, from {READ} and {WRITE} (default: {READ}+{WRITE})",
    )
    args = parser.parse_args(argv)

    scopes = tuple(part.strip() for part in args.scopes.split("+") if part.strip())
    unknown = set(scopes) - {READ, WRITE}
    if unknown:
        parser.error(f"unknown scope(s) {sorted(unknown)}; use {READ}, {WRITE}, or {READ}+{WRITE}")
    if not args.label.strip():
        parser.error("--label cannot be empty; it is what the record will show")

    key = mint_key(args.label, scopes)
    print("New API key (shown once):")
    print(f"  {key}")
    print()
    print("Add it to the environment, together with any keys you already have:")
    print(f'  RIP_API_KEYS="{args.label.strip()}:{"+".join(scopes)}:{key}"')
    print()
    print("Then start the API:  uvicorn api.main:app --host 127.0.0.1 --port 8000")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
