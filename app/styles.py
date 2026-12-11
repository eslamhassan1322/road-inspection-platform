"""The application's look: one stylesheet, injected once per page load.

Keeping the CSS in one file rather than scattered through the page code means
the visual identity is consistent and can be changed in one place. Three rules
guided the choices, because accessibility is a stated requirement of the
project:

1. **Contrast.** Body text is near-black (#1b1f24) on white, about 16:1. The
   severity badges use dark text on a light tint of their colour rather than
   white text on a saturated colour, because the saturated versions fall below
   the WCAG 2.2 AA 4.5:1 ratio for normal text.
2. **Never colour alone.** Every badge and status shows a word as well as a
   colour, and the text is what carries the meaning.
3. **No hidden focus.** Focus outlines are left visible and slightly thickened,
   so keyboard navigation can be followed on screen.

The colours are also chosen to survive the common forms of colour blindness:
the severity ramp varies in lightness, not only in hue.
"""

PRIMARY = "#1f4e79"
PRIMARY_LIGHT = "#eaf1f8"
TEXT = "#1b1f24"
MUTED = "#4a5361"
BORDER = "#d7dee7"

# Severity colours: a light background with dark text, so the contrast ratio is
# comfortable at small sizes. The word is always shown next to the colour.
SEVERITY_STYLES = {
    "High": ("#fbe3e0", "#8c1d18"),
    "Medium": ("#fdf0d5", "#6b4a00"),
    "Low": ("#e4f2e6", "#1d5b2c"),
}

CSS = f"""
<style>
  /* Typography: one family, a comfortable reading size, generous line height. */
  /* Typography only. Colour is left to the theme: forcing a colour on every
     Streamlit element also recolours the text inside filled buttons, which made
     their labels dark-on-dark and invisible. */
  html, body {{
      font-family: "Segoe UI", "Inter", system-ui, -apple-system, sans-serif;
  }}
  .block-container {{ padding-top: 2.2rem; padding-bottom: 3rem; max-width: 1200px; }}

  /* The page header band. */
  .rip-hero {{
      background: linear-gradient(135deg, {PRIMARY} 0%, #2d6aa3 100%);
      color: #ffffff;
      padding: 1.4rem 1.6rem;
      border-radius: 14px;
      margin-bottom: 1.4rem;
  }}
  .rip-hero h1 {{ color: #ffffff; font-size: 1.65rem; margin: 0 0 .35rem 0; letter-spacing: .2px; }}
  .rip-hero p {{ color: #e6eef7; margin: 0; font-size: .95rem; }}

  /* Cards used for results and small panels. */
  .rip-card {{
      background: #ffffff;
      border: 1px solid {BORDER};
      border-radius: 12px;
      padding: 1rem 1.1rem;
      margin-bottom: .9rem;
  }}
  .rip-card h3, .rip-card h4 {{ margin-top: 0; }}
  .rip-muted {{ color: {MUTED}; font-size: .88rem; }}

  /* Severity badges. Text plus colour, never colour alone. */
  .rip-badge {{
      display: inline-block;
      padding: .32rem .7rem;
      border-radius: 999px;
      font-weight: 600;
      font-size: .88rem;
      border: 1px solid rgba(0,0,0,.08);
  }}
  .rip-badge-high {{ background: {SEVERITY_STYLES['High'][0]}; color: {SEVERITY_STYLES['High'][1]}; }}
  .rip-badge-medium {{ background: {SEVERITY_STYLES['Medium'][0]}; color: {SEVERITY_STYLES['Medium'][1]}; }}
  .rip-badge-low {{ background: {SEVERITY_STYLES['Low'][0]}; color: {SEVERITY_STYLES['Low'][1]}; }}

  /* Small key/value rows for inspection metadata. */
  .rip-kv {{ display: flex; justify-content: space-between; gap: 1rem; padding: .28rem 0;
             border-bottom: 1px dashed {BORDER}; font-size: .92rem; }}
  .rip-kv:last-child {{ border-bottom: none; }}
  .rip-kv span:first-child {{ color: {MUTED}; }}
  .rip-kv span:last-child {{ font-weight: 600; text-align: right; }}

  /* A quiet notice used for the "inference unavailable" state. */
  .rip-notice {{
      background: #fdf0d5; border-left: 4px solid #b07d00; color: #4a3400;
      padding: .85rem 1rem; border-radius: 8px; font-size: .93rem;
  }}

  /* Keep focus visible for keyboard users. */
  a:focus-visible, button:focus-visible, input:focus-visible,
  select:focus-visible, textarea:focus-visible, [tabindex]:focus-visible {{
      outline: 3px solid #b07d00 !important;
      outline-offset: 2px !important;
  }}

  /* Sidebar: a slightly cooler background so it reads as navigation. */
  section[data-testid="stSidebar"] {{ background: {PRIMARY_LIGHT}; }}
  section[data-testid="stSidebar"] .stRadio label {{ font-size: .95rem; }}

  /* Protect Streamlit's icon fonts. They are ligature fonts: if a global font
     rule overrides them, the icon name prints as text ("arrow_right" instead of
     an arrow). Naming the font explicitly here keeps the icons as icons. */
  [data-testid="stIconMaterial"],
  span.material-symbols-rounded,
  span.material-icons,
  .material-symbols-rounded {{ font-family: "Material Symbols Rounded", "Material Icons" !important; }}

  /* Custom components: give their iframes a real height.
     A component that reports its own height can end up as an empty strip when
     the message arrives before the parent is listening, and the drawing canvas
     then has no room to render. A minimum height here is a safety net; the
     component still grows beyond it if it reports a taller body. */
  /* Both custom components below are switched off by default (see
     LABELLING_PAGE_ENABLED and LIVE_CAMERA_ENABLED in streamlit_app.py).
     When enabled they load their HTML but Streamlit renders the component
     iframe at zero height, so nothing is visible or clickable. These rules
     try to give the frame a height from the outside. They did NOT fix it when
     tested on 2026-12-11: the iframe still measured 0px, so the height has to
     come from the component protocol, not from CSS. Kept as a starting point
     for whoever picks this up. */
  iframe[title$="annotator"] {{ min-height: 860px !important; height: 860px !important; }}
  iframe[title$="live_camera"] {{ min-height: 430px !important; height: 430px !important; }}

  /* Hide Streamlit's own toolbar: its icons come from a web font, and when that
     font is blocked the icon names appear as stray text over the interface. */
  [data-testid="stToolbar"], [data-testid="stDecoration"], footer {{ display: none !important; }}

  /* Tighten the gap above download buttons so they sit with their table. */
  div[data-testid="stDownloadButton"] {{ margin-top: .2rem; }}
</style>
"""


def inject(streamlit_module) -> None:
    """Add the stylesheet to the current page.

    ``streamlit_module`` is passed in rather than imported here, so this file
    stays importable (and testable) without a running Streamlit session.
    """
    streamlit_module.markdown(CSS, unsafe_allow_html=True)


def severity_badge_html(level: str, score: float | None = None) -> str:
    """The HTML for a severity badge, with the score in the label.

    The score is included in the text, not only in the width or colour of a bar,
    so the information survives a screen reader or a black-and-white print.
    """
    css_class = {"High": "high", "Medium": "medium"}.get(level, "low")
    score_text = f" ({score:.0f}/100)" if score is not None else ""
    return f'<span class="rip-badge rip-badge-{css_class}">{level} severity{score_text}</span>'
