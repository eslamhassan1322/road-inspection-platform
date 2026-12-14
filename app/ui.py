"""Page furniture that every page shares, so no page invents its own heading.

Why this module exists: pages used to start with whatever each one chose - a subheader here, a
bare caption there, nothing at all on several. A reader moving between them could not tell
whether they had landed somewhere new. Every page now opens with the same header from the same
design system, and this is the one place that decides what it looks like.
"""

from __future__ import annotations

from app import styles


def header(streamlit_module, title: str, subtitle: str, status: str | None = None) -> None:
    """Draw the page header: what the page is, in one line, and a status line where it helps."""
    streamlit_module.markdown(
        styles.page_header_html(title, subtitle, status),
        unsafe_allow_html=True,
    )


def empty(streamlit_module, title: str, body: str, hint: str | None = None) -> None:
    """Draw the empty state a page shows when it has nothing yet."""
    streamlit_module.markdown(
        styles.empty_state_html(title, body, hint),
        unsafe_allow_html=True,
    )
