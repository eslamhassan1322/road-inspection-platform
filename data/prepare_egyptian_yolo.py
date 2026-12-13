"""Build the four-class Egyptian YOLO export from the Roboflow/Hugging Face zip.

The source archive (see data/EGYPTIAN_DATASET.md) is a Roboflow export of Egyptian
road video frames with two classes, `Crack` and `Pothole`, and roughly three
augmented copies of every source frame. This script turns it into something this
project can train and evaluate on:

  * one image per source frame, so augmented copies of the same frame cannot land
    on both sides of a split;
  * `Crack` -> D00 and `Pothole` -> D40, the two classes of the four-class model
    that this data can actually speak to (the export does not distinguish crack
    types, so a crack counts as a hit for any of D00/D10/D20 at evaluation time);
  * a split by source video, so no frame of a test video was ever seen in
    training. Roboflow's own random split puts 520 of the 1,370 source frames in
    more than one folder, which would flatter every number measured on it;
  * unlabelled images, visibly broken composites and unlabelable boxes dropped,
    each counted in the report it writes.

    python data/prepare_egyptian_yolo.py --zip data/raw/egyptian/RDD.v8i.yolov8.zip \
        --out data/egypt_yolo

Writes <out>/data.yaml, <out>/prep_report.json and the train/val/test folders.
Requires only numpy, pillow and pyyaml.
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import shutil
import tempfile
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

CLASS_NAMES = ['D00', 'D10', 'D20', 'D40']   # the model's class order
CRACK_TO, POTHOLE_TO = 0, 3                  # Crack -> D00, Pothole -> D40
SEAM_DROP = 3.0                              # brightness step at the centre: broken composite
MIN_BOX = 0.004                              # shortest side, fraction of the image
TEST_VIDEOS = ['IMG_3998-1-_MOV', 'WhatsApp-Video-2024-03-22-at-14_41_20_mp4',
               'WhatsApp-Video-2024-03-22-at-15_08_52_mp4', 'IMG_3994-1-_MOV']
VAL_VIDEOS = ['IMG_3997-1-_MOV', 'WhatsApp-Video-2024-03-22-at-15_01_35_mp4',
              'IMG_3996-1-_MOV', 'IMG_3995-1-_MOV']

NAME_RE = re.compile(r'^(.*?)_jpg\.rf\.([0-9a-f]+)\.jpg$')
VIDEO_RE = re.compile(r'^(IMG_\d+-1-_(?:MOV|JPG)|WhatsApp-Video-[0-9-]+-at-[0-9_]+_mp4)-(\d+)$')


def parse_name(filename: str):
    """Return (video, frame) for a Roboflow image name, or None."""
    m = NAME_RE.match(filename)
    if not m:
        return None
    stem = m.group(1)
    if stem.startswith('Egypt_'):
        return ('Egypt', int(stem.split('_')[1]))
    v = VIDEO_RE.match(stem)
    if v:
        return (v.group(1), int(v.group(2)))
    return None


def seam_score(gray: np.ndarray) -> float:
    """Brightness step at the centre of the image, relative to its neighbours.

    A 2x2 composite whose panels were cut off by the resize shows a hard step at
    the centre line that the surrounding rows and columns do not have.
    """
    a = np.asarray(gray, dtype=np.float32)
    col = np.abs(np.diff(a.mean(axis=0)))
    row = np.abs(np.diff(a.mean(axis=1)))
    out = []
    for d in (col, row):
        c = len(d) // 2
        near = np.concatenate([d[max(0, c - 60):c - 3], d[c + 3:c + 60]])
        out.append(float(d[c] / (np.median(near) + 1e-3)))
    return min(out)


def read_boxes(label_path: Path):
    boxes = []
    if not label_path.is_file():
        return boxes
    for line in label_path.read_text().splitlines():
        parts = line.split()
        if len(parts) == 5:
            boxes.append([int(float(parts[0]))] + [float(p) for p in parts[1:]])
    return boxes


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--zip', required=True, help='the RDD.v8i.yolov8.zip archive')
    ap.add_argument('--out', required=True, help='destination folder for the export')
    args = ap.parse_args()

    out = Path(args.out)
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(args.zip) as zf:
            zf.extractall(tmp)
        roots = [p for p in Path(tmp).rglob('data.yaml')]
        if not roots:
            raise SystemExit('no data.yaml inside the archive')
        src = roots[0].parent

        items = []
        for split in ('train', 'valid', 'test'):
            img_dir = src / split / 'images'
            if not img_dir.is_dir():
                continue
            for img in sorted(img_dir.iterdir()):
                parsed = parse_name(img.name)
                if parsed is None:
                    continue
                label = src / split / 'labels' / (img.stem + '.txt')
                items.append(dict(path=img, label=label, video=parsed[0], frame=parsed[1],
                                  boxes=read_boxes(label), source_split=split))

        report = {'source_images': len(items),
                  'source_frames': len({(i['video'], i['frame']) for i in items})}

        # One image per source frame: keep a copy that has boxes, then the first by name.
        groups = collections.defaultdict(list)
        for it in items:
            groups[(it['video'], it['frame'])].append(it)
        kept, duplicates = [], 0
        for group in groups.values():
            group.sort(key=lambda i: (not i['boxes'], i['path'].name))
            kept.append(group[0])
            duplicates += len(group) - 1
        report['dropped_augment_duplicates'] = duplicates

        # Quality filters.
        clean, reasons = [], collections.Counter()
        for it in kept:
            if not it['boxes']:
                reasons['no_boxes'] += 1
            elif seam_score(np.asarray(Image.open(it['path']).convert('L'))) >= SEAM_DROP:
                reasons['broken_composite'] += 1
            else:
                clean.append(it)
        report['dropped'] = dict(reasons)

        # Split by source video.
        def split_of(video: str) -> str:
            if video in TEST_VIDEOS:
                return 'test'
            if video in VAL_VIDEOS:
                return 'val'
            return 'train'

        if out.exists():
            shutil.rmtree(out)
        for split in ('train', 'val', 'test'):
            (out / split / 'images').mkdir(parents=True)
            (out / split / 'labels').mkdir(parents=True)

        counts = collections.defaultdict(lambda: collections.Counter())
        images = collections.Counter()
        for it in clean:
            split = split_of(it['video'])
            name = re.sub(r'\.rf\.[0-9a-f]+\.jpg$', '.jpg', it['path'].name)
            shutil.copy(it['path'], out / split / 'images' / name)
            lines = []
            for cls, x, y, w, h in it['boxes']:
                if w < MIN_BOX or h < MIN_BOX:
                    continue
                lines.append(f'{CRACK_TO if cls == 0 else POTHOLE_TO} {x:.6f} {y:.6f} {w:.6f} {h:.6f}')
            (out / split / 'labels' / (Path(name).stem + '.txt')).write_text(
                '\n'.join(lines) + ('\n' if lines else ''))
            images[split] += 1
            for line in lines:
                counts[split][int(line.split()[0])] += 1

    (out / 'data.yaml').write_text(
        f'path: {out.resolve()}\ntrain: train/images\nval: val/images\ntest: test/images\n'
        f'nc: {len(CLASS_NAMES)}\nnames: {CLASS_NAMES}\n')

    report['splits'] = {s: {'images': images[s],
                            'boxes': {CLASS_NAMES[k]: n for k, n in sorted(counts[s].items())}}
                        for s in ('train', 'val', 'test')}
    report['test_videos'] = TEST_VIDEOS
    report['val_videos'] = VAL_VIDEOS
    (out / 'prep_report.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
