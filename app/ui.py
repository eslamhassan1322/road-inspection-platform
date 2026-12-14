"""Page furniture that every page shares, so no page invents its own heading.

Why this module exists: pages used to start with whatever each one chose - a subheader here, a
bare caption there, nothing at all on several. A reader moving between them could not tell
whether they had landed somewhere new. Every page now opens with the same header from the same
design system, and this is the one place that decides what it looks like.
"""

from __future__ import annotations

from app import design as styles


def header(streamlit_module, title: str, subtitle: str, status: str | None = None) -> None:
    """Draw the page header: what the page is, in one line, and a status line where it helps."""
    draw = getattr(styles, "page_header_html", None)
    if draw is None:  # a design module older than this file: degrade, do not raise
        streamlit_module.subheader(title)
        streamlit_module.caption(subtitle)
        return
    streamlit_module.markdown(draw(title, subtitle, status), unsafe_allow_html=True)


def empty(streamlit_module, title: str, body: str, hint: str | None = None) -> None:
    """Draw the empty state a page shows when it has nothing yet."""
    draw = getattr(styles, "empty_state_html", None)
    if draw is None:  # a design module older than this file: degrade, do not raise
        streamlit_module.markdown(f"**{title}**")
        streamlit_module.caption(body)
        return
    streamlit_module.markdown(draw(title, body, hint), unsafe_allow_html=True)
