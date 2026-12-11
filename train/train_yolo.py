"""Fine-tune a pretrained YOLO detector on the converted road damage dataset.

Why fine-tune instead of training from scratch: RDD2022 has a few tens of
thousands of images, which is small for object detection. A model pretrained on
COCO already knows edges, textures and shapes, so fine-tuning reaches a usable
detector in far fewer epochs than training from random weights. This is the
standard transfer-learning recipe for detection and it is what makes a free
Kaggle GPU enough for this project.

Why a config file instead of twenty command-line flags: the exact settings are
part of the experiment and belong in the repository, where they can be reviewed
and compared. Every value that Ultralytics understands can be set in the YAML.
A ``null`` value means "do not pass this to Ultralytics, use its own default",
which is how we keep the file honest about what we actually chose.

Runs are written to a predictable path:

    <project>/<name>/weights/best.pt      the weights the app loads
    <project>/<name>/weights/last.pt      the last epoch, for resuming
    <project>/<name>/results.csv          one row of metrics per epoch
    <project>/<name>/args.yaml            the settings actually used

Smoke mode (``--smoke``) overrides the config for a one-epoch run on a tiny
image size, so the wiring can be proven in minutes on a CPU before spending
GPU hours:

    python train/train_yolo.py --config configs/kaggle.yaml
    python train/train_yolo.py --config configs/kaggle.yaml --smoke
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

# Settings used when the config file does not mention them. They are the
# defaults for a free Kaggle GPU (16 GB Tesla T4, about 30 GPU hours a week):
# a small model, 640 px images (the Ultralytics default and a good balance of
# speed and small-object recall), and early stopping so a bad run does not burn
# the weekly quota.
DEFAULTS = {
    "model": "yolov8s.pt",       # pretrained starting point
    "data": "data/yolo/data.yaml",
    "epochs": 50,
    "imgsz": 640,
    "batch": 16,
    "patience": 15,              # stop if validation mAP has not improved for 15 epochs
    "optimizer": "auto",
    "seed": 0,
    "device": None,              # null = let Ultralytics pick (GPU if there is one)
    "workers": 4,
    "project": "runs/train",     # the run folder is created inside this
    "name": "road_damage",
    "exist_ok": True,
    "pretrained": True,
    "val": True,
    "plots": True,
    "save": True,
    "verbose": True,
}

# Overrides applied by --smoke. Deliberately tiny: one epoch, small images, no
# augmentation workers. It proves the data, the model and the paths line up; it
# does not produce a model worth using, and the log says so.
SMOKE_OVERRIDES = {
    "model": "yolov8n.pt",
    "epochs": 1,
    "imgsz": 320,
    "batch": 2,
    "patience": 0,
    "workers": 0,
    "name": "smoke_run",
    "project": "runs/smoke",
}


def load_config(path: Path) -> dict:
    """Read a YAML config and fill in anything it leaves out."""
    if not path.is_file():
        raise SystemExit(f"Config file not found: {path}")
    with path.open("r", encoding="utf-8") as handle:
        loaded = yaml.safe_load(handle) or {}
    if not isinstance(loaded, dict):
        raise SystemExit(f"{path} must contain a mapping of settings, not a {type(loaded).__name__}")

    unknown = set(loaded) - set(DEFAULTS)
    if unknown:
        # Not an error: Ultralytics has many more settings than we list, and a
        # student may want to add one. We just say we passed it through.
        print(f"Note: passing through settings not in the defaults list: {', '.join(sorted(unknown))}")

    config = dict(DEFAULTS)
    config.update(loaded)
    return config


def resolve_paths(config: dict) -> dict:
    """Make data and model paths absolute, relative to the repository root.

    Ultralytics resolves relative paths from the folder it is run in, which
    makes ``python train/train_yolo.py`` behave differently from a notebook. We
    resolve once, here, so both ways behave the same.
    """
    data_path = Path(config["data"])
    if not data_path.is_absolute():
        data_path = REPO_ROOT / data_path
    if not data_path.is_file():
        raise SystemExit(
            f"Dataset file not found: {data_path}\n"
            "Run the data pipeline first:\n"
            "  python data/build_dataset.py --raw-dir data/raw/RDD2022 --out-dir data/yolo"
        )
    config["data"] = str(data_path)

    model = config["model"]
    # A local weight file is resolved against the repo root; a bare name such as
    # yolov8s.pt is a pretrained checkpoint that Ultralytics downloads itself.
    if model.endswith((".pt", ".yaml")) and "/" in model or model.startswith("."):
        candidate = Path(model)
        if not candidate.is_absolute():
            candidate = REPO_ROOT / candidate
        if not candidate.is_file():
            raise SystemExit(f"Model file not found: {candidate}")
        config["model"] = str(candidate)

    project = Path(config["project"])
    if not project.is_absolute():
        project = REPO_ROOT / project
    config["project"] = str(project)
    return config


def build_train_kwargs(config: dict) -> dict:
    """Turn our config dict into the keyword arguments ``model.train()`` takes.

    ``null`` values are dropped rather than passed as None, because Ultralytics
    treats an explicit None differently from an omitted argument for several
    settings (notably ``device``).
    """
    return {key: value for key, value in config.items() if value is not None}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Fine-tune YOLO on the converted RDD2022 dataset.")
    parser.add_argument("--config", default="configs/kaggle.yaml", help="YAML file with the training settings")
    parser.add_argument("--smoke", action="store_true", help="One tiny epoch, to prove the wiring works")
    parser.add_argument("--data", default=None, help="Override the dataset YAML path")
    parser.add_argument("--model", default=None, help="Override the starting weights")
    parser.add_argument("--epochs", type=int, default=None, help="Override the number of epochs")
    parser.add_argument("--imgsz", type=int, default=None, help="Override the image size")
    parser.add_argument("--batch", type=int, default=None, help="Override the batch size")
    parser.add_argument("--device", default=None, help="cpu, 0, 0,1 ... (default: let Ultralytics choose)")
    parser.add_argument("--name", default=None, help="Override the run folder name")
    parser.add_argument("--project", default=None, help="Override the folder the run is created in")
    args = parser.parse_args(argv)

    config = load_config(Path(args.config) if Path(args.config).is_absolute() else REPO_ROOT / args.config)
    if args.smoke:
        config.update(SMOKE_OVERRIDES)
        print("Smoke mode: one epoch, tiny images. This proves the pipeline runs; it does not train a usable model.")
    for key in ("data", "model", "epochs", "imgsz", "batch", "device", "name", "project"):
        value = getattr(args, key)
        if value is not None:
            config[key] = value

    config = resolve_paths(config)
    train_kwargs = build_train_kwargs(config)

    # Import here, not at the top of the file, so that --help and config errors
    # do not require torch and Ultralytics to be installed.
    try:
        from ultralytics import YOLO
    except ImportError:
        raise SystemExit(
            "Ultralytics is not installed. Install the requirements first:\n"
            "  pip install -r requirements.txt"
        ) from None

    print("Starting fine-tuning with these settings:")
    for key in sorted(train_kwargs):
        print(f"  {key:12s} {train_kwargs[key]}")
    print(f"\nRun folder will be: {Path(config['project']) / config['name']}")

    model = YOLO(config["model"])
    results = model.train(**train_kwargs)

    # Ultralytics writes best.pt itself; we only report where it landed and
    # copy the final numbers it recorded, without touching or inventing them.
    run_dir = Path(getattr(results, "save_dir", Path(config["project"]) / config["name"]))
    best = run_dir / "weights" / "best.pt"
    print(f"\nRun finished. Folder: {run_dir}")
    print(f"Best weights: {best}")

    results_csv = run_dir / "results.csv"
    if results_csv.is_file():
        # A short pointer file saves the app user from hunting for the path.
        pointer = REPO_ROOT / "runs" / "latest_run.json"
        pointer.parent.mkdir(parents=True, exist_ok=True)
        pointer.write_text(
            json.dumps({"run_dir": str(run_dir), "best_weights": str(best)}, indent=2),
            encoding="utf-8",
        )
        print(f"Wrote a pointer to this run in {pointer}")

    print("\nNext step: python eval/evaluate.py --weights <path to best.pt> --data data/yolo/data.yaml")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
