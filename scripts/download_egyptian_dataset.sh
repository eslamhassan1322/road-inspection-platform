#!/usr/bin/env bash
# Download the Egyptian road-damage images used as this project's external test set.
#
# The archive is the unmodified Hugging Face download (204 MB), re-hosted on this
# repository's releases so the exact bytes we measured against are pinned. The
# licence is CC BY 4.0 with attribution; see data/EGYPTIAN_DATASET.md, which must
# travel with any copy of these images.
#
#   bash scripts/download_egyptian_dataset.sh [destination]
#
# Then build the four-class export:
#   python data/prepare_egyptian_yolo.py --zip <destination>/RDD.v8i.yolov8.zip --out data/egypt_yolo

set -euo pipefail

DEST="${1:-data/raw/egyptian}"
URL="https://github.com/eslamhassan1322/road-inspection-platform/releases/download/egypt-data-v1/RDD.v8i.yolov8.zip"
SHA256="692dbb601c93057e8a276719b28a424e95e9a1249fd69da9b0be1c4db58ea399"

mkdir -p "$DEST"
ZIP="$DEST/RDD.v8i.yolov8.zip"

if [ -f "$ZIP" ] && echo "$SHA256  $ZIP" | sha256sum -c - >/dev/null 2>&1; then
  echo "Already present and verified: $ZIP"
else
  echo "Downloading $URL"
  curl -fL --retry 3 -o "$ZIP.part" "$URL"
  mv "$ZIP.part" "$ZIP"
fi

echo "$SHA256  $ZIP" | sha256sum -c -

echo
echo "Verified. Source: https://huggingface.co/datasets/Hanno100/RoadDamageDetection-Egypt"
echo "Licence: CC BY 4.0, attribution required (see data/EGYPTIAN_DATASET.md)."
echo "Next: python data/prepare_egyptian_yolo.py --zip $ZIP --out data/egypt_yolo"
