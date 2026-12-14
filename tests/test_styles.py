"""Tests for the design system: the components every page shares.

These are not pixel tests. They check the two things a page can silently get wrong when the
design system changes: a header that loses its status line, and an empty state that loses the
sentence telling a reader what to do first.
"""

from __future__ import annotations

from app import design as styles


def test_the_stylesheet_carries_the_tokens_and_hides_streamlit_chrome():
    assert "--rip-primary" in styles.CSS
    assert "#MainMenu" in styles.CSS
    assert 'data-testid="stAppDeployButton"' in styles.CSS
    # The sidebar's own collapse control is part of the layout, so the header is not hidden.
    assert '[data-testid="stHeader"] { display: none' not in styles.CSS


def test_a_header_keeps_its_status_line_when_one_is_given():
    plain = styles.page_header_html("Dashboard", "What this page is")
    assert "<h1>Dashboard</h1>" in plain
    assert "rip-hero-status" not in plain

    with_status = styles.page_header_html("Dashboard", "What this page is", "12 records")
    assert "12 records" in with_status
    assert "rip-hero-status" in with_status


def test_an_empty_state_says_what_the_page_is_for_and_what_to_do_first():
    html = styles.empty_state_html("No records yet", "Every figure comes from stored records.", "Start with New inspection.")
    assert "No records yet" in html
    assert "Every figure comes from stored records." in html
    assert "Start with New inspection." in html


def test_the_brand_and_navigation_labels_come_from_the_same_stylesheet():
    assert "rip-brand-name" in styles.brand_html("Road Inspection", "Descriptor")
    assert "rip-nav-label" in styles.nav_label_html("Roads")


def test_severity_badges_always_carry_a_word_as_well_as_a_colour():
    html = styles.severity_badge_html("High", 88)
    assert "High severity" in html
    assert "88/100" in html
    assert "rip-badge-high" in html
