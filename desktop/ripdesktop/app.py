"""The window and the loop: frames in, boxes out, records stored.

Design notes worth knowing before reading the code:

* **One pass of the loop shows one frame**, and the loop is paced to the source:
  a camera runs free (or at the FPS cap), a video plays at its recorded speed, a
  folder shows each photo for a couple of seconds. Everything on screen is a real
  analysed frame, not a placeholder.
* **``--detect-every N`` analyses every Nth frame** and draws the previous boxes
  on the frames in between. On a slow laptop that is the difference between a
  stuttering window and a usable one; the HUD says when boxes are being reused so
  nobody mistakes them for fresh ones.
* **Nothing here draws.** ``overlay.draw_frame`` does that, so the drawing can be
  tested on a saved image without opening a window.
* **Every key does one thing, and the HUD lists the keys**, because the person
  driving this at a viva should not have to remember a cheat sheet.
* **No network calls, no telemetry, no auto-update.** The application reads frames
  from a local device or file and writes to a local SQLite file.
"""

from __future__ import annotations

import time
from collections import deque
from pathlib import Path

import numpy as np

from app.database import list_locations
from app.severity import ROAD_TYPES, assess, priority, road_type_label

from .config import SAMPLE_IMAGES_DIR, SAMPLE_VIDEOS_DIR, DesktopConfig
from .overlay import HudState, draw_frame
from .session import SessionRecorder, open_survey, save_photo_inspection
from .sources import IMAGE_SUFFIXES, VIDEO_SUFFIXES, FrameSource, SourceError, build_source

KEY_HINTS = "C camera   V video   F photos   S save   P pause   R road type   L location   H help   Q quit"
ROAD_TYPE_ORDER = ["local", "arterial", "highway"]


class DesktopApp:
    """Owns the window, the loop and the current session."""

    def __init__(self, config: DesktopConfig, detector, model_choice, source: FrameSource | None = None, quiet: bool = False) -> None:
        self.config = config
        self.detector = detector
        self.model = model_choice
        self.source = source
        self.quiet = quiet

        self.paused = False
        self.show_help = config.show_help
        self.running = True
        self.frame_index = 0
        self.fps_stamps: deque[float] = deque(maxlen=30)
        self.latencies: deque[float] = deque(maxlen=30)
        self.last_frame: np.ndarray | None = None
        self.last_canvas: np.ndarray | None = None
        self.last_detections: list = []
        self.last_assessment = None
        self.recorder: SessionRecorder | None = None
        self.survey_id: int | None = None
        self.photo_saved_for: set[int] = set()
        self.controls_ready = False
        self.fps_cap = float(config.fps_cap)
        self.detect_every = max(1, int(config.detect_every))
        self.frames_analysed = 0
        self._force_advance = False
        self._video_cycle = -1

        self.recent_locations = self._load_recent_locations()
        self.location_index = 0
        self.road_type_index = ROAD_TYPE_ORDER.index(config.road_type) if config.road_type in ROAD_TYPE_ORDER else 0

    # -- setup -----------------------------------------------------------
    def _load_recent_locations(self) -> list[str]:
        if not self.config.save_enabled:
            return []
        try:
            rows = list_locations(limit=9, db_path=self.config.resolved_db_path())
        except Exception:  # noqa: BLE001 - a missing database must not stop the app
            return []
        return [row["location_display"] for row in rows if row.get("location_display")]

    def _run_settings(self) -> dict:
        return {
            "imgsz": getattr(self.detector, "imgsz", self.config.imgsz),
            "conf": self.config.conf,
            "iou": self.config.iou,
        }

    def _new_recorder(self) -> SessionRecorder:
        return SessionRecorder(
            self.config,
            self.model.stored_reference(),
            self.source.describe() if self.source else self.config.source,
            run_settings=self._run_settings(),
        )

    def _open_source(self, kind: str, **kwargs) -> None:
        if self.source is not None:
            self.source.close()
        self.source = build_source(
            kind,
            camera_index=kwargs.get("camera_index", self.config.camera_index),
            capture_width=self.config.capture_width,
            capture_height=self.config.capture_height,
            capture_fps=self.config.capture_fps,
            video_path=kwargs.get("video_path", self.config.video_path),
            folder_path=kwargs.get("folder_path", self.config.folder_path),
            loop_video=self.config.loop_video,
        )
        self.recorder = self._new_recorder()
        self.photo_saved_for.clear()
        self.frame_index = 0
        self.frames_analysed = 0
        self.fps_stamps.clear()
        self.latencies.clear()
        self.last_frame = None
        self.last_detections = []
        self.last_assessment = None
        if self.source.kind == "folder":
            name = f"{Path(self.config.folder_path or self.source.folder).name} (desktop folder run)"
            self.survey_id = open_survey(self.config, name)
        else:
            self.survey_id = None
        if not self.quiet:
            print(f"[source] {self.source.describe()}")

    # -- window ----------------------------------------------------------
    def _create_windows(self) -> None:
        import cv2

        cv2.namedWindow(self.config.window_title, cv2.WINDOW_NORMAL)
        width = self.config.display_width or 1280
        cv2.resizeWindow(self.config.window_title, int(width), int(width * 9 / 16))
        cv2.namedWindow("Controls", cv2.WINDOW_NORMAL)
        cv2.resizeWindow("Controls", 360, 150)
        # Put the sliders under the video rather than on top of it: a 1366x768
        # laptop is the smallest screen this is expected to run on.
        cv2.moveWindow(self.config.window_title, 10, 10)
        cv2.moveWindow("Controls", 10, int(width * 9 / 16) + 70)
        cv2.createTrackbar("Confidence %", "Controls", int(round(self.config.conf * 100)), 95, lambda _value: None)
        cv2.createTrackbar("IoU %", "Controls", int(round(self.config.iou * 100)), 95, lambda _value: None)
        cv2.createTrackbar("FPS cap (0=max)", "Controls", int(round(self.fps_cap)), 60, lambda _value: None)
        self.controls_ready = True

    def _read_controls(self) -> tuple[float, float]:
        """Confidence and IoU, live from the sliders when the window is up."""
        if not self.controls_ready:
            return self.config.conf, self.config.iou
        import cv2

        conf = max(0.05, cv2.getTrackbarPos("Confidence %", "Controls") / 100.0)
        iou = max(0.05, cv2.getTrackbarPos("IoU %", "Controls") / 100.0)
        self.fps_cap = float(cv2.getTrackbarPos("FPS cap (0=max)", "Controls"))
        return conf, iou

    def _fps(self) -> float:
        if len(self.fps_stamps) < 2:
            return 0.0
        span = self.fps_stamps[-1] - self.fps_stamps[0]
        return (len(self.fps_stamps) - 1) / span if span > 0 else 0.0

    def _latency(self) -> float:
        return float(np.mean(self.latencies)) if self.latencies else 0.0

    def _target_interval(self) -> float:
        """Seconds one pass of the loop should take, from the source and the FPS cap."""
        cap_interval = 1.0 / self.fps_cap if self.fps_cap > 0 else 0.0
        if self.source is not None and self.source.kind == "video":
            native = 1.0 / max(1e-6, getattr(self.source, "native_fps", 25.0))
            return max(native, cap_interval)
        if self.source is not None and self.source.kind == "folder":
            return max(self.config.folder_interval_s, cap_interval)
        return cap_interval

    # -- the HUD ---------------------------------------------------------
    def _hud(self, detections, assessment, conf: float, iou: float, paused: bool = False, stale: bool = False, message: str | None = None) -> HudState:
        recorder = self.recorder
        cap_text = f"{self.fps_cap:.0f}" if self.fps_cap > 0 else "unlimited"
        frame_line = f"{self.frame_index}   {len(detections)} detection(s)   conf {conf:.2f}  iou {iou:.2f}"
        if stale:
            frame_line += f"   [boxes reused, analysing 1/{self.detect_every}]"
        lines = [
            ("MODEL", f"{self.model.display_name()}  [{self.detector.backend}, {self.detector.size_note}]"),
            # The file name alone does not say whether it is the trained model, so the
            # fingerprint check gets its own line, on every frame.
            ("CHECK", self.model.check_line),
            ("SOURCE", self.source.describe() if self.source else self.config.source),
            ("FPS", f"{self._fps():5.1f} shown   inference {self._latency():4.0f} ms   cap {cap_text}"),
            ("FRAME", frame_line),
        ]
        if assessment is not None:
            priority_info = priority(assessment.score, self.config.road_type)
            lines.append(
                (
                    "SEVERITY",
                    f"{assessment.level} {assessment.score:.0f}/100   priority {priority_info['priority_score']:.0f}"
                    f"   {priority_info['road_type_label']} x{priority_info['multiplier']:.2f}",
                )
            )
        lines.append(("LOCATION", self.config.location or "(not set - press L)"))
        if recorder is not None:
            state = "UNSAVED" if recorder.pending else "saved"
            lines.append(("RECORDS", f"{len(recorder.saved_ids)} this session ({state})   {self.frames_analysed} frames analysed"))
        return HudState(
            lines=lines,
            counts=recorder.classes if recorder is not None else "",
            alert=self.model.tag if self.model.is_smoke else None,
            warning=self.model.tag if not self.model.is_smoke and not self.model.trained else None,
            message=message,
            keys=KEY_HINTS,
            paused=paused,
        )

    # -- showing ---------------------------------------------------------
    def _canvas_for_drawing(self, frame: np.ndarray) -> tuple[np.ndarray, float]:
        """Enlarge a small frame before drawing on it.

        A 320x240 photo has no room for a readable status panel, and the panel is
        part of the evidence on screen. The frame is enlarged for drawing only;
        the detections stay in the original frame's coordinates everywhere else,
        including the database, so the stored numbers are unchanged.
        """
        import cv2

        target = min(self.config.display_width or 1280, 960)
        height, width = frame.shape[:2]
        if width >= target or width == 0:
            return frame, 1.0
        factor = target / float(width)
        enlarged = cv2.resize(frame, (target, int(round(height * factor))), interpolation=cv2.INTER_LINEAR)
        return enlarged, factor

    def _resize_for_display(self, canvas: np.ndarray) -> np.ndarray:
        import cv2

        target = self.config.display_width
        if not target or canvas.shape[1] <= target:
            return canvas
        scale = target / float(canvas.shape[1])
        return cv2.resize(canvas, (target, int(round(canvas.shape[0] * scale))), interpolation=cv2.INTER_AREA)

    def _snapshot(self, canvas: np.ndarray, directory: Path, frame_number: int) -> None:
        import cv2

        directory.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(directory / f"frame_{frame_number:05d}.jpg"), canvas)

    # -- keys ------------------------------------------------------------
    def _handle_key(self, key: int) -> None:
        if key in (ord("q"), ord("Q"), 27):
            self.running = False
        elif key in (ord("s"), ord("S")):
            self._save_session("manual save")
        elif key in (ord("p"), ord("P"), ord(" ")):
            self.paused = not self.paused
        elif key in (ord("h"), ord("H")):
            self.show_help = not self.show_help
        elif key in (ord("r"), ord("R")):
            self.road_type_index = (self.road_type_index + 1) % len(ROAD_TYPE_ORDER)
            self.config.road_type = ROAD_TYPE_ORDER[self.road_type_index]
            print(f"[road type] {road_type_label(self.config.road_type)}")
        elif key in (ord("l"), ord("L")):
            self._cycle_location()
        elif key in (ord("c"), ord("C")):
            self._switch("camera")
        elif key in (ord("v"), ord("V")):
            self._switch_video()
        elif key in (ord("f"), ord("F")):
            self._switch("folder")
        elif key in (ord("n"), ord("N")):
            if self.source is not None and self.source.kind == "folder":
                self._force_advance = True
        elif ord("1") <= key <= ord("9"):
            index = key - ord("1")
            if index < len(self.recent_locations):
                self.config.location = self.recent_locations[index]
                print(f"[location] {self.config.location}")

    def _cycle_location(self) -> None:
        if not self.recent_locations:
            print("[location] no previous locations in the database yet - start with --location")
            return
        self.location_index = (self.location_index + 1) % len(self.recent_locations)
        self.config.location = self.recent_locations[self.location_index]
        print(f"[location] {self.config.location}")

    # -- sources ---------------------------------------------------------
    def _switch(self, kind: str) -> None:
        self._save_session("source switched")
        try:
            if kind == "video":
                self._open_source("video", video_path=self.config.video_path)
            elif kind == "folder":
                self._open_source("folder", folder_path=self.config.folder_path)
            else:
                self._open_source("camera")
        except SourceError as error:
            print(f"[source error] {error}")
            self.paused = True
            return
        self.paused = False

    def _switch_video(self) -> None:
        """Use the configured video, or cycle through the clips in desktop/samples/videos."""
        videos = (
            sorted(p for p in SAMPLE_VIDEOS_DIR.glob("*") if p.suffix.lower() in VIDEO_SUFFIXES)
            if SAMPLE_VIDEOS_DIR.is_dir()
            else []
        )
        if videos:
            self._video_cycle += 1
            self.config.video_path = str(videos[self._video_cycle % len(videos)])
        if not self.config.video_path:
            print("[source] no video configured and none in desktop/samples/videos")
            return
        self._switch("video")

    # -- sessions --------------------------------------------------------
    def _save_session(self, reason: str) -> None:
        if self.recorder is None:
            return
        if self.source is not None and self.source.kind == "folder":
            # Folder mode stores one record per photo; there is no session row.
            return
        try:
            inspection_id = self.recorder.save(reason=reason, force=True)
        except Exception as error:  # noqa: BLE001 - a database problem must be visible, not fatal
            print(f"[database error] {error}")
            return
        if inspection_id:
            print(f"[saved] inspection {inspection_id} - {reason}")

    def _save_photo(self, frame: np.ndarray, canvas: np.ndarray, detections) -> None:
        if self.frame_index in self.photo_saved_for:
            return
        name = getattr(self.source, "current_name", f"photo_{self.frame_index}")
        try:
            inspection_id = save_photo_inspection(
                self.config,
                self.model.stored_reference(),
                name,
                frame,
                canvas,
                detections,
                survey_id=self.survey_id,
                survey_position=self.frame_index,
            )
        except Exception as error:  # noqa: BLE001
            print(f"[database error] {error}")
            return
        self.photo_saved_for.add(self.frame_index)
        if inspection_id:
            print(f"[saved] inspection {inspection_id} from {name}")

    def _finish(self, reason: str) -> None:
        if self.recorder is None or not self.config.autosave_on_exit:
            return
        if self.source is not None and self.source.kind == "folder":
            return
        if self.recorder.pending:
            self._save_session(reason)

    # -- the loop --------------------------------------------------------
    def run(self, max_frames: int | None = None, headless: bool = False, snapshot_dir: str | None = None, snapshot_every: int = 0) -> dict:
        """Run until the person quits or the frame limit is reached.

        Returns the measurements the caller prints: frames shown and analysed,
        seconds, the measured rate, mean inference latency, and the ids of the
        records written.
        """
        import cv2

        if self.config.save_enabled:
            # Create the tables if this is the first run. The web application does
            # the same at startup, so both entry points can be the first one used.
            from app.database import init_db

            init_db(self.config.resolved_db_path())

        if self.source is None:
            self._open_source(self.config.source)
        if not headless:
            self._create_windows()

        snapshot_path = Path(snapshot_dir) if snapshot_dir else None
        started = time.perf_counter()
        shown = 0
        detect_counter = 0

        while self.running:
            loop_start = time.perf_counter()
            if max_frames is not None and shown >= max_frames:
                break

            if self.paused:
                # Paused: redraw the last analysed frame; the sliders stay live.
                frame = self.last_frame if self.last_frame is not None else np.zeros((360, 640, 3), dtype=np.uint8)
                detections = self.last_detections if self.last_frame is not None else []
                conf, iou = self._read_controls()
                hud = self._hud(detections, self.last_assessment, conf, iou, paused=True)
                canvas_frame, box_scale = self._canvas_for_drawing(frame)
                drawn = draw_frame(canvas_frame, detections, hud, self.show_help, box_scale=box_scale)
                if headless:
                    time.sleep(0.05)
                else:
                    cv2.imshow(self.config.window_title, self._resize_for_display(drawn))
                    key = cv2.waitKey(50) & 0xFF
                    if key != 255:
                        self._handle_key(key)
                continue

            ok, frame = self.source.read()
            if not ok:
                if not self._end_of_source(headless):
                    break
                continue

            self.frame_index += 1
            detect_counter += 1
            conf, iou = self._read_controls()
            analyse_now = self.detect_every <= 1 or self.last_frame is None or (detect_counter % self.detect_every) == 0

            if analyse_now:
                inference_start = time.perf_counter()
                detections = self.detector.predict_bgr(frame, frame_index=self.frame_index, conf=conf, iou=iou)
                self.latencies.append((time.perf_counter() - inference_start) * 1000.0)
                height, width = frame.shape[:2]
                assessment = assess(detections, width, height)
                self.frames_analysed += 1
                self.last_detections = detections
                self.last_assessment = assessment
            else:
                detections = self.last_detections
                assessment = self.last_assessment

            self.fps_stamps.append(time.perf_counter())
            hud = self._hud(detections, assessment, conf, iou, stale=not analyse_now)
            canvas_frame, box_scale = self._canvas_for_drawing(frame)
            canvas = draw_frame(canvas_frame, detections, hud, self.show_help, box_scale=box_scale)
            if analyse_now and self.recorder is not None:
                self.recorder.add(frame, self.frame_index, detections, canvas, assessment=assessment)
            if analyse_now and self.source.kind == "folder":
                self._save_photo(frame, canvas, detections)

            self.last_frame = frame
            self.last_canvas = canvas
            shown += 1

            if snapshot_path is not None and snapshot_every and shown % snapshot_every == 0:
                self._snapshot(canvas, snapshot_path, self.frame_index)

            delay = self._target_interval() - (time.perf_counter() - loop_start)
            delay_ms = max(1, int(delay * 1000)) if delay > 0 else 1
            if headless:
                if delay > 0:
                    time.sleep(delay)
            else:
                cv2.imshow(self.config.window_title, self._resize_for_display(canvas))
                key = cv2.waitKey(delay_ms) & 0xFF
                if key != 255:
                    self._handle_key(key)

        seconds = time.perf_counter() - started
        self._finish("session ended")
        if not headless:
            cv2.destroyAllWindows()
        return {
            "frames_shown": shown,
            "frames_analysed": self.frames_analysed,
            "seconds": round(seconds, 2),
            "fps": round(shown / seconds, 2) if seconds > 0 else 0.0,
            "analysed_fps": round(self.frames_analysed / seconds, 2) if seconds > 0 else 0.0,
            "mean_latency_ms": round(self._latency(), 1),
            "saved_ids": list(self.recorder.saved_ids) if self.recorder else [],
        }

    def _end_of_source(self, headless: bool) -> bool:
        """Handle a source that ran out. True means 'keep looping'."""
        import cv2

        kind = self.source.kind if self.source else "camera"
        if headless:
            return False
        if kind == "video":
            self._show_frozen("END OF VIDEO   -   R replay, V next clip, Q quit")
            while True:
                key = cv2.waitKey(0) & 0xFF
                if key in (ord("r"), ord("R")):
                    self.source.replay()
                    self.recorder = self._new_recorder()
                    self.frame_index = 0
                    self.frames_analysed = 0
                    return True
                if key in (ord("q"), ord("Q"), 27):
                    self.running = False
                    return False
                if key in (ord("v"), ord("V")):
                    self._switch_video()
                    return True
        if kind == "folder":
            self._show_frozen(f"FOLDER FINISHED   -   {self.source.position} photos   -   Q quit")
            while True:
                key = cv2.waitKey(0) & 0xFF
                if key in (ord("q"), ord("Q"), 27):
                    self.running = False
                    return False
        if kind == "camera":
            print("[camera] the camera stopped delivering frames - press C to reopen, or use a video (V)")
            self._show_frozen("CAMERA LOST   -   C reopen, V video, Q quit")
            while True:
                key = cv2.waitKey(0) & 0xFF
                if key in (ord("c"), ord("C")):
                    self._switch("camera")
                    return True
                if key in (ord("q"), ord("Q"), 27):
                    self.running = False
                    return False
        return False

    def _show_frozen(self, message: str) -> None:
        import cv2

        frame = self.last_frame if self.last_frame is not None else np.zeros((480, 720, 3), dtype=np.uint8)
        hud = self._hud(self.last_detections, self.last_assessment, self.config.conf, self.config.iou, message=message)
        canvas_frame, box_scale = self._canvas_for_drawing(frame)
        canvas = draw_frame(canvas_frame, self.last_detections, hud, self.show_help, box_scale=box_scale)
        cv2.imshow(self.config.window_title, self._resize_for_display(canvas))
