"""Build a tiny fake RDD2022 download, for testing the pipeline without the data.

This file exists so the whole project can be proven to work before a single
gigabyte of real images is downloaded, and so anyone reading the repository can
run it end to end in a minute.

It writes the same layout as the real download, with the same Pascal VOC XML,
so it exercises the real converter, the real split and the real training code.
The images are drawn rectangles and lines on a noisy background: they are not
road photos and a model trained on them learns nothing useful.

**Never report accuracy numbers from this dataset.** Its only job is to prove
that the wiring works. Real numbers come from RDD2022 with the real pipeline.

    python data/make_synthetic.py --out-dir /tmp/rdd_synthetic --images-per-country 8
"""

from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement, ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from data.rdd_classes import CLASS_CODES  # noqa: E402

COUNTRIES = ["Egypt", "Japan", "India"]


def draw_image(path: Path, width: int, height: int, boxes, rng: random.Random) -> None:
    """Draw a grey textured image with a shape for every box.

    Shapes match the class so the fake data is at least self-consistent:
    cracks are thin lines, potholes are dark ellipses.
    """
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (width, height), (128, 128, 128))
    draw = ImageDraw.Draw(image)

    # Speckle, so the image is not a flat colour the model can memorise.
    for _ in range(width * height // 40):
        x, y = rng.randrange(width), rng.randrange(height)
        shade = rng.randrange(90, 170)
        draw.point((x, y), fill=(shade, shade, shade))

    for box in boxes:
        xmin, ymin, xmax, ymax = box["xmin"], box["ymin"], box["xmax"], box["ymax"]
        if box["label"] == "D40":
            draw.ellipse([xmin, ymin, xmax, ymax], fill=(40, 40, 45))
        else:
            draw.line([xmin, ymin, xmax, ymax], fill=(25, 25, 30), width=3)

    image.save(path, format="JPEG", quality=90)


def write_voc(path: Path, filename: str, width: int, height: int, boxes) -> None:
    """Write the Pascal VOC file exactly the way the real dataset writes it."""
    root = Element("annotation")
    SubElement(root, "folder").text = "images"
    SubElement(root, "filename").text = filename
    size = SubElement(root, "size")
    SubElement(size, "width").text = str(width)
    SubElement(size, "height").text = str(height)
    SubElement(size, "depth").text = "3"
    for box in boxes:
        obj = SubElement(root, "object")
        SubElement(obj, "name").text = box["label"]
        SubElement(obj, "difficult").text = "0"
        bnd = SubElement(obj, "bndbox")
        for key in ("xmin", "ymin", "xmax", "ymax"):
            SubElement(bnd, key).text = str(int(box[key]))
    ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def make_dataset(out_dir: Path, images_per_country: int, seed: int) -> Path:
    """Create the fake download and return its root folder."""
    rng = random.Random(seed)
    root = Path(out_dir) / "RDD2022"
    width, height = 320, 240

    for country in COUNTRIES:
        # The real download splits into train/test per country; we copy that
        # shape so the verifier's path handling is exercised too.
        for split, count in (("train", images_per_country), ("test", max(1, images_per_country // 4))):
            images_dir = root / country / split / "images"
            xml_dir = root / country / split / "annotations" / "xmls"
            images_dir.mkdir(parents=True, exist_ok=True)
            xml_dir.mkdir(parents=True, exist_ok=True)

            for index in range(count):
                boxes = []
                for _ in range(rng.randint(1, 3)):
                    code = rng.choice(CLASS_CODES)
                    xmin = rng.randint(10, width - 60)
                    ymin = rng.randint(10, height - 60)
                    xmax = min(width - 1, xmin + rng.randint(20, 50))
                    ymax = min(height - 1, ymin + rng.randint(15, 45))
                    boxes.append(
                        {"label": code, "xmin": xmin, "ymin": ymin, "xmax": xmax, "ymax": ymax}
                    )

                name = f"{country.lower()}_{split}_{index:04d}"
                draw_image(images_dir / f"{name}.jpg", width, height, boxes, rng)
                write_voc(xml_dir / f"{name}.xml", f"{name}.jpg", width, height, boxes)

    print(f"Synthetic RDD2022-style dataset written to {root}")
    print(f"  {len(COUNTRIES)} countries, about {images_per_country + images_per_country // 4} images each")
    print("  This data is fake. Use it to test the code, never to report results.")
    return root


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Write a tiny fake RDD2022 download for testing.")
    parser.add_argument("--out-dir", default="/tmp/rdd_synthetic", help="Where to create the fake download")
    parser.add_argument("--images-per-country", type=int, default=8, help="Training images per country")
    parser.add_argument("--seed", type=int, default=7, help="Random seed")
    args = parser.parse_args(argv)

    make_dataset(Path(args.out_dir), args.images_per_country, args.seed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
