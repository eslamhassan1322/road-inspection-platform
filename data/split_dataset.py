"""Step 3 of the data pipeline: split the images into train, validation and test.

Why split inside each country instead of one shuffle over everything:

RDD2022 is collected from six countries (Japan, India, Czech Republic, Norway,
the United States and China). A single global shuffle can hand a country only
one or two validation images by luck, and then the validation score mostly
measures one country. Splitting each country separately guarantees every country
appears in all three parts, which is what makes the per-country discussion in
the report possible at all.

Why three parts and not two:

* **train** is what the model learns from.
* **validation** is what early stopping and the learning-rate schedule watch.
  It is used repeatedly, so it is slightly optimistic as an estimate.
* **test** is touched once, at the end, to report the number that goes in the
  results table. Keeping it separate is what stops the final number from being
  quietly tuned.

The seed is fixed, so running the pipeline twice gives the same three sets and
two training runs are comparable. Changing the seed changes the split, and that
is the only thing it changes.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict

PARTS = ("train", "val", "test")


def split_by_country(records, val_fraction=0.15, test_fraction=0.15, seed=42):
    """Split records into ``{"train": [...], "val": [...], "test": [...]}``.

    ``records`` is the list returned by ``data.verify_rdd2022.collect_pairs``;
    each record needs a ``country`` key.

    Rules, in order:

    * Shuffle each country's images with the given seed.
    * Give at least one image to validation and one to test when the country has
      enough images for it.
    * Never leave a country with an empty training set.
    * Round the validation and test sizes up, so a small country still gets a
      usable sample.
    """
    if not 0.0 <= val_fraction < 1.0:
        raise ValueError("val_fraction must be between 0 and 1")
    if not 0.0 <= test_fraction < 1.0:
        raise ValueError("test_fraction must be between 0 and 1")
    if val_fraction + test_fraction >= 1.0:
        raise ValueError("val_fraction + test_fraction must leave something for training")

    by_country = defaultdict(list)
    for record in records:
        by_country[record["country"]].append(record)

    rng = random.Random(seed)
    split = {part: [] for part in PARTS}

    for country in sorted(by_country):
        items = list(by_country[country])
        rng.shuffle(items)

        # A country with one or two images cannot fill three sets. It keeps its
        # images in training, and the report shows the imbalance rather than
        # hiding it.
        if len(items) < 3:
            split["train"].extend(items)
            continue

        val_count = max(1, math.ceil(len(items) * val_fraction))
        test_count = max(1, math.ceil(len(items) * test_fraction)) if test_fraction > 0 else 0

        # Never take so many that training is left empty.
        while val_count + test_count >= len(items):
            if val_count >= test_count and val_count > 1:
                val_count -= 1
            elif test_count > 0:
                test_count -= 1
            else:
                break

        split["test"].extend(items[:test_count])
        split["val"].extend(items[test_count:test_count + val_count])
        split["train"].extend(items[test_count + val_count:])

    return split


def summarise_split(split):
    """Count images per country in each part, for the report."""
    summary = {}
    for part, records in split.items():
        counts = defaultdict(int)
        for record in records:
            counts[record["country"]] += 1
        summary[part] = dict(sorted(counts.items()))
    return summary
