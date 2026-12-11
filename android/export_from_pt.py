"""Turn a trained YOLO checkpoint into the files the Android app ships with.

    python3 export_from_pt.py runs/train/road_damage/weights/best.pt \
        --model-version 1.0.0 \
        --dataset-version "RDD2022 (CRDDC2022), train/val/test split, seed 7"

Writes into assets/:
  road_damage.tflite   the exported model
  labels.txt           the class names, in the model's own id order
  model_info.txt       model version, dataset version, checkpoint id, description

The checkpoint id is the first 12 hex characters of the SHA-256 of the exported
.tflite file. It is a fingerprint of the exact bytes the phone runs, so a record
made months ago can be traced to the file that produced it even if the weights
file was later overwritten.

Then run ./build.sh to produce the APK.
"""
import argparse
import hashlib
import os
import shutil

from ultralytics import YOLO

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "assets")


def sha256_short(path, chars=12):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()[:chars]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("weights", help="Path to the trained best.pt")
    parser.add_argument("--model-version", default="dev", help="Version label for this model, e.g. 1.0.0")
    parser.add_argument("--dataset-version", default="", help="Which dataset and split produced it")
    parser.add_argument("--description", default="", help="One human line about the model")
    parser.add_argument("--placeholder", action="store_true",
                        help="Mark this build as a stand-in that is not a trained road-damage model")
    args = parser.parse_args()

    model = YOLO(args.weights)
    names = [model.names[i] for i in range(len(model.names))]
    print("classes:", names)

    exported = str(model.export(format="tflite", imgsz=640, half=False))
    target = os.path.join(ASSETS, "road_damage.tflite")
    shutil.copyfile(exported, target)
    checkpoint_id = sha256_short(target)
    print("model ->", target, os.path.getsize(target), "bytes, checkpoint", checkpoint_id)

    with open(os.path.join(ASSETS, "labels.txt"), "w") as fh:
        fh.write("\n".join(names) + "\n")

    description = args.description or ("RDD2022 road-damage detector (%d classes: %s)"
                                       % (len(names), ", ".join(names)))
    lines = [
        "model_version=%s" % args.model_version,
        "dataset_version=%s" % args.dataset_version,
        "checkpoint_id=%s" % checkpoint_id,
        "placeholder=%s" % ("true" if args.placeholder else "false"),
        "description=%s" % description,
    ]
    with open(os.path.join(ASSETS, "model_info.txt"), "w") as fh:
        fh.write("\n".join(lines) + "\n")
    print("wrote labels.txt and model_info.txt")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
