#!/usr/bin/env python3
"""Start the offline desktop application.

Examples
--------
    python run_desktop.py                          # webcam, 1280x720, no frame cap
    python run_desktop.py --video road.mp4          # a recorded clip
    python run_desktop.py --folder photos/          # a folder of photos
    python run_desktop.py --camera 1 --width 1920 --height 1080 --fps 15
    python run_desktop.py --headless --frames 120   # measure speed, no window

Every option is also accepted by the Windows launcher, which is the way this is
meant to be started: double-click, no terminal, no arguments to remember.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# desktop/run_desktop.py -> repository root, so "import app.*" works no matter
# which folder the launcher was started from.
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.inference import ModelUnavailable  # noqa: E402
from ripdesktop.app import DesktopApp  # noqa: E402
from ripdesktop.config import DesktopConfig  # noqa: E402
from ripdesktop.models import find_model, load_detector  # noqa: E402
from ripdesktop.sources import SourceError  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_desktop.py",
        description="Road damage detection in a local window: no browser, no server, no network.",
    )
    parser.add_argument("--source", default="camera", choices=["camera", "video", "folder"], help="what to analyse (default: camera)")
    parser.add_argument("--camera", type=int, default=0, help="camera index (default: 0)")
    parser.add_argument("--video", default=None, help="path to a video file")
    parser.add_argument("--folder", default=None, help="path to a folder of photos")
    parser.add_argument("--model", default=None, help="model file to use; default is weights/best.pt (the trained checkpoint), then an ONNX export")
    parser.add_argument("--imgsz", type=int, default=640, help="inference size for a .pt model (an ONNX file keeps its export size)")
    parser.add_argument("--conf", type=float, default=0.25, help="confidence threshold (default: 0.25)")
    parser.add_argument("--iou", type=float, default=0.45, help="NMS IoU threshold (default: 0.45)")
    parser.add_argument("--width", type=int, default=1280, help="capture width requested from the camera")
    parser.add_argument("--height", type=int, default=720, help="capture height requested from the camera")
    parser.add_argument("--capture-fps", type=float, default=30.0, help="frame rate requested from the camera")
    parser.add_argument("--fps", type=float, default=0.0, help="cap the analysis frame rate (0 = as fast as the machine allows)")
    parser.add_argument("--display-width", type=int, default=1024, help="width of the window's video area (0 = native)")
    parser.add_argument("--folder-interval", type=float, default=2.0, help="seconds each photo stays on screen in folder mode")
    parser.add_argument("--detect-every", type=int, default=1, help="analyse every Nth frame and reuse the last boxes in between (default: 1)")
    parser.add_argument("--loop", action="store_true", help="replay a video file forever")
    parser.add_argument("--location", default="", help="road or place name stored with each record")
    parser.add_argument("--road-type", default="local", choices=["local", "arterial", "highway"], help="road type used for the priority score")
    parser.add_argument("--db", default=None, help="SQLite file to write (default: the project's data/app/inspections.db)")
    parser.add_argument("--store-images", action="store_true", help="also store the pictures with each record (off by default)")
    parser.add_argument("--no-save", action="store_true", help="analyse without writing anything to the database")
    parser.add_argument("--no-autosave", action="store_true", help="do not save the session when quitting")
    parser.add_argument("--help-overlay", action="store_true", help="start with the key help shown")
    parser.add_argument("--headless", action="store_true", help="no window: analyse and print measurements (for testing)")
    parser.add_argument("--frames", type=int, default=None, help="stop after this many frames (with --headless, for measuring)")
    parser.add_argument("--snapshot-dir", default=None, help="write annotated frames to this folder")
    parser.add_argument("--snapshot-every", type=int, default=0, help="with --snapshot-dir, save every Nth frame")
    parser.add_argument("--probe-cameras", action="store_true", help="list the camera indices that open, then exit")
    return parser


def probe_cameras(limit: int = 5) -> None:
    """Try the first few camera indices so a person can see what exists."""
    import cv2

    found = []
    for index in range(limit):
        backends = [cv2.CAP_DSHOW, cv2.CAP_MSMF, cv2.CAP_ANY] if sys.platform.startswith("win") else [cv2.CAP_ANY]
        for backend in backends:
            capture = cv2.VideoCapture(index, backend)
            if capture.isOpened():
                ok, frame = capture.read()
                if ok and frame is not None:
                    found.append((index, frame.shape[1], frame.shape[0]))
                capture.release()
                break
            capture.release()
    if not found:
        print("No camera answered on indices 0-4. Use --video or --folder instead.")
        return
    for index, width, height in found:
        print(f"camera {index}: {width}x{height}")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.probe_cameras:
        probe_cameras()
        return 0

    config = DesktopConfig(
        source=args.source,
        camera_index=args.camera,
        video_path=args.video,
        folder_path=args.folder,
        model_path=args.model,
        imgsz=args.imgsz,
        conf=args.conf,
        iou=args.iou,
        capture_width=args.width,
        capture_height=args.height,
        capture_fps=args.capture_fps,
        display_width=args.display_width,
        fps_cap=args.fps,
        folder_interval_s=args.folder_interval,
        detect_every=max(1, args.detect_every),
        loop_video=args.loop,
        db_path=args.db,
        location=args.location,
        road_type=args.road_type,
        store_images=args.store_images,
        autosave_on_exit=not args.no_autosave,
        save_enabled=not args.no_save,
        show_help=args.help_overlay,
    )
    # The source named on the command line wins over the default in config.
    if args.video:
        config.source = "video"
    elif args.folder:
        config.source = "folder"

    try:
        model_choice = find_model(config.model_path)
        detector = load_detector(model_choice, config.imgsz, config.conf, config.iou)
    except ModelUnavailable as error:
        print("\nThe application cannot start.\n")
        print(f"  {error}\n")
        return 2

    print("Road Damage Detection - offline desktop application")
    print(f"  model     : {model_choice.display_name()}")
    print(f"  check     : {model_choice.check_line}")
    print(f"  backend   : {detector.backend} ({detector.size_note})")
    print(f"  classes   : {', '.join(detector.names[key] for key in sorted(detector.names)) or 'unknown'}")
    if model_choice.is_smoke:
        print("  WARNING   : this is a SMOKE checkpoint, not a trained model. Its detections are a")
        print("              wiring check, not a result. Point the app at weights/best.pt.")
    elif not model_choice.trained:
        print("  WARNING   : this file is not the trained model this project ships (weights/best.pt).")
        print("              Its detections are real, but they are not the evaluated model's.")
    if model_choice.note:
        print(f"  note      : {model_choice.note}")
    print(f"  database  : {config.resolved_db_path()}" if config.save_enabled else "  database  : not used (--no-save)")
    print()

    app = DesktopApp(config, detector, model_choice)
    try:
        stats = app.run(
            max_frames=args.frames,
            headless=args.headless,
            snapshot_dir=args.snapshot_dir,
            snapshot_every=args.snapshot_every,
        )
    except SourceError as error:
        print(f"\nThe source could not be opened.\n\n  {error}\n")
        return 3
    except KeyboardInterrupt:
        print("\nStopped by the person at the keyboard.")
        return 0
    finally:
        detector.close()

    print()
    print(f"frames shown    : {stats['frames_shown']}")
    print(f"time            : {stats['seconds']} s")
    print(f"frames analysed : {stats['frames_analysed']}")
    print(f"shown rate      : {stats['fps']} frames/s ({stats['analysed_fps']} analysed/s)")
    print(f"mean inference  : {stats['mean_latency_ms']} ms per frame")
    print(f"records written : {', '.join(str(i) for i in stats['saved_ids']) or 'none'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
