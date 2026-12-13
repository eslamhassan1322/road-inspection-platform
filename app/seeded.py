"""Say, on any page that shows seeded rows, how many of them are seeded.

The promise is that a seeded number cannot pass as a measured one. That is only kept if every page
that displays one says so, which is why this is a module rather than a habit: the History page
counts the rows on the page, and the pages that summarise the whole database count what the ranking
or the score was actually computed from.
"""

from __future__ import annotations

import streamlit as st

from app import database


def counts_banner(noun: str = "inspection record", table: str = "inspections", db_path=None) -> None:
    """Warn with a count when the table a page's numbers come from holds seeded rows."""
    counts = database.seeded_counts(db_path=db_path).get(table)
    if not counts or not counts["seeded"]:
        return
    names = ", ".join(sorted(database.seeded_names(db_path=db_path))) or "unknown seed"
    st.warning(
        f"**{counts['seeded']} of the {counts['total']} {noun}(s) in this database are seeded demo rows**, not "
        f"measured ones (seed: {names}). Every figure on this page is computed from those rows too, so treat it as a "
        "demonstration of the arithmetic rather than a measurement of a road."
    )
