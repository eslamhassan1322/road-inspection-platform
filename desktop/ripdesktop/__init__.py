"""Offline desktop application for the Smart Road Inspection Platform.

This package is the laptop application: a native window that runs the detector on
a webcam, a video file or a folder of photos, with no browser, no server and no
network access at all. It reuses the project's own modules (``app.database``,
``app.severity``, ``app.visualise``, ``app.config``) so a desktop session is
stored and scored exactly like a browser session, rather than by a second
implementation that could drift.
"""

__version__ = "1.0.0"
