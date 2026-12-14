"""The pages must not promise persistence the deployment cannot keep.

Streamlit Cloud gives the container an ephemeral filesystem, so the SQLite store is rebuilt
whenever the app restarts or wakes. The History page used to say "The history survives
restarts", which is true on a laptop and false on the deployment a committee will look at.
These tests pin the two cases apart and stop the old claim coming back.
"""

from __future__ import annotations

from pathlib import Path

from app import config


def test_a_hosted_store_says_it_is_rebuilt_and_a_local_one_says_it_survives(monkeypatch):
    monkeypatch.setenv("RIP_STORE_EPHEMERAL", "1")
    hosted = config.store_lifetime_note()
    assert "rebuilt" in hosted
    assert "empty history" in hosted
    assert "not a fault" in hosted or "rather than a fault" in hosted

    monkeypatch.setenv("RIP_STORE_EPHEMERAL", "0")
    local = config.store_lifetime_note()
    assert "survive" in local.lower() or "persist across restarts" in local
    assert hosted != local


def test_the_short_line_for_an_empty_state_names_the_lifetime(monkeypatch):
    monkeypatch.setenv("RIP_STORE_EPHEMERAL", "1")
    assert "rebuilt" in config.store_lifetime_short()
    monkeypatch.setenv("RIP_STORE_EPHEMERAL", "0")
    assert "survive a restart" in config.store_lifetime_short()


def test_no_page_claims_the_history_survives_restarts():
    root = Path(__file__).resolve().parents[1]
    offenders = []
    for path in (root / "app").glob("*.py"):
        if "history survives restart" in path.read_text().lower():
            offenders.append(path.name)
    assert offenders == []
