"""The application's design system: tokens, one stylesheet, and the small HTML pieces pages share.

Why one file: a page that carries its own CSS drifts from its neighbours within a week, and
the application then looks like several applications. Everything visual lives here, and every
page inherits it. Page code asks for a component (a header, an empty state, a badge) instead
of writing markup.

The system is deliberately small: a type scale, a spacing scale, a handful of colour tokens,
one radius scale. A small system is the one that survives a deadline.

Three rules from the project's accessibility requirement still govern the choices:

1. **Contrast.** Body text is near-black on white. Severity badges use dark text on a light
   tint of their colour rather than white on a saturated colour, because the saturated
   versions fall below the WCAG 2.2 AA 4.5:1 ratio for normal text.
2. **Never colour alone.** Every badge and status shows a word as well as a colour, and the
   text is what carries the meaning.
3. **No hidden focus.** Focus outlines stay visible and slightly thickened, so keyboard
   navigation can be followed on screen.
"""

from __future__ import annotations

from string import Template

# Which revision of the design system a running deployment actually loaded. Shown in the
# sidebar so a stale deployment can be told apart from a current one by looking at a screenshot.
DESIGN_VERSION = "2026.12.14-r2"

# -- tokens -----------------------------------------------------------------
# Colour. Ink for text, muted for secondary text, line for borders, canvas for the page
# behind the cards, primary for the brand and the one filled action on a page.
INK = "#0f172a"
INK_SOFT = "#334155"
MUTED = "#3c4858"
LINE = "#e2e8f0"
LINE_STRONG = "#cbd5e1"
SURFACE = "#ffffff"
# The page surface is asphalt-toned rather than white, and the palette below is drawn from the
# subject: asphalt grey, road-marking white, and a warning yellow kept for severity alone.
ASPHALT = "#232a31"
ASPHALT_SOFT = "#333c45"
CANVAS = "#e9ecef"
GRAIN = "rgba(35, 42, 49, 0.045)"
ROAD_MARKING = "#f7f7f2"
ROAD_YELLOW = "#f2c200"
PRIMARY = "#1f4e79"
PRIMARY_STRONG = "#16395a"
PRIMARY_TINT = "#eaf1f8"
ACCENT = "#2d6aa3"
FOCUS = "#b07d00"

# Severity colours: a light background with dark text, so the contrast ratio is
# comfortable at small sizes. The word is always shown next to the colour.
SEVERITY_STYLES = {
    "High": ("#fbe3e0", "#8c1d18"),
    "Medium": ("#fdf0d5", "#6b4a00"),
    "Low": ("#e4f2e6", "#1d5b2c"),
}

# Type scale, in rem. Named by role, not by size, so a page asks for "caption" and the
# system decides how big a caption is.
TYPE = {
    "display": "1.9rem",
    "title": "1.35rem",
    "heading": "1.08rem",
    "body": "0.95rem",
    "small": "0.86rem",
    "caption": "0.79rem",
}

# Spacing scale, in rem: 4, 8, 12, 16, 24, 32 px.
SPACE = {"1": "0.25rem", "2": "0.5rem", "3": "0.75rem", "4": "1rem", "5": "1.5rem", "6": "2rem"}

RADIUS = {"sm": "8px", "md": "12px", "lg": "16px", "pill": "999px"}

CSS = Template("""
<style>
  :root {
    --rip-ink: $INK;
    --rip-ink-soft: $INK_SOFT;
    --rip-muted: $MUTED;
    --rip-line: $LINE;
    --rip-line-strong: $LINE_STRONG;
    --rip-surface: $SURFACE;
    --rip-canvas: $CANVAS;
    --rip-grain: $GRAIN;
    --rip-asphalt: $ASPHALT;
    --rip-asphalt-soft: $ASPHALT_SOFT;
    --rip-marking: $ROAD_MARKING;
    --rip-road-yellow: $ROAD_YELLOW;
    --rip-primary: $PRIMARY;
    --rip-primary-strong: $PRIMARY_STRONG;
    --rip-primary-tint: $PRIMARY_TINT;
    --rip-accent: $ACCENT;
    --rip-focus: $FOCUS;
    --rip-radius-sm: $RADIUS_SM;
    --rip-radius-md: $RADIUS_MD;
    --rip-radius-lg: $RADIUS_LG;
    --rip-space-1: $SPACE_1;
    --rip-space-2: $SPACE_2;
    --rip-space-3: $SPACE_3;
    --rip-space-4: $SPACE_4;
    --rip-space-5: $SPACE_5;
    --rip-space-6: $SPACE_6;
    --rip-type-display: $TYPE_DISPLAY;
    --rip-type-title: $TYPE_TITLE;
    --rip-type-heading: $TYPE_HEADING;
    --rip-type-body: $TYPE_BODY;
    --rip-type-small: $TYPE_SMALL;
    --rip-type-caption: $TYPE_CAPTION;
  }

  /* -- base ---------------------------------------------------------------- */
  html, body, [data-testid="stAppViewContainer"] {
      font-family: "Inter", "Segoe UI", system-ui, -apple-system, sans-serif;
      color: var(--rip-ink);
      /* Asphalt-toned surface with a grain at the threshold of visibility, so the page reads as
         road rather than paper. Everything that carries a sentence sits on a white card: the
         tint is never the background behind body text, which is what keeps contrast intact. */
      background-color: var(--rip-canvas);
      background-image: radial-gradient(var(--rip-grain) 1px, transparent 1px);
      background-size: 7px 7px;
  }
  .block-container {
      padding-top: 1.6rem;
      padding-bottom: 3.5rem;
      max-width: 1240px;
  }
  /* The type scale, applied to what pages actually emit: markdown headings. */
  .block-container h1 { font-size: var(--rip-type-display); font-weight: 700; letter-spacing: -0.015em; }
  .block-container h2 { font-size: var(--rip-type-title); font-weight: 650; letter-spacing: -0.01em;
                        margin: var(--rip-space-5) 0 var(--rip-space-2); }
  .block-container h3 { font-size: var(--rip-type-heading); font-weight: 650; margin: var(--rip-space-4) 0 var(--rip-space-2); }
  .block-container h4, .block-container h5 { font-size: var(--rip-type-body); font-weight: 650;
                        margin: var(--rip-space-3) 0 var(--rip-space-1); letter-spacing: 0.01em; }
  .block-container p, .block-container li, .block-container label { font-size: var(--rip-type-body); line-height: 1.55; }
  /* Captions carry real content on these pages - rules, caveats, what a number is not - so they
     are a reading colour, not a faded one. A defence room projector shows the difference. */
  .block-container [data-testid="stCaptionContainer"], .block-container small {
      font-size: var(--rip-type-small); color: var(--rip-muted); line-height: 1.55;
  }
  .block-container [data-testid="stCaptionContainer"] p { color: var(--rip-muted); font-size: var(--rip-type-small); }
  .block-container hr { margin: var(--rip-space-5) 0; border-color: var(--rip-line); }

  /* -- page header --------------------------------------------------------- */
  /* The header band is a strip of asphalt: a dashed centre line inset from its bottom edge, and
     one yellow edge marker. Both are quiet enough to sit behind a page title. */
  .rip-hero {
      position: relative;
      box-sizing: border-box;
      max-width: 100%;
      background:
        /* A fixed 52px tile repeated across, not a gradient stretched to 100%: stretching is what
           turned the dashes into uneven lengths at a narrow width. */
        repeating-linear-gradient(90deg, var(--rip-marking) 0 26px, transparent 26px 52px)
          0 calc(100% - 13px) / 52px 4px repeat-x,
        linear-gradient(135deg, var(--rip-asphalt) 0%, var(--rip-asphalt-soft) 100%);
      color: #ffffff;
      /* Extra room at the bottom so the status chip clears the lane line instead of resting on it. */
      padding: var(--rip-space-5) var(--rip-space-5) calc(var(--rip-space-5) + 20px);
      border-radius: var(--rip-radius-lg);
      border-left: 5px solid var(--rip-road-yellow);
      margin-bottom: var(--rip-space-4);
      box-shadow: 0 1px 3px rgba(15, 23, 42, 0.18);
  }
  .rip-hero h1 { color: #ffffff; font-size: var(--rip-type-display); margin: 0 0 var(--rip-space-1) 0; }
  .rip-hero p { color: #dbe7f3; margin: 0; font-size: var(--rip-type-body); max-width: 78ch; }
  .rip-hero-status {
      display: inline-flex; align-items: center; gap: var(--rip-space-2);
      margin-top: var(--rip-space-3); padding: 0.3rem 0.7rem;
      background: rgba(255, 255, 255, 0.14); border: 1px solid rgba(255, 255, 255, 0.25);
      border-radius: var(--rip-radius-pill); font-size: var(--rip-type-caption);
      letter-spacing: 0.02em; text-transform: uppercase; font-weight: 600; color: #ffffff;
  }

  /* -- cards --------------------------------------------------------------- */
  .rip-card {
      background: var(--rip-surface);
      border: 1px solid var(--rip-line);
      border-radius: var(--rip-radius-md);
      padding: var(--rip-space-4) var(--rip-space-4);
      margin-bottom: var(--rip-space-3);
      box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
  }
  .rip-card h3, .rip-card h4 { margin-top: 0; }
  .rip-muted { color: var(--rip-muted); font-size: var(--rip-type-small); }

  /* -- empty state --------------------------------------------------------- */
  .rip-empty {
      border: 1px dashed var(--rip-line-strong);
      border-radius: var(--rip-radius-md);
      background: var(--rip-surface);
      padding: var(--rip-space-5);
      margin: var(--rip-space-3) 0 var(--rip-space-4);
  }
  .rip-empty h4 { margin: 0 0 var(--rip-space-1) 0; font-size: var(--rip-type-body); font-weight: 650; color: var(--rip-ink); }
  .rip-empty p { margin: 0 0 var(--rip-space-1) 0; font-size: var(--rip-type-small); color: var(--rip-muted); }
  .rip-empty .rip-empty-hint { font-size: var(--rip-type-caption); color: var(--rip-muted); text-transform: none; }

  /* -- badges -------------------------------------------------------------- */
  .rip-badge {
      display: inline-block;
      padding: 0.28rem 0.65rem;
      border-radius: var(--rip-radius-pill);
      font-weight: 650;
      font-size: var(--rip-type-caption);
      border: 1px solid rgba(0, 0, 0, 0.08);
  }
  .rip-badge-high { background: $SEV_HIGH_BG; color: $SEV_HIGH_FG; }
  .rip-badge-medium { background: $SEV_MED_BG; color: $SEV_MED_FG; }
  .rip-badge-low { background: $SEV_LOW_BG; color: $SEV_LOW_FG; }

  /* -- key/value rows ------------------------------------------------------ */
  .rip-kv { display: flex; justify-content: space-between; gap: var(--rip-space-4); padding: 0.3rem 0;
            border-bottom: 1px dashed var(--rip-line); font-size: var(--rip-type-small); }
  .rip-kv:last-child { border-bottom: none; }
  .rip-kv span:first-child { color: var(--rip-muted); }
  .rip-kv span:last-child { font-weight: 600; text-align: right; font-variant-numeric: tabular-nums; }

  /* -- notices ------------------------------------------------------------- */
  .rip-notice {
      background: #fdf0d5; border-left: 4px solid var(--rip-focus); color: #4a3400;
      padding: var(--rip-space-3) var(--rip-space-4); border-radius: var(--rip-radius-sm);
      font-size: var(--rip-type-small);
  }

  /* -- metrics ------------------------------------------------------------- */
  [data-testid="stMetric"] {
      background: var(--rip-surface);
      border: 1px solid var(--rip-line);
      border-radius: var(--rip-radius-md);
      padding: var(--rip-space-3) var(--rip-space-4);
      box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
  }
  [data-testid="stMetricLabel"] p {
      font-size: 0.8rem !important; letter-spacing: 0.01em;
      color: var(--rip-muted) !important; font-weight: 600;
  }
  [data-testid="stMetricValue"] {
      font-size: 1.75rem; font-weight: 700; color: var(--rip-ink);
      font-variant-numeric: tabular-nums; line-height: 1.2;
  }
  [data-testid="stMetricDelta"] { font-size: var(--rip-type-caption); }

  /* -- tables -------------------------------------------------------------- */
  [data-testid="stDataFrame"], [data-testid="stTable"] {
      border: 1px solid var(--rip-line);
      border-radius: var(--rip-radius-md);
      /* Horizontal scrolling has to stay possible: a wide table is clipped, not fixed, by
         hiding its overflow. */
      overflow-x: auto;
      background: var(--rip-surface);
  }
  [data-testid="stDataFrame"] [role="columnheader"] {
      background: #e3e7ea !important;
      font-size: var(--rip-type-caption) !important;
      text-transform: uppercase; letter-spacing: 0.04em; font-weight: 650 !important;
      color: var(--rip-ink-soft) !important;
  }
  [data-testid="stDataFrame"] [role="gridcell"] { font-size: var(--rip-type-small) !important; }
  table { font-variant-numeric: tabular-nums; }

  /* -- controls ------------------------------------------------------------ */
  .stButton > button, .stDownloadButton > button, .stFormSubmitButton > button {
      border-radius: var(--rip-radius-sm);
      font-weight: 600;
      font-size: var(--rip-type-small);
      border: 1px solid var(--rip-line-strong);
      padding: 0.42rem 0.95rem;
      transition: background 120ms ease, border-color 120ms ease;
  }
  .stButton > button:hover, .stDownloadButton > button:hover { border-color: var(--rip-primary); color: var(--rip-primary); }
  .stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primary"] {
      background: var(--rip-primary); border-color: var(--rip-primary); color: #ffffff;
  }
  .stButton > button[kind="primary"]:hover { background: var(--rip-primary-strong); border-color: var(--rip-primary-strong); color: #ffffff; }
  .block-container [data-baseweb="input"] input, .block-container [data-baseweb="select"] > div,
  .block-container [data-baseweb="textarea"] textarea { border-radius: var(--rip-radius-sm); font-size: var(--rip-type-small); }
  [data-testid="stExpander"] {
      border: 1px solid var(--rip-line); border-radius: var(--rip-radius-md);
      background: var(--rip-surface); overflow: hidden;
  }
  [data-testid="stExpander"] summary { font-size: var(--rip-type-small); font-weight: 600; }
  [data-testid="stAlert"] { border-radius: var(--rip-radius-sm); font-size: var(--rip-type-small); }
  [data-testid="stTabs"] button { font-size: var(--rip-type-small); font-weight: 600; }

  /* -- sidebar ------------------------------------------------------------- */
  section[data-testid="stSidebar"] {
      background: var(--rip-surface);
      border-right: 1px solid var(--rip-line);
  }
  section[data-testid="stSidebar"] .block-container,
  section[data-testid="stSidebar"] [data-testid="stVerticalBlock"] { gap: 0.35rem; }
  .rip-brand { padding: 0 0 0.45rem; border-bottom: 1px solid var(--rip-line); margin-bottom: 0.45rem; }
  .rip-brand .rip-brand-name { font-size: 1rem; font-weight: 700; letter-spacing: -0.01em;
               color: var(--rip-ink); display: flex; align-items: center; gap: 0.5rem; }
  .rip-brand .rip-brand-line { font-size: 0.72rem; color: var(--rip-muted); margin-top: 0.1rem; line-height: 1.3; }
  .rip-nav-label {
      font-size: 0.64rem; text-transform: uppercase; letter-spacing: 0.09em;
      color: var(--rip-muted); font-weight: 700;
      margin: 0.55rem 0 0 0.2rem;
      /* Streamlit's next block starts a few pixels above the end of a markdown block, so the
         label carries enough padding that its text never sits under the row below it. */
      padding-bottom: 0.7rem;
      line-height: 1.1;
      position: relative; z-index: 1;
      border-top: 1px solid var(--rip-line);
      padding-top: 0.35rem;
  }
  .rip-nav-label:first-child { border-top: none; padding-top: 0; margin-top: 0; }
  /* Navigation rows: quiet until hovered, filled when they are the current page. */
  .st-key-rip-nav [data-testid="stButton"] > button {
      width: 100%; background: transparent; border: 1px solid transparent;
      color: var(--rip-ink-soft); font-weight: 550; padding: 0.16rem 0.55rem;
      min-height: 1.7rem; border-radius: var(--rip-radius-sm);
      display: flex; justify-content: flex-start; align-items: center;
  }
  .st-key-rip-nav [data-testid="stVerticalBlock"] { gap: 0.05rem; }
  .st-key-rip-nav [data-testid="stMarkdownContainer"] { margin-bottom: 0; }
  /* The navigation scrolls inside its own box, so the app name, the language switch and the
     sign-out stay where they are no matter which page is open or how long the list gets. */
  .st-key-rip-nav {
      max-height: calc(100vh - 430px);
      overflow-y: auto;
      overflow-x: hidden;
      /* Space above the first group label: Streamlit's blocks start a few pixels before the
         previous one ends, and the sign-out button above was cutting through the label. */
      padding-top: 0.9rem;
      padding-right: 0.1rem;
      scrollbar-width: thin;
      scrollbar-color: var(--rip-line-strong) #eef2f7;
      border-top: 1px solid var(--rip-line);
  }
  /* A track that is always drawn says "this list scrolls"; an invisible one reads as a
     truncated list. */
  .st-key-rip-nav::-webkit-scrollbar { width: 8px; }
  .st-key-rip-nav::-webkit-scrollbar-track { background: #eef2f7; border-radius: 4px; }
  .st-key-rip-nav::-webkit-scrollbar-thumb { background: var(--rip-line-strong); border-radius: 4px; }
  /* Streamlit centres a button's label; navigation rows read left, like a menu. */
  .st-key-rip-nav [data-testid="stButton"] > button > div,
  .st-key-rip-nav [data-testid="stButton"] > button p {
      justify-content: flex-start; text-align: left; width: 100%; margin: 0;
  }
  .st-key-rip-nav [data-testid="stButton"] > button:hover {
      background: var(--rip-primary-tint); border-color: var(--rip-primary-tint); color: var(--rip-primary-strong);
  }
  .st-key-rip-nav [data-testid="stButton"] > button[kind="primary"] {
      background: var(--rip-primary); border-color: var(--rip-primary); color: #ffffff;
  }
  .st-key-rip-nav [data-testid="stButton"] > button[kind="primary"] p { color: #ffffff; font-weight: 650; }
  .st-key-rip-nav [data-testid="stButton"] > button p { font-size: 0.82rem; line-height: 1.25; }

  /* -- focus and icons ----------------------------------------------------- */
  a:focus-visible, button:focus-visible, input:focus-visible,
  select:focus-visible, textarea:focus-visible, [tabindex]:focus-visible {
      outline: 3px solid var(--rip-focus) !important;
      outline-offset: 2px !important;
  }
  /* Streamlit's icons are ligature fonts: a global font rule prints the icon name as
     text ("arrow_right"), so the font is named explicitly here. */
  [data-testid="stIconMaterial"],
  span.material-symbols-rounded,
  span.material-icons,
  .material-symbols-rounded { font-family: "Material Symbols Rounded", "Material Icons" !important; }

  /* Custom components: both are switched off by default (LABELLING_PAGE_ENABLED and
     LIVE_CAMERA_ENABLED in streamlit_app.py). When enabled they load their HTML but
     Streamlit renders the iframe at zero height; these rules are a safety net that did
     not fix it when tested on 2026-12-11, so the height has to come from the component
     protocol. Kept as a starting point for whoever picks this up. */
  iframe[title$$="annotator"] { min-height: 860px !important; height: 860px !important; }
  iframe[title$$="live_camera"] { min-height: 430px !important; height: 430px !important; }

  /* -- Streamlit chrome ---------------------------------------------------- */
  /* Hidden because none of it is part of this product: the menu, the deploy button, the
     status widget and the footer. The sidebar's own collapse control is kept. */
  #MainMenu, [data-testid="stAppDeployButton"], [data-testid="stToolbar"],
  [data-testid="stStatusWidget"], [data-testid="stDecoration"], footer { display: none !important; }
  [data-testid="stHeader"] { background: transparent; }

  div[data-testid="stDownloadButton"] { margin-top: 0.2rem; }
</style>
""").substitute(
    INK=INK,
    INK_SOFT=INK_SOFT,
    MUTED=MUTED,
    LINE=LINE,
    LINE_STRONG=LINE_STRONG,
    SURFACE=SURFACE,
    CANVAS=CANVAS,
    GRAIN=GRAIN,
    ASPHALT=ASPHALT,
    ASPHALT_SOFT=ASPHALT_SOFT,
    ROAD_MARKING=ROAD_MARKING,
    ROAD_YELLOW=ROAD_YELLOW,
    PRIMARY=PRIMARY,
    PRIMARY_STRONG=PRIMARY_STRONG,
    PRIMARY_TINT=PRIMARY_TINT,
    ACCENT=ACCENT,
    FOCUS=FOCUS,
    RADIUS_SM=RADIUS["sm"],
    RADIUS_MD=RADIUS["md"],
    RADIUS_LG=RADIUS["lg"],
    RADIUS_PILL=RADIUS["pill"],
    SPACE_1=SPACE["1"],
    SPACE_2=SPACE["2"],
    SPACE_3=SPACE["3"],
    SPACE_4=SPACE["4"],
    SPACE_5=SPACE["5"],
    SPACE_6=SPACE["6"],
    TYPE_DISPLAY=TYPE["display"],
    TYPE_TITLE=TYPE["title"],
    TYPE_HEADING=TYPE["heading"],
    TYPE_BODY=TYPE["body"],
    TYPE_SMALL=TYPE["small"],
    TYPE_CAPTION=TYPE["caption"],
    SEV_HIGH_BG=SEVERITY_STYLES["High"][0],
    SEV_HIGH_FG=SEVERITY_STYLES["High"][1],
    SEV_MED_BG=SEVERITY_STYLES["Medium"][0],
    SEV_MED_FG=SEVERITY_STYLES["Medium"][1],
    SEV_LOW_BG=SEVERITY_STYLES["Low"][0],
    SEV_LOW_FG=SEVERITY_STYLES["Low"][1],
)


def inject(streamlit_module) -> None:
    """Add the stylesheet to the current page.

    ``streamlit_module`` is passed in rather than imported here, so this file stays
    importable (and testable) without a running Streamlit session.
    """
    streamlit_module.markdown(CSS, unsafe_allow_html=True)


# -- components -------------------------------------------------------------
def page_header_html(title: str, subtitle: str, status: str | None = None) -> str:
    """The band at the top of every page: what the page is, in one line, and where it helps a status."""
    status_html = f'<div class="rip-hero-status">{status}</div>' if status else ""
    return (
        f'<div class="rip-hero"><h1>{title}</h1><p>{subtitle}</p>{status_html}</div>'
    )


def empty_state_html(title: str, body: str, hint: str | None = None) -> str:
    """What a page says when it has nothing to show yet: what it is for, and what to do first."""
    hint_html = f'<p class="rip-empty-hint">{hint}</p>' if hint else ""
    return (
        f'<div class="rip-empty"><h4>{title}</h4><p>{body}</p>{hint_html}</div>'
    )


def brand_html(name: str, line: str, icon: str = "") -> str:
    """The app name and its one-line descriptor, at the top of the sidebar."""
    icon_html = f"<span>{icon}</span>" if icon else ""
    return (
        f'<div class="rip-brand"><div class="rip-brand-name">{icon_html}{name}</div>'
        f'<div class="rip-brand-line">{line}</div></div>'
    )


def nav_label_html(label: str) -> str:
    """A section label in the sidebar navigation."""
    return f'<div class="rip-nav-label">{label}</div>'


def card_html(body: str) -> str:
    """A plain surface for content that belongs together."""
    return f'<div class="rip-card">{body}</div>'


def severity_badge_html(level: str, score: float | None = None) -> str:
    """The HTML for a severity badge, with the score in the label.

    The score is included in the text, not only in the width or colour of a bar, so the
    information survives a screen reader or a black-and-white print.
    """
    css_class = {"High": "high", "Medium": "medium"}.get(level, "low")
    score_text = f" ({score:.0f}/100)" if score is not None else ""
    return f'<span class="rip-badge rip-badge-{css_class}">{level} severity{score_text}</span>'

# module identity marker for deploy diagnostics
