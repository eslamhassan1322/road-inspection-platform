"""Camera input: a single snapshot, and an optional live frame loop.

Two modes, deliberately separate:

* **Snapshot** uses Streamlit's built-in camera widget. It is the reliable one:
  the browser takes one photo, the app treats it exactly like an uploaded image
  and runs the same detection, severity and storage path. Nothing new can go
  wrong with it.
* **Live** uses the small component in ``app/components/live_camera``. The
  browser sends one JPEG roughly every second, each frame triggers a rerun, and
  the app annotates the frame it received. That is a genuine loop, but it is not
  video rate: one rerun per frame means a few frames per second at best on a
  laptop CPU, and far less on a busy machine. The page says so instead of
  pretending.

If the component folder is missing, or the browser refuses the camera, live mode
reports the reason and the rest of the application keeps working. Nothing here
is required by the other pages.
"""

from __future__ import annotations

import base64
import io
from pathlib import Path

COMPONENT_DIR = Path(__file__).resolve().parent / "components" / "live_camera"


def component_available() -> bool:
    """True when the live component's files are present."""
    return (COMPONENT_DIR / "index.html").is_file()


def decode_data_url(data_url: str | None):
    """Turn a ``data:image/jpeg;base64,...`` string into a Pillow image.

    Returns None for anything that is not a usable frame, so a half-sent message
    from the browser cannot crash the page.
    """
    if not data_url or "," not in data_url:
        return None
    try:
        from PIL import Image

        header, encoded = data_url.split(",", 1)
        if "base64" not in header:
            return None
        raw = base64.b64decode(encoded)
        image = Image.open(io.BytesIO(raw))
        image.load()
        return image.convert("RGB")
    except Exception:  # noqa: BLE001 - a bad frame is simply skipped
        return None


def live_frame(streamlit_module, key: str = "live-camera"):
    """Render the live camera component and return its latest frame.

    ``streamlit_module`` is passed in so this module stays importable without a
    running Streamlit session (the tests do that).
    """
    if not component_available():
        return None
    component = streamlit_module.components.v1.declare_component("live_camera", path=str(COMPONENT_DIR))
    return component(key=key)
